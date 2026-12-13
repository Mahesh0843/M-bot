import pytest
from telegram.ext import ApplicationHandlerStop

from config import ConfigError, Settings
from handlers.access import access_gate
from handlers.admin import health_cmd, stats_cmd, whoami
from handlers.search import on_text
from models import HealthReport
from tests.conftest import make_callback_update, make_message_update

ADMIN = 1001
FRIEND = 2002
STRANGER = 3003


def private_ctx(make_context, provider):
    return make_context(
        provider,
        access_mode="private",
        admin_ids=frozenset({ADMIN}),
        allowed_user_ids=frozenset({FRIEND}),
    )


# --- Settings -----------------------------------------------------------------


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr("config.load_dotenv", lambda: None)
    for name in ("ADMIN_IDS", "ALLOWED_USER_IDS", "ACCESS_MODE", "HEALTH_PATH", "ADMIN_ALERTS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BOT_TOKEN", "t")
    monkeypatch.setenv("API_BASE_URL", "https://api.test")
    return monkeypatch


def test_parse_access_settings(env):
    env.setenv("ADMIN_IDS", "1001, 1002 1003")
    env.setenv("ALLOWED_USER_IDS", "2002")
    env.setenv("ACCESS_MODE", "Private")
    env.setenv("HEALTH_PATH", "health")
    env.setenv("ADMIN_ALERTS", "off")
    s = Settings.from_env()
    assert s.admin_ids == {1001, 1002, 1003}
    assert s.allowed_user_ids == {2002}
    assert (s.access_mode, s.health_path, s.admin_alerts) == ("private", "/health", False)


@pytest.mark.parametrize(
    "name,value",
    [("ADMIN_IDS", "12,abc"), ("ACCESS_MODE", "secret"), ("ADMIN_ALERTS", "maybe")],
)
def test_invalid_access_settings(env, name, value):
    env.setenv(name, value)
    with pytest.raises(ConfigError):
        Settings.from_env()


def test_private_requires_admin(env):
    env.setenv("ACCESS_MODE", "private")
    with pytest.raises(ConfigError, match="ADMIN_IDS"):
        Settings.from_env()


def test_is_allowed_rules(settings_factory):
    public = settings_factory(admin_ids=frozenset({ADMIN}))
    assert public.is_allowed(STRANGER) and public.is_admin(ADMIN) and not public.is_admin(STRANGER)
    private = settings_factory(
        access_mode="private", admin_ids=frozenset({ADMIN}), allowed_user_ids=frozenset({FRIEND})
    )
    assert private.is_allowed(ADMIN) and private.is_allowed(FRIEND)
    assert not private.is_allowed(STRANGER) and not private.is_allowed(None)


# --- Access gate --------------------------------------------------------------


async def test_gate_allows_admin_and_allowlisted(make_context, fake_provider):
    ctx = private_ctx(make_context, fake_provider)
    for uid in (ADMIN, FRIEND):
        await access_gate(make_message_update("dune", uid=uid), ctx)  # does not raise
    assert ctx.application.bot_data["store"].stats.users == {ADMIN, FRIEND}


async def test_gate_blocks_stranger_message(make_context, fake_provider):
    ctx = private_ctx(make_context, fake_provider)
    upd = make_message_update("dune", uid=STRANGER)
    with pytest.raises(ApplicationHandlerStop):
        await access_gate(upd, ctx)
    text = upd.message.reply_html.call_args.args[0]
    assert "private" in text and str(STRANGER) in text
    stats = ctx.application.bot_data["store"].stats
    assert stats.denied == 1 and stats.denied_users == {STRANGER}


async def test_gate_blocks_stranger_button(make_context, fake_provider):
    ctx = private_ctx(make_context, fake_provider)
    upd = make_callback_update("m:1:0", uid=STRANGER)
    with pytest.raises(ApplicationHandlerStop):
        await access_gate(upd, ctx)
    upd.callback_query.answer.assert_awaited_with("🔒 This bot is private.", show_alert=True)


async def test_gate_lets_stranger_use_whoami(make_context, fake_provider):
    ctx = private_ctx(make_context, fake_provider)
    upd = make_message_update("/whoami@MBot", uid=STRANGER)
    await access_gate(upd, ctx)  # does not raise
    await whoami(upd, ctx)
    text = upd.message.reply_html.call_args.args[0]
    assert str(STRANGER) in text and "no access" in text


async def test_gate_public_mode_allows_everyone(make_context, fake_provider):
    ctx = make_context(fake_provider, admin_ids=frozenset({ADMIN}))
    await access_gate(make_message_update("dune", uid=STRANGER), ctx)


# --- Admin commands -----------------------------------------------------------


async def test_admin_commands_reject_non_admin(make_context, fake_provider):
    ctx = private_ctx(make_context, fake_provider)
    for cmd in (stats_cmd, health_cmd):
        upd = make_message_update("/x", uid=FRIEND)
        await cmd(upd, ctx)
        assert upd.message.reply_text.call_args.args[0] == "This command is for admins only."
        upd.message.reply_html.assert_not_awaited()


async def test_stats_counts_activity(make_context, fake_provider):
    ctx = private_ctx(make_context, fake_provider)
    await access_gate(make_message_update("dune", uid=FRIEND), ctx)
    await on_text(make_message_update("dune", uid=FRIEND), ctx)
    with pytest.raises(ApplicationHandlerStop):
        await access_gate(make_message_update("x", uid=STRANGER), ctx)

    upd = make_message_update("/stats", uid=ADMIN)
    await stats_cmd(upd, ctx)
    text = upd.message.reply_html.call_args.args[0]
    assert "Searches: 1" in text
    assert "Users seen: 1" in text
    assert "Denied updates: 1 from 1 user(s)" in text
    assert str(STRANGER) in text


async def test_health_reports_provider_check(make_context, fake_provider):
    async def healthy():
        return HealthReport(ok=True, detail="GET /health -> HTTP 200", latency_ms=12.3)

    fake_provider.health = healthy
    fake_provider.base_url = "https://api.test"
    ctx = private_ctx(make_context, fake_provider)
    upd = make_message_update("/health", uid=ADMIN)
    await health_cmd(upd, ctx)
    text = upd.message.reply_html.call_args.args[0]
    assert "Check: ✅ GET /health -&gt; HTTP 200 (12 ms)" in text
    assert "api.test" in text
