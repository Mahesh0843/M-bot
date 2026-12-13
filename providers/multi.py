"""MultiProvider: query several providers at once and merge their answers.

* search  - all healthy providers run concurrently; results are interleaved by
            provider order and de-duplicated by normalised title. A merged result
            remembers every (provider, id) pair it came from.
* links   - every provider that had the title is asked; links are merged,
            de-duplicated by URL, sorted best quality first and tagged with
            the provider's label.
* failure - a slow or failing provider never blocks the others. Each provider
            has its own deadline and circuit breaker; only if *every* provider
            fails does the user see an error.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import TypeVar

from models import HealthReport, Link, SearchResult
from providers.base import BaseProvider, ProviderError

log = logging.getLogger(__name__)

T = TypeVar("T")

# Called as on_status_change(provider, paused, detail) when a breaker opens or a paused provider recovers.
StatusCallback = Callable[[BaseProvider, bool, str], Awaitable[None]]

_QUALITY_RANK = [
    (re.compile(r"\b(4k|2160p?|uhd)\b", re.I), 0),
    (re.compile(r"\b1440p?\b", re.I), 1),
    (re.compile(r"\b(1080p?|fhd|full ?hd)\b", re.I), 2),
    (re.compile(r"\b(720p?|hd)\b", re.I), 3),
    (re.compile(r"\b(576p?|540p?|480p?|sd)\b", re.I), 4),
    (re.compile(r"\b(360p?|240p?)\b", re.I), 5),
]


def quality_rank(quality: str) -> int:
    for pattern, rank in _QUALITY_RANK:
        if pattern.search(quality):
            return rank
    return len(_QUALITY_RANK)


def normalize_title(title: str) -> str:
    """'Amélie: The Movie!' -> 'amelie the movie'"""
    text = unicodedata.normalize("NFKD", title)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^\w]+", " ", text.casefold())
    return " ".join(text.split())


def encode_sources(sources: list[tuple[str, str]]) -> str:
    return json.dumps(sources, separators=(",", ":"))


def decode_sources(movie_id: str) -> list[tuple[str, str]]:
    try:
        data = json.loads(movie_id)
        if not isinstance(data, list) or not data:
            raise ValueError
        return [(str(name), str(pid)) for name, pid in data]
    except (ValueError, TypeError) as exc:
        raise ProviderError("Unknown result id; please search again") from exc


@dataclass
class ProviderState:
    """Circuit breaker + counters for one member provider."""

    consecutive_failures: int = 0
    open_until: float = 0.0  # monotonic time; skip the provider until then
    successes: int = 0
    failures: int = 0
    skipped: int = 0
    last_latency_ms: float | None = None
    last_error: str | None = None
    history: list[str] = field(default_factory=list)

    def is_open(self) -> bool:
        return time.monotonic() < self.open_until

    def record_success(self, latency_ms: float) -> bool:
        """Returns True if the provider was paused/failing and has now recovered."""
        recovered = self.open_until > 0
        self.successes += 1
        self.consecutive_failures = 0
        self.open_until = 0.0
        self.last_latency_ms = latency_ms
        return recovered

    def record_failure(self, error: str, threshold: int, cooldown: float) -> bool:
        """Returns True if this failure opened the breaker."""
        self.failures += 1
        self.consecutive_failures += 1
        self.last_error = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {error}"
        if self.consecutive_failures >= threshold and not self.is_open():
            self.open_until = time.monotonic() + cooldown
            return True
        return False

    def in_rotation(self) -> bool:
        return not self.is_open()

    def describe(self) -> str:
        if self.is_open():
            return f"circuit open ({int(self.open_until - time.monotonic())}s left)"
        if self.consecutive_failures:
            return f"{self.consecutive_failures} recent failure(s)"
        return "ok"


class MultiProvider(BaseProvider):
    name = "multi"
    label = "All providers"

    def __init__(
        self,
        providers: list[BaseProvider],
        *,
        timeout: float = 20.0,
        breaker_threshold: int = 3,
        breaker_cooldown: float = 60.0,
        on_status_change: StatusCallback | None = None,
    ) -> None:
        if len(providers) < 2:
            raise ValueError("MultiProvider needs at least two providers")
        self.providers = providers
        self.by_name = {p.name: p for p in providers}
        self.timeout = timeout
        self.breaker_threshold = breaker_threshold
        self.breaker_cooldown = breaker_cooldown
        self.state = {p.name: ProviderState() for p in providers}
        self.on_status_change = on_status_change

    async def _notify(self, provider: BaseProvider, paused: bool, detail: str) -> None:
        if self.on_status_change is None:
            return
        try:
            await self.on_status_change(provider, paused, detail)
        except Exception:  # noqa: BLE001 - alerts must never break a search
            log.exception("on_status_change callback failed")

    # --- fan-out helper -------------------------------------------------------

    async def _call(self, provider: BaseProvider, op: str, coro) -> tuple[bool, object]:
        state = self.state[provider.name]
        started = time.perf_counter()
        try:
            result = await asyncio.wait_for(coro, self.timeout)
        except (ProviderError, TimeoutError) as exc:
            error = str(exc) or ("timed out" if isinstance(exc, TimeoutError) else type(exc).__name__)
            log.warning("Provider %s %s failed: %s", provider.name, op, error)
            if state.record_failure(error, self.breaker_threshold, self.breaker_cooldown):
                log.warning(
                    "Provider %s failed %d times in a row; pausing it for %ss",
                    provider.name,
                    state.consecutive_failures,
                    self.breaker_cooldown,
                )
                await self._notify(provider, True, error)
            return False, exc
        if state.record_success((time.perf_counter() - started) * 1000):
            log.info("Provider %s recovered", provider.name)
            await self._notify(provider, False, "recovered")
        return True, result

    async def _fan_out(
        self, calls: list[tuple[BaseProvider, object]], op: str
    ) -> list[tuple[BaseProvider, T]]:
        """Run calls concurrently; return successful (provider, result) pairs in input order.

        Raises ProviderError only if every provider failed or was skipped.
        """
        runnable = []
        for provider, coro in calls:
            if self.state[provider.name].is_open():
                self.state[provider.name].skipped += 1
                coro.close()  # never awaited; avoid "coroutine was never awaited"
                continue
            runnable.append((provider, coro))
        if not runnable:
            raise ProviderError("All providers are temporarily unavailable")
        outcomes = await asyncio.gather(*(self._call(p, op, c) for p, c in runnable))
        ok = [(p, result) for (p, _), (success, result) in zip(runnable, outcomes, strict=True) if success]
        if not ok:
            raise ProviderError(f"All providers failed to {op}")
        return ok

    # --- BaseProvider ---------------------------------------------------------

    async def search(self, query: str) -> list[SearchResult]:
        answers = await self._fan_out([(p, p.search(query)) for p in self.providers], "search")

        merged: dict[str, list] = {}  # normalized title -> [title, sources]
        longest = max(len(results) for _, results in answers)
        for i in range(longest):  # interleave: 1st of each provider, then 2nd, ...
            for provider, results in answers:
                if i >= len(results):
                    continue
                item = results[i]
                key = normalize_title(item.title) or item.id
                entry = merged.setdefault(key, [item.title, []])
                if (provider.name, item.id) not in entry[1]:
                    entry[1].append((provider.name, item.id))
        return [SearchResult(id=encode_sources(sources), title=title) for title, sources in merged.values()]

    async def get_links(self, movie_id: str) -> list[Link]:
        calls = []
        for name, pid in decode_sources(movie_id):
            provider = self.by_name.get(name)
            if provider is None:
                log.info("Ignoring source from removed provider %r", name)
                continue
            calls.append((provider, provider.get_links(pid)))
        if not calls:
            raise ProviderError("The providers for this result are no longer configured; please search again")
        answers = await self._fan_out(calls, "get links")

        show_label = len({p.name for p, _ in answers}) > 1 or len(self.providers) > 1
        seen: set[str] = set()
        collected: list[tuple[int, int, Link]] = []
        for order, (provider, links) in enumerate(answers):
            for link in links:
                if link.url in seen:
                    continue
                seen.add(link.url)
                quality = f"{link.quality} · {provider.label}" if show_label else link.quality
                collected.append((quality_rank(link.quality), order, Link(quality=quality, url=link.url)))
        collected.sort(key=lambda t: (t[0], t[1]))  # best quality first, then provider order
        return [link for _, _, link in collected]

    async def health(self) -> HealthReport:
        reports = await asyncio.gather(*(p.health() for p in self.providers))
        oks = [r.ok for r in reports]
        overall = False if False in oks else (True if all(o is True for o in oks) else None)
        healthy = sum(1 for p in self.providers if not self.state[p.name].is_open())
        return HealthReport(ok=overall, detail=f"{healthy}/{len(self.providers)} providers in rotation")

    def members(self) -> list[BaseProvider]:
        return list(self.providers)

    def cache_size(self) -> int:
        return sum(p.cache_size() for p in self.providers)

    async def close(self) -> None:
        await asyncio.gather(*(p.close() for p in self.providers), return_exceptions=True)
