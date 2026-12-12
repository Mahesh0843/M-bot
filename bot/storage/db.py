import json
import time
from pathlib import Path
from typing import Any

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    region TEXT NOT NULL,
    lang TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS watchlist (
    user_id INTEGER NOT NULL,
    tmdb_id INTEGER NOT NULL,
    media_type TEXT NOT NULL,
    title TEXT NOT NULL,
    added_at INTEGER NOT NULL,
    PRIMARY KEY (user_id, tmdb_id, media_type)
);
CREATE TABLE IF NOT EXISTS cache (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    expires_at INTEGER NOT NULL
);
"""


class Database:
    def __init__(self, path: str):
        self.path = path
        self.conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = await aiosqlite.connect(self.path)
        self.conn.row_factory = aiosqlite.Row
        await self.conn.executescript(SCHEMA)
        await self.conn.commit()

    async def close(self) -> None:
        if self.conn:
            await self.conn.close()

    # --- users ---
    async def ensure_user(self, user_id: int, region: str, lang: str) -> dict:
        await self.conn.execute(
            "INSERT OR IGNORE INTO users (id, region, lang, created_at) VALUES (?, ?, ?, ?)",
            (user_id, region, lang, int(time.time())),
        )
        await self.conn.commit()
        async with self.conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)) as cur:
            return dict(await cur.fetchone())

    async def set_region(self, user_id: int, region: str) -> None:
        await self.conn.execute("UPDATE users SET region = ? WHERE id = ?", (region, user_id))
        await self.conn.commit()

    # --- watchlist ---
    async def watchlist_add(self, user_id: int, tmdb_id: int, media_type: str, title: str) -> bool:
        cur = await self.conn.execute(
            "INSERT OR IGNORE INTO watchlist VALUES (?, ?, ?, ?, ?)",
            (user_id, tmdb_id, media_type, title, int(time.time())),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def watchlist_remove(self, user_id: int, tmdb_id: int, media_type: str) -> None:
        await self.conn.execute(
            "DELETE FROM watchlist WHERE user_id = ? AND tmdb_id = ? AND media_type = ?",
            (user_id, tmdb_id, media_type),
        )
        await self.conn.commit()

    async def watchlist_list(self, user_id: int) -> list[dict]:
        async with self.conn.execute(
            "SELECT * FROM watchlist WHERE user_id = ? ORDER BY added_at DESC", (user_id,)
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]

    # --- cache ---
    async def cache_get(self, key: str) -> Any | None:
        async with self.conn.execute(
            "SELECT value, expires_at FROM cache WHERE key = ?", (key,)
        ) as cur:
            row = await cur.fetchone()
        if not row or row["expires_at"] < time.time():
            return None
        return json.loads(row["value"])

    async def cache_set(self, key: str, value: Any, ttl: int) -> None:
        await self.conn.execute(
            "INSERT OR REPLACE INTO cache VALUES (?, ?, ?)",
            (key, json.dumps(value), int(time.time()) + ttl),
        )
        await self.conn.commit()

    async def cache_purge(self) -> None:
        await self.conn.execute("DELETE FROM cache WHERE expires_at < ?", (int(time.time()),))
        await self.conn.commit()
