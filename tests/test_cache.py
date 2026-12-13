import asyncio

from providers.cache import TTLCache


async def test_get_or_set_dedupes_concurrent_calls():
    cache: TTLCache[int] = TTLCache(ttl=60)
    calls = 0

    async def factory():
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.01)
        return 42

    assert await asyncio.gather(*(cache.get_or_set("k", factory) for _ in range(5))) == [42] * 5
    assert calls == 1


async def test_expiry(monkeypatch):
    now = [100.0]
    monkeypatch.setattr("providers.cache.time.monotonic", lambda: now[0])
    cache: TTLCache[str] = TTLCache(ttl=10)
    cache.set("k", "v")
    assert cache.get("k") == "v"
    now[0] += 11
    assert cache.get("k") is None


def test_maxsize_evicts_oldest():
    cache: TTLCache[int] = TTLCache(ttl=60, maxsize=2)
    cache.set("a", 1)
    cache.set("b", 2)
    cache.get("a")  # a becomes most recent
    cache.set("c", 3)
    assert cache.get("b") is None
    assert cache.get("a") == 1 and cache.get("c") == 3
