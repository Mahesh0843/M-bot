# M-bot

M-bot is a modular Telegram bot that searches for movies through an external REST API you configure. It contains no scraping logic: every backend is a pluggable **provider**.

## Features
- Send a title to get paginated results (◀ Prev / Next ▶).
- Tap a title to get one button per available quality, plus ⬅ Back.
- Retries with exponential backoff, plus an in-memory TTL cache for API calls.
- A per-user cooldown, and expired-button handling after restarts or newer searches.
- Long polling or webhook mode, a Docker image and GitHub Actions CI.

## Quick start
```bash
cp .env.example .env   # set BOT_TOKEN and API_BASE_URL
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python bot.py
```

### Try it without a real API
```bash
python scripts/mock_api.py              # serves http://localhost:8081
API_BASE_URL=http://localhost:8081 python bot.py
```
Then send `sample` or `sintel` to your bot.

## Configuration
| Variable | Default | Purpose |
|---|---|---|
| `BOT_TOKEN` | — (required) | Token from @BotFather |
| `API_BASE_URL` | — (required) | Base URL of your API |
| `API_KEY` | – | Sent as `Authorization: Bearer …` |
| `PROVIDER` | `api` | Registered provider name |
| `SEARCH_PATH` | `/search` | Search endpoint (`?query=` is appended) |
| `LINKS_PATH` | `/links/{movie_id}` | Links endpoint; must contain `{movie_id}` |
| `REQUEST_TIMEOUT` | `15` | HTTP timeout, in seconds |
| `CACHE_TTL` | `300` | Response cache, in seconds (`0` turns it off) |
| `RESULTS_PER_PAGE` | `5` | Results per page |
| `LOG_LEVEL` | `INFO` | Logging level |
| `WEBHOOK_URL` | – | Public `https://` URL; when set, the bot uses webhooks instead of polling |
| `WEBHOOK_PATH` | `/webhook` | Webhook path |
| `WEBHOOK_SECRET` | – | Secret token that Telegram echoes back on each webhook request |
| `PORT` | `8080` | Port the webhook server listens on |

### Expected API
```
GET {API_BASE_URL}{SEARCH_PATH}?query=<text>  -> [{"title": "Movie Name", "id": "123"}]
GET {API_BASE_URL}{LINKS_PATH}                -> [{"quality": "4K", "url": "https://..."}]
```
The provider drops malformed items and any link that isn't `http(s)`.

## Project layout
```
bot.py                 entry point: builds the Application, polling or webhook
config.py              Settings loaded from the environment, with validation
models.py              SearchResult, Link
keyboards.py           inline keyboards and callback-data formats
handlers/              start, search, callbacks (pagination, links, back)
providers/
  base.py              BaseProvider interface + ProviderError
  api_provider.py      REST implementation (aiohttp, retries, cache)
  cache.py             async TTL cache
  __init__.py          provider registry (PROVIDER=<name>)
scripts/mock_api.py    local fake API for development
tests/                 pytest suite
```

## Adding a provider
1. Create `providers/my_provider.py`:
   ```python
   from models import Link, SearchResult
   from providers.base import BaseProvider

   class MyProvider(BaseProvider):
       def __init__(self, settings): ...
       async def search(self, query) -> list[SearchResult]: ...
       async def get_links(self, movie_id) -> list[Link]: ...
   ```
2. Register it in `providers/__init__.py`: `PROVIDERS["mine"] = MyProvider`.
3. Run with `PROVIDER=mine`.

Handlers depend only on `BaseProvider` and the models, so nothing else changes.

## Docker
```bash
docker compose up -d --build
```
For webhook mode, set `WEBHOOK_URL` and uncomment `ports` in `docker-compose.yml`.

## Development
```bash
pip install -r requirements-dev.txt
pytest
ruff check . && ruff format --check .
```

Point the bot only at APIs whose content you're licensed to distribute.
