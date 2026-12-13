import pytest

from config import ConfigError, Settings


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.setattr("config.load_dotenv", lambda: None)
    for name in (
        "BOT_TOKEN",
        "API_BASE_URL",
        "LINKS_PATH",
        "RESULTS_PER_PAGE",
        "PROVIDER",
        "WEBHOOK_URL",
        "WEBHOOK_PATH",
        "WEBHOOK_SECRET",
        "PORT",
    ):
        monkeypatch.delenv(name, raising=False)


def test_defaults(monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "SECRET-TOKEN")
    monkeypatch.setenv("API_BASE_URL", "https://api.test/")
    s = Settings.from_env()
    assert s.api_base_url == "https://api.test"
    assert s.links_path == "/links/{movie_id}"
    assert "SECRET-TOKEN" not in repr(s)


def test_missing_required():
    with pytest.raises(ConfigError, match="BOT_TOKEN, API_BASE_URL"):
        Settings.from_env()


@pytest.mark.parametrize(
    "name,value,match",
    [
        ("API_BASE_URL", "ftp://x", "http"),
        ("LINKS_PATH", "/links", "movie_id"),
        ("RESULTS_PER_PAGE", "zero", "integer"),
        ("RESULTS_PER_PAGE", "0", ">= 1"),
    ],
)
def test_invalid(monkeypatch, name, value, match):
    monkeypatch.setenv("BOT_TOKEN", "t")
    monkeypatch.setenv("API_BASE_URL", "https://api.test")
    monkeypatch.setenv(name, value)
    with pytest.raises(ConfigError, match=match):
        Settings.from_env()


def test_unknown_provider(settings_factory):
    from providers import get_provider

    with pytest.raises(ConfigError, match="Unknown provider type"):
        get_provider(settings_factory(provider="nope"))


def test_webhook_settings(monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "t")
    monkeypatch.setenv("API_BASE_URL", "https://api.test")
    monkeypatch.setenv("WEBHOOK_URL", "https://bot.example.com/")
    monkeypatch.setenv("WEBHOOK_PATH", "hook")
    monkeypatch.setenv("WEBHOOK_SECRET", "abc_123")
    s = Settings.from_env()
    assert (s.webhook_url, s.webhook_path, s.port) == ("https://bot.example.com", "/hook", 8080)
    assert "abc_123" not in repr(s)


@pytest.mark.parametrize(
    "name,value", [("WEBHOOK_URL", "http://insecure.example"), ("WEBHOOK_SECRET", "bad secret!")]
)
def test_webhook_invalid(monkeypatch, name, value):
    monkeypatch.setenv("BOT_TOKEN", "t")
    monkeypatch.setenv("API_BASE_URL", "https://api.test")
    monkeypatch.setenv(name, value)
    with pytest.raises(ConfigError):
        Settings.from_env()
