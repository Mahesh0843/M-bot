from types import SimpleNamespace

import pytest
from aiohttp import web

import bot
import preflight
from config import ProviderConfig
from preflight import (
    FAIL,
    PASS,
    WARN,
    check_data_dir,
    check_settings,
    check_telegram,
    print_report,
    run_checks,
)


def statuses(checks, name=None):
    return [c.status for c in checks if name is None or c.name == name]


def api(results, links, status=200):
    async def search(request):
        if status != 200:
            return web.Response(status=status)
        return web.json_response(results)

    async def get_links(request):
        return web.json_response(links)

    app = web.Application()
    app.router.add_get("/search", search)
    app.router.add_get("/links/{mid}", get_links)
    return app


def test_settings_warnings(settings_factory):
    checks = check_settings(settings_factory("http://remote.example", monitor_port=0))
    names = {c.name: c.status for c in checks}
    assert names["admins"] == WARN and names["monitoring"] == WARN and names["provider default"] == WARN

    good = settings_factory(
        "https://api.example",
        admin_ids=frozenset({1}),
        monitor_port=9090,
        webhook_url="https://b",
        webhook_secret="s",
    )
    assert set(statuses(check_settings(good))) == {PASS}

    exposed = settings_factory("https://api.example", monitor_port=9090, monitor_host="0.0.0.0")
    assert "METRICS_TOKEN" in next(c.detail for c in check_settings(exposed) if c.name == "monitoring")


def test_data_dir(settings_factory, tmp_path):
    assert check_data_dir(settings_factory(data_dir=str(tmp_path / "d"))).status == PASS
    assert check_data_dir(settings_factory(persistence=False)).status == WARN
    blocker = tmp_path / "file"
    blocker.write_text("x")
    assert check_data_dir(settings_factory(data_dir=str(blocker / "sub"))).status == FAIL


async def test_providers_pass(api_server, settings_factory, tmp_path):
    url = await api_server(api([{"title": "Dune", "id": "1"}], [{"quality": "4K", "url": "https://x"}]))
    checks = await run_checks(settings_factory(url, data_dir=str(tmp_path)), "dune", telegram=False)
    provider_checks = [c for c in checks if c.name == "provider default"]
    assert statuses(provider_checks) == [PASS, PASS]
    assert "1 result(s)" in provider_checks[0].detail and "4K" in provider_checks[1].detail
    assert print_report(checks) == 0


async def test_providers_problems(api_server, settings_factory, tmp_path):
    empty = await api_server(api([], []))
    no_links = await api_server(
        api([{"title": "Dune", "id": "1"}], [{"quality": "4K", "url": "http://plain"}])
    )
    broken = await api_server(api([], [], status=404))
    settings = settings_factory(
        "",
        data_dir=str(tmp_path),
        providers=(
            ProviderConfig("empty", empty),
            ProviderConfig("plain", no_links),
            ProviderConfig("broken", broken),
        ),
    )
    checks = await run_checks(settings, "dune", telegram=False)
    assert statuses(checks, "provider empty") == [WARN]
    assert statuses(checks, "provider plain") == [PASS, PASS, WARN]
    assert statuses(checks, "provider broken") == [FAIL]
    assert print_report(checks) == 1


class FakeBot:
    def __init__(self, token, *, me=None, webhook=None, error=None):
        self.me, self.webhook, self.error = me, webhook, error

    async def __aenter__(self):
        if self.error:
            raise self.error
        return self

    async def __aexit__(self, *exc):
        return False

    async def get_me(self):
        return self.me

    async def get_webhook_info(self):
        return self.webhook


@pytest.fixture
def fake_bot(monkeypatch):
    def install(**kw):
        monkeypatch.setattr("telegram.Bot", lambda token: FakeBot(token, **kw))

    return install


async def test_telegram_ok_and_webhook_warning(fake_bot, settings_factory):
    me = SimpleNamespace(username="mbot", id=5)
    fake_bot(
        me=me,
        webhook=SimpleNamespace(url="https://old", last_error_message="timeout", pending_update_count=2),
    )
    checks = await check_telegram(settings_factory())
    assert statuses(checks) == [PASS, WARN, WARN, PASS]
    assert "@mbot" in checks[0].detail


async def test_telegram_bad_token(fake_bot, settings_factory):
    from telegram.error import InvalidToken, NetworkError

    fake_bot(error=InvalidToken())
    assert "rejected" in (await check_telegram(settings_factory()))[0].detail
    fake_bot(error=NetworkError("offline"))
    assert "cannot reach" in (await check_telegram(settings_factory()))[0].detail


def test_main_config_error(monkeypatch, capsys):
    monkeypatch.setattr("config.load_dotenv", lambda: None)
    monkeypatch.delenv("API_BASE_URL", raising=False)
    monkeypatch.delenv("PROVIDERS", raising=False)
    assert preflight.main("x", telegram=False) == 1
    assert "FAIL  config" in capsys.readouterr().out


def test_bot_check_flag(monkeypatch):
    calls = []
    monkeypatch.setattr(preflight, "main", lambda query, telegram: calls.append((query, telegram)) or 0)
    with pytest.raises(SystemExit) as exc:
        bot.main(["--check", "--query", "dune", "--skip-telegram"])
    assert exc.value.code == 0 and calls == [("dune", False)]
