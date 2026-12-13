import pytest
from aiohttp import web

from models import Link, SearchResult
from providers.api_provider import ApiProvider, parse_links, parse_results
from providers.base import ProviderError


def respond(payload=None, *, text=None):
    async def handler(request):
        if text is not None:
            return web.Response(text=text, content_type="application/json")
        return web.json_response(payload)

    return handler


def test_parse_results_filters_malformed():
    raw = [{"id": 1, "title": " Dune "}, {"title": "no id"}, {"id": "2"}, "junk", {"id": "3", "title": "X"}]
    assert parse_results(raw) == [SearchResult("1", "Dune"), SearchResult("3", "X")]


def test_parse_links_requires_http_url():
    raw = [{"quality": "4K", "url": "https://a"}, {"url": "javascript:alert(1)"}, {"url": "http://b"}, {}]
    assert parse_links(raw) == [Link("4K", "https://a"), Link("Link", "http://b")]


@pytest.fixture
async def provider_for(api_server, settings_factory):
    created = []

    async def make(app: web.Application, **kw) -> ApiProvider:
        p = ApiProvider(settings_factory(await api_server(app), **kw))
        p.backoff_base = 0
        created.append(p)
        return p

    yield make
    for p in created:
        await p.close()


async def test_search_and_links(provider_for):
    seen = {}

    async def search(request):
        seen["query"] = request.query["query"]
        seen["auth"] = request.headers.get("Authorization")
        return web.json_response([{"title": "Dune", "id": "a/b"}])

    async def links(request):
        seen["id"] = request.match_info["mid"]
        return web.json_response([{"quality": "4K", "url": "https://x"}])

    app = web.Application()
    app.router.add_get("/search", search)
    app.router.add_get("/links/{mid}", links)
    p = await provider_for(app, api_key="secret")

    assert await p.search("  dune   part ") == [SearchResult("a/b", "Dune")]
    assert seen["query"] == "dune part"
    assert seen["auth"] == "Bearer secret"
    assert await p.get_links("a/b") == [Link("4K", "https://x")]
    assert seen["id"] == "a/b"


async def test_custom_paths(provider_for):
    app = web.Application()
    app.router.add_get("/v2/find", respond([{"title": "T", "id": "1"}]))
    app.router.add_get("/v2/title/{mid}/streams", respond([{"url": "https://y"}]))
    p = await provider_for(app, search_path="/v2/find", links_path="/v2/title/{movie_id}/streams")
    assert await p.search("t") == [SearchResult("1", "T")]
    assert await p.get_links("1") == [Link("Link", "https://y")]


async def test_retries_on_5xx_then_succeeds(provider_for):
    calls = {"n": 0}

    async def flaky(request):
        calls["n"] += 1
        if calls["n"] < 3:
            return web.Response(status=503)
        return web.json_response([])

    app = web.Application()
    app.router.add_get("/search", flaky)
    p = await provider_for(app)
    assert await p.search("x") == []
    assert calls["n"] == 3


async def test_gives_up_after_max_attempts(provider_for):
    calls = {"n": 0}

    async def down(request):
        calls["n"] += 1
        return web.Response(status=500)

    app = web.Application()
    app.router.add_get("/search", down)
    p = await provider_for(app)
    with pytest.raises(ProviderError, match="after 3 attempts"):
        await p.search("x")
    assert calls["n"] == 3


async def test_no_retry_on_404(provider_for):
    calls = {"n": 0}

    async def missing(request):
        calls["n"] += 1
        return web.Response(status=404)

    app = web.Application()
    app.router.add_get("/links/{mid}", missing)
    p = await provider_for(app)
    with pytest.raises(ProviderError, match="404"):
        await p.get_links("1")
    assert calls["n"] == 1


@pytest.mark.parametrize("body", ['{"not": "a list"}', "not json"])
async def test_bad_payload(provider_for, body):
    app = web.Application()
    app.router.add_get("/search", respond(text=body))
    p = await provider_for(app)
    with pytest.raises(ProviderError):
        await p.search("x")


async def test_connection_error(settings_factory):
    p = ApiProvider(settings_factory("http://127.0.0.1:9"))  # nothing listens on port 9
    p.backoff_base = 0
    try:
        with pytest.raises(ProviderError):
            await p.search("x")
    finally:
        await p.close()


@pytest.mark.parametrize("ttl,expected_calls", [(60, 1), (0, 2)])
async def test_cache(provider_for, ttl, expected_calls):
    calls = {"n": 0}

    async def search(request):
        calls["n"] += 1
        return web.json_response([{"title": "T", "id": "1"}])

    app = web.Application()
    app.router.add_get("/search", search)
    p = await provider_for(app, cache_ttl=ttl)
    await p.search("Dune")
    await p.search("dune")
    assert calls["n"] == expected_calls


async def test_health_with_path(provider_for):
    app = web.Application()
    app.router.add_get("/health", respond([]))
    p = await provider_for(app, health_path="/health")
    report = await p.health()
    assert report.ok is True and "HTTP 200" in report.detail and report.latency_ms is not None


async def test_health_without_path_uses_history(provider_for):
    calls = {"n": 0}

    async def search(request):
        calls["n"] += 1
        return web.Response(status=404) if calls["n"] > 1 else web.json_response([])

    app = web.Application()
    app.router.add_get("/search", search)
    p = await provider_for(app, cache_ttl=0)
    assert (await p.health()).ok is None
    await p.search("a")
    assert (await p.health()).ok is True and p.last_ok_at is not None
    with pytest.raises(ProviderError):
        await p.search("b")
    assert "404" in p.last_error
    assert p.cache_size() == 0
