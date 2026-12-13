from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from access_policy import AccessPolicy
from config import Settings
from models import Link, SearchResult
from providers.base import BaseProvider, ProviderError
from storage import StateStore


@pytest.fixture
def settings_factory():
    def make(base_url: str = "http://api.test", **kw) -> Settings:
        kw.setdefault("bot_token", "x")
        return Settings(api_base_url=base_url, **kw)

    return make


@pytest.fixture
async def api_server():
    """Start an aiohttp server; call it with a configured web.Application."""
    servers: list[TestServer] = []

    async def start(app: web.Application) -> str:
        server = TestServer(app)
        await server.start_server()
        servers.append(server)
        return str(server.make_url("")).rstrip("/")

    yield start
    for s in servers:
        await s.close()


class FakeProvider(BaseProvider):
    def __init__(self, results=None, links=None, fail=False):
        self.results = results or []
        self.links = links or []
        self.fail = fail
        self.link_calls: list[str] = []

    async def search(self, query):
        if self.fail:
            raise ProviderError("boom")
        return self.results

    async def get_links(self, movie_id):
        self.link_calls.append(movie_id)
        if self.fail:
            raise ProviderError("boom")
        return self.links


@pytest.fixture
def fake_provider():
    return FakeProvider(
        results=[SearchResult(id=f"id{i}", title=f"Movie {i}") for i in range(7)],
        links=[Link("4K", "https://example.com/4k"), Link("1080p", "https://example.com/1080")],
    )


@pytest.fixture
def make_context(settings_factory):
    def make(provider, per_page: int = 5, store: StateStore | None = None, **settings_kw):
        settings = settings_factory(results_per_page=per_page, **settings_kw)
        store = store or StateStore(None)
        bot_data = {
            "provider": provider,
            "settings": settings,
            "store": store,
            "access": AccessPolicy(settings, store),
        }
        app = SimpleNamespace(bot_data=bot_data)
        return SimpleNamespace(application=app, user_data={})

    return make


def make_user(uid: int = 42):
    return SimpleNamespace(id=uid, first_name="Ann")


def make_message_update(text: str, uid: int = 42):
    message = MagicMock()
    message.text = text
    message.reply_text = AsyncMock()
    message.reply_html = AsyncMock()
    message.chat.send_action = AsyncMock()
    return SimpleNamespace(
        message=message, effective_message=message, effective_user=make_user(uid), callback_query=None
    )


def make_callback_update(data: str, uid: int = 42):
    query = MagicMock()
    query.data = data
    query.answer = AsyncMock()
    query.edit_message_text = AsyncMock()
    query.message.chat.send_action = AsyncMock()
    return SimpleNamespace(
        callback_query=query, effective_message=query.message, effective_user=make_user(uid), message=None
    )
