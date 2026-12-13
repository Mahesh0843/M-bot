import asyncio
import json

import pytest
from aiohttp import web

from config import ConfigError, ProviderConfig, Settings
from handlers.callbacks import on_callback
from handlers.search import on_text
from models import HealthReport, Link, SearchResult
from providers import ApiProvider, MultiProvider, get_provider
from providers.base import BaseProvider, ProviderError
from providers.multi import decode_sources, normalize_title, quality_rank
from tests.conftest import make_callback_update, make_message_update


class Named(BaseProvider):
    def __init__(self, name, results=(), links=None, fail=False, delay=0.0, health_ok=True):
        self.name = name
        self.label = name.title()
        self.results = list(results)
        self.links = links or {}
        self.fail = fail
        self.delay = delay
        self.health_ok = health_ok
        self.calls = []
        self.closed = False

    async def search(self, query):
        self.calls.append(("search", query))
        await asyncio.sleep(self.delay)
        if self.fail:
            raise ProviderError(f"{self.name} down")
        return self.results

    async def get_links(self, movie_id):
        self.calls.append(("links", movie_id))
        await asyncio.sleep(self.delay)
        if self.fail:
            raise ProviderError(f"{self.name} down")
        return self.links.get(movie_id, [])

    async def health(self):
        return HealthReport(ok=self.health_ok, detail="checked")

    async def close(self):
        self.closed = True


def multi(*providers, **kw):
    kw.setdefault("timeout", 1.0)
    return MultiProvider(list(providers), **kw)


# --- helpers ---------------------------------------------------------------------


def test_normalize_title():
    assert normalize_title("Amélie: The  Movie!") == "amelie the movie"
    assert normalize_title("DUNE – Part Two") == normalize_title("Dune: Part two")


@pytest.mark.parametrize(
    "quality,rank",
    [("4K", 0), ("2160p HDR", 0), ("1080p", 2), ("Full HD", 2), ("720p", 3), ("480p", 4), ("Trailer", 6)],
)
def test_quality_rank(quality, rank):
    assert quality_rank(quality) == rank


def test_decode_sources_rejects_garbage():
    with pytest.raises(ProviderError, match="search again"):
        decode_sources("123")


# --- search ------------------------------------------------------------------------


async def test_search_merges_dedupes_and_interleaves():
    a = Named("a", [SearchResult("1", "Dune"), SearchResult("2", "Arrival")])
    b = Named("b", [SearchResult("x", "dune"), SearchResult("y", "Sicario"), SearchResult("z", "Enemy")])
    results = await multi(a, b).search("q")

    assert [r.title for r in results] == ["Dune", "Arrival", "Sicario", "Enemy"]
    assert decode_sources(results[0].id) == [("a", "1"), ("b", "x")]
    assert decode_sources(results[2].id) == [("b", "y")]
    assert a.calls == b.calls == [("search", "q")]


async def test_search_survives_one_failing_provider():
    a = Named("a", fail=True)
    b = Named("b", [SearchResult("x", "Dune")])
    results = await multi(a, b).search("dune")
    assert [r.title for r in results] == ["Dune"]


async def test_search_all_fail_raises():
    with pytest.raises(ProviderError, match="All providers failed"):
        await multi(Named("a", fail=True), Named("b", fail=True)).search("q")


async def test_slow_provider_is_dropped():
    slow = Named("slow", [SearchResult("1", "Slow")], delay=0.5)
    fast = Named("fast", [SearchResult("2", "Fast")])
    m = multi(slow, fast, timeout=0.05)
    assert [r.title for r in await m.search("q")] == ["Fast"]
    assert "timed out" in m.state["slow"].last_error


async def test_circuit_breaker_opens_skips_and_recovers(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("providers.multi.time.monotonic", lambda: now[0])
    bad = Named("bad", fail=True)
    good = Named("good", [SearchResult("1", "Dune")])
    m = multi(bad, good, breaker_threshold=2, breaker_cooldown=60)

    await m.search("q")
    await m.search("q")
    assert m.state["bad"].is_open()
    calls_before = len(bad.calls)
    await m.search("q")  # bad is skipped
    assert len(bad.calls) == calls_before and m.state["bad"].skipped == 1
    assert "circuit open" in m.state["bad"].describe()

    now[0] += 61  # cooldown over: bad gets tried again, and recovers
    bad.fail = False
    await m.search("q")
    assert len(bad.calls) == calls_before + 1
    assert m.state["bad"].describe() == "ok"


async def test_all_breakers_open_raises(monkeypatch):
    m = multi(Named("a", fail=True), Named("b", fail=True), breaker_threshold=1)
    with pytest.raises(ProviderError):
        await m.search("q")
    with pytest.raises(ProviderError, match="temporarily unavailable"):
        await m.search("q")


# --- links -------------------------------------------------------------------------


async def test_links_merged_sorted_deduped_and_labelled():
    a = Named("a", links={"1": [Link("720p", "https://a/720"), Link("4K", "https://same")]})
    b = Named("b", links={"x": [Link("1080p", "https://b/1080"), Link("4K", "https://same")]})
    m = multi(a, b)
    result_id = json.dumps([["a", "1"], ["b", "x"]])
    links = await m.get_links(result_id)
    assert [(link.quality, link.url) for link in links] == [
        ("4K · A", "https://same"),
        ("1080p · B", "https://b/1080"),
        ("720p · A", "https://a/720"),
    ]
    assert a.calls == [("links", "1")] and b.calls == [("links", "x")]


async def test_links_only_ask_providers_that_had_the_title():
    a = Named("a", links={"1": [Link("4K", "https://a")]})
    b = Named("b")
    await multi(a, b).get_links(json.dumps([["a", "1"]]))
    assert b.calls == []


async def test_links_partial_failure_and_removed_provider():
    a = Named("a", fail=True)
    b = Named("b", links={"x": [Link("1080p", "https://b")]})
    m = multi(a, b)
    links = await m.get_links(json.dumps([["a", "1"], ["b", "x"], ["gone", "9"]]))
    assert [link.url for link in links] == ["https://b"]
    with pytest.raises(ProviderError, match="no longer configured"):
        await m.get_links(json.dumps([["gone", "9"]]))


# --- health / lifecycle -----------------------------------------------------------


async def test_health_members_cache_close():
    a, b = Named("a"), Named("b", health_ok=False)
    m = multi(a, b)
    report = await m.health()
    assert report.ok is False and report.detail == "2/2 providers in rotation"
    assert m.members() == [a, b]
    await m.close()
    assert a.closed and b.closed


def test_needs_two_providers():
    with pytest.raises(ValueError):
        MultiProvider([Named("a")])


# --- config ------------------------------------------------------------------------


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr("config.load_dotenv", lambda: None)
    for name in ("API_BASE_URL", "PROVIDERS", "LINKS_PATH", "REQUEST_TIMEOUT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BOT_TOKEN", "t")
    return monkeypatch


def test_providers_from_env(env):
    env.setenv("PROVIDERS", "main, backup")
    env.setenv("PROVIDER_MAIN_BASE_URL", "https://main.test/")
    env.setenv("PROVIDER_MAIN_API_KEY", "k1")
    env.setenv("PROVIDER_MAIN_HEALTH_PATH", "health")
    env.setenv("PROVIDER_BACKUP_BASE_URL", "https://backup.test")
    env.setenv("PROVIDER_BACKUP_LABEL", "Mirror")
    env.setenv("PROVIDER_BACKUP_SEARCH_PATH", "/v2/find")
    env.setenv("PROVIDER_BACKUP_LINKS_PATH", "/v2/t/{movie_id}")
    env.setenv("PROVIDER_BACKUP_TIMEOUT", "5")
    s = Settings.from_env()  # API_BASE_URL not needed
    main, backup = s.provider_configs()
    assert (main.name, main.base_url, main.api_key, main.health_path, main.label) == (
        "main",
        "https://main.test",
        "k1",
        "/health",
        "Main",
    )
    assert (backup.label, backup.search_path, backup.links_path, backup.timeout) == (
        "Mirror",
        "/v2/find",
        "/v2/t/{movie_id}",
        5.0,
    )
    assert "k1" not in repr(s)


@pytest.mark.parametrize(
    "providers,extra,match",
    [
        ("main", {}, "PROVIDER_MAIN_BASE_URL"),
        ("Main!", {}, "Invalid provider name"),
        ("a,a", {"PROVIDER_A_BASE_URL": "https://a"}, "duplicate"),
        ("a", {"PROVIDER_A_BASE_URL": "ftp://a"}, "http"),
        ("a", {"PROVIDER_A_BASE_URL": "https://a", "PROVIDER_A_LINKS_PATH": "/l"}, "movie_id"),
    ],
)
def test_providers_env_errors(env, providers, extra, match):
    env.setenv("PROVIDERS", providers)
    for k, v in extra.items():
        env.setenv(k, v)
    with pytest.raises(ConfigError, match=match):
        Settings.from_env()


def test_needs_api_base_url_or_providers(env):
    with pytest.raises(ConfigError, match="API_BASE_URL \\(or PROVIDERS\\)"):
        Settings.from_env()


def test_single_provider_fallback(settings_factory):
    (cfg,) = settings_factory("https://one.test", api_key="k").provider_configs()
    assert (cfg.name, cfg.base_url, cfg.api_key, cfg.type) == ("default", "https://one.test", "k", "api")
    assert isinstance(get_provider(settings_factory("https://one.test")), ApiProvider)


def test_get_provider_builds_multi(settings_factory):
    settings = settings_factory(
        "",
        providers=(ProviderConfig("a", "https://a.test"), ProviderConfig("b", "https://b.test", label="Bee")),
        aggregate_timeout=7,
        breaker_threshold=4,
    )
    m = get_provider(settings)
    assert isinstance(m, MultiProvider)
    assert [(p.name, p.label, p.base_url) for p in m.members()] == [
        ("a", "a", "https://a.test"),
        ("b", "Bee", "https://b.test"),
    ]
    assert (m.timeout, m.breaker_threshold) == (7, 4)


def test_get_provider_unknown_type(settings_factory):
    settings = settings_factory(
        "", providers=(ProviderConfig("a", "https://a"), ProviderConfig("b", "https://b", type="nope"))
    )
    with pytest.raises(ConfigError, match="'nope' for 'b'"):
        get_provider(settings)


# --- end to end -----------------------------------------------------------------------


def api_app(catalog, links):
    async def search(request):
        q = request.query["query"].casefold()
        return web.json_response([{"title": t, "id": i} for i, t in catalog.items() if q in t.casefold()])

    async def get_links(request):
        return web.json_response(links.get(request.match_info["mid"], []))

    app = web.Application()
    app.router.add_get("/search", search)
    app.router.add_get("/links/{mid}", get_links)
    return app


async def test_two_real_apis_through_the_handlers(api_server, settings_factory, make_context):
    url_a = await api_server(
        api_app({"1": "Dune", "2": "Dune Messiah"}, {"1": [{"quality": "720p", "url": "https://a/1"}]})
    )
    url_b = await api_server(api_app({"x": "DUNE"}, {"x": [{"quality": "4K", "url": "https://b/x"}]}))
    settings = settings_factory(
        "", providers=(ProviderConfig("a", url_a, label="Alpha"), ProviderConfig("b", url_b, label="Beta"))
    )
    provider = get_provider(settings)
    try:
        ctx = make_context(provider, providers=settings.providers)
        upd = make_message_update("dune")
        await on_text(upd, ctx)
        rows = upd.message.reply_text.call_args.kwargs["reply_markup"].inline_keyboard
        assert [r[0].text for r in rows] == ["Dune", "Dune Messiah"]

        tap = make_callback_update("m:1:0")
        await on_callback(tap, ctx)
        markup = tap.callback_query.edit_message_text.call_args.kwargs["reply_markup"]
        assert [(b.text, b.url) for b in (r[0] for r in markup.inline_keyboard[:-1])] == [
            ("4K · Beta", "https://b/x"),
            ("720p · Alpha", "https://a/1"),
        ]
    finally:
        await provider.close()


async def test_health_command_lists_each_provider(make_context):
    from handlers.admin import health_cmd

    a, b = Named("a"), Named("b", fail=True, health_ok=False)
    m = multi(a, b, breaker_threshold=1)
    await m.search("q")  # b fails once -> circuit opens
    ctx = make_context(m, admin_ids=frozenset({1}))
    upd = make_message_update("/health", uid=1)
    await health_cmd(upd, ctx)
    text = upd.message.reply_html.call_args.args[0]
    assert "Providers: ❌ 1/2 providers in rotation" in text
    assert "<b>A</b> (<code>a</code>)" in text and "Status: ok — 1 ok, 0 failed" in text
    assert "<b>B</b> (<code>b</code>)" in text and "circuit open" in text
