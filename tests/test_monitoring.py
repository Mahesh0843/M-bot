import io
import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp.test_utils import TestClient, TestServer

import bot
from access_policy import AccessPolicy
from config import ConfigError, ProviderConfig, Settings
from models import SearchResult
from monitoring import JsonFormatter, MonitorServer, RedactFilter, readiness, render_metrics, setup_logging
from providers import ApiProvider, MultiProvider
from providers.base import ProviderError
from storage import StateStore
from tests.test_multi import Named

TOKEN = "123456:SECRET-bot-token"


# --- logging ----------------------------------------------------------------------


def _capture(fmt, secrets=(TOKEN,)):
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.addFilter(RedactFilter(secrets))
    handler.setFormatter(JsonFormatter() if fmt == "json" else logging.Formatter("%(message)s"))
    logger = logging.getLogger(f"test.{fmt}")
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.DEBUG)
    return logger, stream


def test_redacts_token_in_message_args_and_traceback():
    logger, stream = _capture("text")
    logger.info("calling https://api.telegram.org/bot%s/getMe", TOKEN)
    try:
        raise RuntimeError(f"bad url .../bot{TOKEN}/x")
    except RuntimeError:
        logger.exception("failed")
    out = stream.getvalue()
    assert TOKEN not in out
    assert "bot***/getMe" in out and "bad url .../bot***/x" in out


def test_short_or_empty_secrets_ignored():
    assert RedactFilter(["", None, "abc"]).secrets == []


def test_json_formatter_fields_and_extras():
    logger, stream = _capture("json")
    logger.warning("hello %s", "world", extra={"user_id": 42, "obj": object()})
    data = json.loads(stream.getvalue())
    assert data["level"] == "WARNING" and data["msg"] == "hello world" and data["user_id"] == 42
    assert data["ts"].endswith("Z") and data["obj"].startswith("<object")


def test_json_formatter_exception():
    logger, stream = _capture("json")
    try:
        raise ZeroDivisionError("division by zero")
    except ZeroDivisionError:
        logger.exception("boom")
    assert "ZeroDivisionError" in json.loads(stream.getvalue())["exc"]


def test_setup_logging_replaces_handlers():
    root = logging.getLogger()
    saved_handlers, saved_level = root.handlers[:], root.level
    try:
        setup_logging("DEBUG", "json", [TOKEN])
        assert len(root.handlers) == 1 and isinstance(root.handlers[0].formatter, JsonFormatter)
        assert logging.getLogger("httpx").level == logging.WARNING
    finally:
        root.handlers = saved_handlers
        root.setLevel(saved_level)


# --- config ------------------------------------------------------------------------


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr("config.load_dotenv", lambda: None)
    for name in (
        "LOG_FORMAT",
        "MONITOR_PORT",
        "MONITOR_HOST",
        "METRICS_TOKEN",
        "WEBHOOK_URL",
        "PORT",
        "PROVIDERS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BOT_TOKEN", "t")
    monkeypatch.setenv("API_BASE_URL", "https://api.test")
    return monkeypatch


def test_monitoring_settings(env):
    env.setenv("LOG_FORMAT", "JSON")
    env.setenv("MONITOR_PORT", "9090")
    env.setenv("MONITOR_HOST", "0.0.0.0")
    env.setenv("METRICS_TOKEN", "metrics-secret")
    s = Settings.from_env()
    assert (s.log_format, s.monitor_port, s.monitor_host) == ("json", 9090, "0.0.0.0")
    assert "metrics-secret" not in repr(s)
    env.delenv("MONITOR_PORT")
    assert Settings.from_env().monitor_port == 0


@pytest.mark.parametrize(
    "extra,match",
    [
        ({"LOG_FORMAT": "xml"}, "LOG_FORMAT"),
        ({"MONITOR_PORT": "70000"}, "65535"),
        ({"MONITOR_PORT": "8080", "WEBHOOK_URL": "https://b.example", "PORT": "8080"}, "differ"),
    ],
)
def test_monitoring_settings_errors(env, extra, match):
    for k, v in extra.items():
        env.setenv(k, v)
    with pytest.raises(ConfigError, match=match):
        Settings.from_env()


# --- metrics / readiness ---------------------------------------------------------------


def fake_app(provider, settings_factory, running=True):
    settings = settings_factory()
    store = StateStore(None)
    data = {
        "provider": provider,
        "store": store,
        "access": AccessPolicy(settings, store),
        "settings": settings,
    }
    return SimpleNamespace(bot_data=data, running=running)


def parse(text):
    out = {}
    for line in text.splitlines():
        if line and not line.startswith("#"):
            key, value = line.rsplit(" ", 1)
            out[key] = float(value)
    return out


def test_metrics_single_provider(settings_factory):
    provider = ApiProvider(settings_factory("https://one.test"))
    provider.requests_ok, provider.requests_failed, provider.last_latency_ms = 5, 2, 250.0
    app = fake_app(provider, settings_factory)
    stats = app.bot_data["store"].stats
    stats.searches, stats.updates, stats.users = 3, 10, {1, 2}
    app.bot_data["store"].blocked.add(9)
    text = render_metrics(app)
    metrics = parse(text)
    assert metrics["mbot_up"] == 1
    assert metrics["mbot_searches_total"] == 3 and metrics["mbot_updates_total"] == 10
    assert metrics["mbot_users_seen"] == 2 and metrics["mbot_blocked_users"] == 1
    assert metrics['mbot_provider_requests_total{provider="default",outcome="ok"}'] == 5
    assert metrics['mbot_provider_requests_total{provider="default",outcome="failed"}'] == 2
    assert metrics['mbot_provider_last_latency_seconds{provider="default"}'] == 0.25
    assert metrics['mbot_provider_in_rotation{provider="default"}'] == 1
    assert 'mbot_build_info{version="' in text
    assert text.count("# TYPE mbot_provider_requests_total counter") == 1


async def test_metrics_and_readiness_multi(settings_factory):
    a, b = Named("a", fail=True), Named('we"ird', [SearchResult("1", "X")])
    m = MultiProvider([a, b], timeout=1, breaker_threshold=1)
    await m.search("q")  # a opens its breaker
    app = fake_app(m, settings_factory)
    metrics = parse(render_metrics(app))
    assert metrics['mbot_provider_in_rotation{provider="a"}'] == 0
    assert metrics['mbot_provider_in_rotation{provider="we\\"ird"}'] == 1
    assert metrics['mbot_provider_consecutive_failures{provider="a"}'] == 1

    ok, body = readiness(app)
    assert ok and body["providers_in_rotation"] == 1

    b.fail = True
    with pytest.raises(ProviderError):
        await m.search("q")
    ok, body = readiness(app)
    assert not ok and body["providers_in_rotation"] == 0


def test_readiness_requires_running_app(settings_factory):
    app = fake_app(ApiProvider(settings_factory("https://one.test")), settings_factory, running=False)
    ok, body = readiness(app)
    assert not ok and body["bot_running"] is False


# --- HTTP server ------------------------------------------------------------------------


@pytest.fixture
async def client_for(settings_factory):
    clients = []

    async def make(running=True, token=None):
        app = fake_app(ApiProvider(settings_factory("https://one.test")), settings_factory, running)
        server = MonitorServer(app, "127.0.0.1", 0, token)
        client = TestClient(TestServer(server.make_web_app()))
        await client.start_server()
        clients.append(client)
        return client

    yield make
    for c in clients:
        await c.close()


async def test_healthz_and_readyz(client_for):
    client = await client_for(running=False)
    resp = await client.get("/healthz")
    assert resp.status == 200 and (await resp.json())["status"] == "ok"
    assert (await client.get("/readyz")).status == 503

    client = await client_for(running=True)
    resp = await client.get("/readyz")
    assert resp.status == 200 and (await resp.json())["status"] == "ready"


async def test_metrics_endpoint_token(client_for):
    client = await client_for(token="metrics-secret")
    assert (await client.get("/metrics")).status == 401
    assert (await client.get("/metrics", headers={"Authorization": "Bearer nope"})).status == 401
    resp = await client.get("/metrics", headers={"Authorization": "Bearer metrics-secret"})
    assert resp.status == 200 and "mbot_up 1" in await resp.text()

    open_client = await client_for()
    assert (await open_client.get("/metrics")).status == 200


async def test_monitor_server_start_stop(settings_factory):
    app = fake_app(ApiProvider(settings_factory("https://one.test")), settings_factory)
    server = MonitorServer(app, "127.0.0.1", 0)
    await server.start()
    await server.stop()
    await server.stop()  # idempotent


# --- provider status alerts ------------------------------------------------------------


async def test_breaker_open_and_recover_callbacks(monkeypatch):
    now = [100.0]
    monkeypatch.setattr("providers.multi.time.monotonic", lambda: now[0])
    events = []

    async def on_change(provider, paused, detail):
        events.append((provider.name, paused, detail))

    a, b = Named("a", fail=True), Named("b", [SearchResult("1", "X")])
    m = MultiProvider([a, b], timeout=1, breaker_threshold=2, breaker_cooldown=30, on_status_change=on_change)
    await m.search("q")
    await m.search("q")
    assert events == [("a", True, "a down")]
    now[0] += 31
    a.fail = False
    await m.search("q")
    await m.search("q")
    assert events[1:] == [("a", False, "recovered")]


async def test_callback_errors_do_not_break_search():
    async def broken(*args):
        raise RuntimeError("nope")

    m = MultiProvider(
        [Named("a", fail=True), Named("b", [SearchResult("1", "X")])],
        timeout=1,
        breaker_threshold=1,
        on_status_change=broken,
    )
    assert len(await m.search("q")) == 1


async def test_status_alert_sends_to_admins(settings_factory):
    settings = settings_factory(
        "",
        admin_ids=frozenset({7}),
        providers=(ProviderConfig("a", "https://a"), ProviderConfig("b", "https://b")),
    )
    app = SimpleNamespace(bot=SimpleNamespace(send_message=AsyncMock()), bot_data={"settings": settings})
    alert = bot.make_status_alert(app)
    provider = Named("a")
    await alert(provider, True, "HTTP 503")
    await alert(provider, True, "HTTP 503")  # rate limited per provider+state
    await alert(provider, False, "recovered")
    texts = [c.args[1] for c in app.bot.send_message.await_args_list]
    assert len(texts) == 2 and "paused" in texts[0] and "HTTP 503" in texts[0] and "recovered" in texts[1]


def test_build_app_wires_status_alert(settings_factory):
    settings = settings_factory(
        "",
        bot_token="1:x",
        persistence=False,
        providers=(ProviderConfig("a", "https://a"), ProviderConfig("b", "https://b")),
    )
    app = bot.build_app(settings)
    assert app.bot_data["provider"].on_status_change is not None
