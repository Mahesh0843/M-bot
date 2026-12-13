import json
import time

import pytest
from telegram.ext import ApplicationHandlerStop, PicklePersistence

import bot
from access_policy import AccessPolicy
from handlers.access import BLOCKED_TEXT, access_gate
from handlers.admin import allow_cmd, deny_cmd, unblock_cmd, users_cmd, whoami
from handlers.callbacks import EXPIRED_TEXT, on_callback
from handlers.common import SESSION_KEY, SearchSession
from handlers.search import on_text
from models import SearchResult
from storage import StateStore
from tests.conftest import make_callback_update, make_message_update

ADMIN, FRIEND, STRANGER = 1001, 2002, 3003

# --- StateStore -----------------------------------------------------------------


def test_store_roundtrip(tmp_path):
    path = tmp_path / "state.json"
    store = StateStore(path)
    store.allowed |= {5, 6}
    store.blocked.add(7)
    store.stats.searches = 3
    store.stats.users.add(5)
    assert store.save() is True
    assert store.save() is False  # unchanged -> no write

    data = json.loads(path.read_text())
    assert data["allowed_user_ids"] == [5, 6] and data["blocked_user_ids"] == [7]

    again = StateStore(path)
    again.load()
    assert again.allowed == {5, 6} and again.blocked == {7}
    assert again.stats.searches == 3 and again.stats.users == {5}
    assert again.stats.since == pytest.approx(store.stats.since)
    assert not list(tmp_path.glob(".state-*"))  # no temp files left behind


def test_store_missing_file_is_empty(tmp_path):
    store = StateStore(tmp_path / "nope.json")
    store.load()
    assert store.allowed == set() and store.stats.searches == 0


def test_store_corrupt_file_is_moved_aside(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{not json")
    store = StateStore(path)
    store.load()
    assert store.allowed == set()
    assert (tmp_path / "state.json.corrupt").read_text() == "{not json"


def test_store_ignores_bad_values(tmp_path):
    path = tmp_path / "state.json"
    path.write_text(json.dumps({"allowed_user_ids": [1, "2", True, -3], "stats": {"searches": "lots"}}))
    store = StateStore(path)
    store.load()
    assert store.allowed == {1} and store.stats.searches == 0


def test_store_memory_only():
    store = StateStore(None)
    store.allowed.add(1)
    assert store.save() is False


# --- AccessPolicy -----------------------------------------------------------------


def test_policy_runtime_rules(settings_factory):
    settings = settings_factory(access_mode="private", admin_ids=frozenset({ADMIN}))
    policy = AccessPolicy(settings, StateStore(None))
    assert not policy.is_allowed(FRIEND)
    policy.allow(FRIEND)
    assert policy.is_allowed(FRIEND) and policy.role(FRIEND) == "user"
    policy.deny(FRIEND)
    assert not policy.is_allowed(FRIEND) and policy.role(FRIEND) == "blocked"
    policy.unblock(FRIEND)
    assert policy.role(FRIEND) == "no access"
    policy.deny(ADMIN)  # admins can never be locked out
    assert policy.is_allowed(ADMIN)


def test_policy_block_applies_in_public_mode(settings_factory):
    policy = AccessPolicy(settings_factory(), StateStore(None))
    assert policy.is_allowed(STRANGER)
    policy.deny(STRANGER)
    assert not policy.is_allowed(STRANGER)


def test_policy_block_overrides_env_allowlist(settings_factory):
    settings = settings_factory(
        access_mode="private", admin_ids=frozenset({ADMIN}), allowed_user_ids=frozenset({FRIEND})
    )
    policy = AccessPolicy(settings, StateStore(None))
    policy.deny(FRIEND)
    assert not policy.is_allowed(FRIEND)


# --- admin commands -----------------------------------------------------------------


@pytest.fixture
def private(make_context, fake_provider, tmp_path):
    store = StateStore(tmp_path / "state.json")
    return make_context(fake_provider, store=store, access_mode="private", admin_ids=frozenset({ADMIN}))


async def run(cmd, ctx, *args, uid=ADMIN):
    upd = make_message_update("/cmd " + " ".join(args), uid=uid)
    ctx.args = list(args)
    await cmd(upd, ctx)
    call = upd.message.reply_html.call_args or upd.message.reply_text.call_args
    return call.args[0]


async def test_allow_persists_and_grants_access(private, tmp_path):
    text = await run(allow_cmd, private, str(FRIEND))
    assert f"{FRIEND}</code>: user" in text
    assert json.loads((tmp_path / "state.json").read_text())["allowed_user_ids"] == [FRIEND]
    await access_gate(make_message_update("dune", uid=FRIEND), private)  # no raise


async def test_deny_blocks_with_message(private):
    await run(allow_cmd, private, str(FRIEND))
    text = await run(deny_cmd, private, str(FRIEND))
    assert "blocked" in text
    upd = make_message_update("dune", uid=FRIEND)
    with pytest.raises(ApplicationHandlerStop):
        await access_gate(upd, private)
    assert upd.message.reply_html.call_args.args[0] == BLOCKED_TEXT


async def test_unblock_in_private_mode_hints_allow(private):
    await run(deny_cmd, private, str(FRIEND))
    text = await run(unblock_cmd, private, str(FRIEND))
    assert "no access" in text and "/allow" in text


async def test_cannot_deny_admin(private):
    text = await run(deny_cmd, private, str(ADMIN))
    assert "is an admin" in text
    await access_gate(make_message_update("x", uid=ADMIN), private)


async def test_allow_usage_and_bad_ids(private):
    assert (await run(allow_cmd, private)).startswith("Usage: /allow")
    text = await run(allow_cmd, private, "abc", f"{FRIEND},{STRANGER}")
    assert f"{FRIEND}</code>: user" in text and f"{STRANGER}</code>: user" in text
    assert "Ignored" in text and "abc" in text


async def test_allow_twice_reports_nothing_changed(private):
    await run(allow_cmd, private, str(FRIEND))
    assert "Nothing changed" in await run(allow_cmd, private, str(FRIEND))


async def test_management_commands_are_admin_only(private):
    for cmd in (allow_cmd, deny_cmd, unblock_cmd, users_cmd):
        assert await run(cmd, private, str(STRANGER), uid=FRIEND) == "This command is for admins only."
    assert private.application.bot_data["store"].allowed == set()


async def test_users_lists_everything(private):
    await run(allow_cmd, private, str(FRIEND))
    await run(deny_cmd, private, str(STRANGER))
    text = await run(users_cmd, private)
    assert f"via /allow): <code>{FRIEND}</code>" in text
    assert f"via /deny): <code>{STRANGER}</code>" in text
    assert f"<code>{ADMIN}</code>" in text


async def test_whoami_shows_blocked_role(private):
    await run(deny_cmd, private, str(STRANGER))
    assert "Role: blocked" in await run(whoami, private, uid=STRANGER)


# --- sessions -------------------------------------------------------------------------


async def test_session_expires_after_ttl(make_context, fake_provider):
    ctx = make_context(fake_provider, session_ttl=60)
    await on_text(make_message_update("dune"), ctx)
    ctx.user_data[SESSION_KEY].created_at = time.time() - 61
    upd = make_callback_update("m:1:0")
    await on_callback(upd, ctx)
    upd.callback_query.answer.assert_awaited_with(EXPIRED_TEXT, show_alert=True)
    assert SESSION_KEY not in ctx.user_data


async def test_cooldown_ignores_future_timestamps(make_context, fake_provider):
    ctx = make_context(fake_provider)
    ctx.user_data["last_search_at"] = time.time() + 3600  # e.g. clock moved back
    upd = make_message_update("dune")
    await on_text(upd, ctx)
    assert "Slow down" not in upd.message.reply_text.call_args.args[0]


async def test_stored_results_are_capped(make_context, fake_provider):
    fake_provider.results = [SearchResult(str(i), f"T{i}") for i in range(80)]
    ctx = make_context(fake_provider)
    await on_text(make_message_update("t"), ctx)
    assert len(ctx.user_data[SESSION_KEY].results) == 50


async def test_sessions_survive_pickle_restart(tmp_path):
    path = tmp_path / "sessions.pickle"
    session = SearchSession(sid=4, query="dune", results=[SearchResult("1", "Dune")], page=0)
    first = PicklePersistence(path)
    await first.update_user_data(42, {SESSION_KEY: session, "next_sid": 5})
    await first.flush()

    restored = (await PicklePersistence(path).get_user_data())[42]
    assert restored[SESSION_KEY] == session and restored["next_sid"] == 5


# --- wiring ------------------------------------------------------------------------------


def test_build_app_with_persistence(settings_factory, tmp_path):
    (tmp_path / "state.json").write_text(json.dumps({"allowed_user_ids": [FRIEND]}))
    settings = settings_factory(
        bot_token="1:x", data_dir=str(tmp_path), access_mode="private", admin_ids=frozenset({ADMIN})
    )
    app = bot.build_app(settings)
    assert isinstance(app.persistence, PicklePersistence)
    assert app.persistence.store_data.bot_data is False
    assert app.bot_data["access"].is_allowed(FRIEND)


async def test_post_shutdown_stops_autosave_and_saves(settings_factory, tmp_path):
    import asyncio

    app = bot.build_app(settings_factory(bot_token="1:x", data_dir=str(tmp_path)))
    task = asyncio.create_task(bot._autosave(app))
    app.bot_data["autosave_task"] = task
    app.bot_data["store"].stats.searches = 9
    await bot.post_shutdown(app)
    assert task.cancelled()
    assert json.loads((tmp_path / "state.json").read_text())["stats"]["searches"] == 9
