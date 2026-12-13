"""Local mock of the external API, for trying the bot without a real backend.

python scripts/mock_api.py            # serves http://localhost:8081
API_BASE_URL=http://localhost:8081 python bot.py
"""

from __future__ import annotations

import argparse

from aiohttp import web

CATALOG = {str(i): f"Sample Movie {i}" for i in range(1, 13)}
CATALOG.update({"100": "Big Buck Bunny", "101": "Sintel", "102": "Tears of Steel"})


async def search(request: web.Request) -> web.Response:
    q = request.query.get("query", "").casefold()
    hits = [{"title": t, "id": i} for i, t in CATALOG.items() if q in t.casefold()]
    return web.json_response(hits)


async def links(request: web.Request) -> web.Response:
    movie_id = request.match_info["movie_id"]
    if movie_id not in CATALOG:
        return web.json_response({"error": "not found"}, status=404)
    base = f"https://example.com/watch/{movie_id}"
    return web.json_response([{"quality": q, "url": f"{base}?q={q}"} for q in ("4K", "1080p", "720p")])


def make_app() -> web.Application:
    app = web.Application()
    app.router.add_get("/search", search)
    app.router.add_get("/links/{movie_id}", links)
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8081)
    web.run_app(make_app(), port=parser.parse_args().port)
