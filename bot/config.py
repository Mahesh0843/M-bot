from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    bot_token: str
    tmdb_api_key: str
    default_region: str = "IN"
    default_lang: str = "en"
    db_path: str = "data/bot.db"

    # Webhook mode (optional). If webhook_url is empty, long polling is used.
    webhook_url: str = ""
    webhook_path: str = "/webhook"
    webhook_secret: str = ""
    web_host: str = "0.0.0.0"
    web_port: int = 8080

    throttle_seconds: float = 0.7
