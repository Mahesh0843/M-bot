import httpx
import pytest
import respx

from bot.models import Title, WatchOptions, Provider
from bot.services.tmdb import BASE_URL, TMDBClient, TMDBError
from bot.services.watch import build_watch_options
from bot.storage.db import Database
from bot.ui import formatters


@pytest.fixture
async def db():
    d = Database(":memory:")
    await d.connect()
    yield d
    await d.close()


@respx.mock
async def test_search_filters_people_and_caches(db):
    route = respx.get(f"{BASE_URL}/search/multi").mock(return_value=httpx.Response(200, json={
        "total_pages": 2,
        "results": [
            {"id": 1, "media_type": "movie", "title": "RRR", "release_date": "2022-03-25", "vote_average": 7.84},
            {"id": 2, "media_type": "person", "name": "Someone"},
            {"id": 3, "media_type": "tv", "name": "Show", "first_air_date": "2020-01-01"},
        ],
    }))
    tmdb = TMDBClient("key", db=db)
    items, pages = await tmdb.search("rrr")
    assert [(i.id, i.media_type, i.year) for i in items] == [(1, "movie", "2022"), (3, "tv", "2020")]
    assert items[0].rating == 7.8
    assert pages == 2

    await tmdb.search("rrr")
    assert route.call_count == 1  # second call served from cache
    await tmdb.close()


@respx.mock
async def test_retries_then_fails():
    route = respx.get(f"{BASE_URL}/trending/all/week").mock(return_value=httpx.Response(503))
    tmdb = TMDBClient("key", retries=2)
    with pytest.raises(TMDBError):
        await tmdb.trending()
    assert route.call_count == 2
    await tmdb.close()


@respx.mock
async def test_details_and_trailer():
    respx.get(f"{BASE_URL}/movie/10").mock(return_value=httpx.Response(200, json={
        "id": 10, "title": "Film", "release_date": "2021-05-01", "runtime": 135,
        "genres": [{"name": "Action"}], "credits": {"cast": [{"name": f"A{i}"} for i in range(8)]},
    }))
    respx.get(f"{BASE_URL}/movie/10/videos").mock(return_value=httpx.Response(200, json={"results": [
        {"site": "YouTube", "type": "Teaser", "key": "teaser"},
        {"site": "YouTube", "type": "Trailer", "key": "trailer", "official": True},
    ]}))
    tmdb = TMDBClient("key")
    t = await tmdb.details("movie", 10)
    assert t.runtime == 135 and t.genres == ["Action"] and len(t.cast) == 5
    assert await tmdb.trailer_url("movie", 10) == "https://www.youtube.com/watch?v=trailer"
    await tmdb.close()


def test_build_watch_options_groups_and_flags_4k():
    results = {"IN": {
        "link": "https://www.themoviedb.org/movie/1/watch?locale=IN",
        "flatrate": [
            {"provider_id": 9999, "provider_name": "Small", "display_priority": 5},
            {"provider_id": 8, "provider_name": "Netflix", "display_priority": 1},
        ],
        "ads": [{"provider_id": 500, "provider_name": "FreeTV"}],
        "rent": [{"provider_id": 3, "provider_name": "Google Play Movies"}],
    }}
    w = build_watch_options(results, "in")
    assert w.region == "IN"
    assert [p.name for p in w.stream] == ["Netflix", "Small"]
    assert w.stream[0].may_have_4k and not w.stream[1].may_have_4k
    assert [p.name for p in w.free] == ["FreeTV"]
    assert build_watch_options(results, "US").is_empty


def test_formatters_escape_and_limit():
    t = Title(id=1, media_type="movie", title="<Tom & Jerry>", year="2021", rating=6.1,
              runtime=101, overview="x" * 5000)
    card = formatters.title_card(t)
    assert "&lt;Tom &amp; Jerry&gt;" in card
    assert "1h 41m" in card
    assert len(card) <= formatters.CAPTION_LIMIT

    w = WatchOptions(region="IN", stream=[Provider(id=8, name="Netflix", may_have_4k=True)])
    text = formatters.watch_options("Film", w)
    assert "Netflix" in text and "4K" in text and "JustWatch" in text
    assert "Not available" in formatters.watch_options("Film", WatchOptions(region="US"))


async def test_watchlist(db):
    assert await db.watchlist_add(1, 10, "movie", "Film")
    assert not await db.watchlist_add(1, 10, "movie", "Film")
    assert [w["tmdb_id"] for w in await db.watchlist_list(1)] == [10]
    await db.watchlist_remove(1, 10, "movie")
    assert await db.watchlist_list(1) == []
