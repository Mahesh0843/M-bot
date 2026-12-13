# M-bot

M-bot is a modular Telegram bot that searches for movies through an external REST API you configure. It contains no scraping logic: every backend is a pluggable **provider**.

## Features
- Send a title to get paginated results (◀ Prev / Next ▶).
- Tap a title to get one button per available quality, plus ⬅ Back.
- Retries with exponential backoff, plus an in-memory TTL cache for API calls.
- Several APIs at once: merged, de-duplicated results, with a circuit breaker per provider.
- A per-user cooldown, and expired-button handling after restarts or newer searches.
- Long polling or webhook mode, a Docker image and GitHub Actions CI.

## Quick start
Requires Python 3.11+.

```bash
cp .env.example .env   # set BOT_TOKEN and API_BASE_URL
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python bot.py
```

Before going live, run the preflight check and read **[DEPLOY.md](DEPLOY.md)**:
```bash
python bot.py --check --query "a title your API has"
```
It checks config, the data folder, every provider (search, links, response shape) and the Telegram token. It ends with `READY` or `NOT READY`.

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
| `API_BASE_URL` | — (required unless `PROVIDERS` is set) | Base URL of your API |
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
| `ADMIN_IDS` | – | Admin Telegram user IDs, comma-separated |
| `ACCESS_MODE` | `public` | `public` lets anyone use the bot; `private` admits only admins and allowlisted users |
| `ALLOWED_USER_IDS` | – | Extra users allowed when `ACCESS_MODE=private` |
| `ADMIN_ALERTS` | `true` | Send unhandled errors to admins on Telegram, at most 1 per minute |
| `HEALTH_PATH` | – | API endpoint that `/health` checks, e.g. `/health` |
| `PERSISTENCE` | `true` | Save state to `DATA_DIR` |
| `DATA_DIR` | `data` | Where `state.json` and `sessions.pickle` are stored |
| `SESSION_TTL` | `86400` | Seconds before a search's buttons expire |
| `PROVIDERS` | – | Comma-separated provider names, for using several APIs (see below) |
| `AGGREGATE_TIMEOUT` | `20` | Seconds to wait for each provider before going ahead without it |
| `BREAKER_THRESHOLD` | `3` | Consecutive failures that pause a provider |
| `BREAKER_COOLDOWN` | `60` | Seconds a paused provider is skipped |
| `LOG_FORMAT` | `text` | `text`, or `json` for one JSON object per line |
| `MONITOR_PORT` | `0` (off; `9090` in Docker) | Port for `/healthz`, `/readyz` and `/metrics` |
| `MONITOR_HOST` | `127.0.0.1` | Set `0.0.0.0` so probes or Prometheus can reach it from outside |
| `METRICS_TOKEN` | – | If set, `/metrics` requires `Authorization: Bearer <token>` |

## Multiple providers
Set `PROVIDERS` to use several APIs at once:
```
PROVIDERS=main,backup
PROVIDER_MAIN_BASE_URL=https://api-one.example.com
PROVIDER_BACKUP_BASE_URL=https://api-two.example.com
PROVIDER_BACKUP_LABEL=Mirror
```
Per-provider settings: `PROVIDER_<NAME>_` followed by `BASE_URL` (required), `TYPE` (default `api`), `LABEL`, `API_KEY`, `SEARCH_PATH`, `LINKS_PATH`, `HEALTH_PATH` or `TIMEOUT`. When `PROVIDERS` is set, `API_BASE_URL`, `API_KEY` and the path settings are ignored.

How it works (`providers/multi.py`):
- **Search**:
  - Every provider is asked at the same time.
  - Results are interleaved in `PROVIDERS` order: the first result from each provider, then the second, and so on.
  - Results are merged by title, ignoring case, accents and punctuation. "Dune: Part Two" and "DUNE – part two" become one button that remembers each provider's ID.
- **Links**:
  - Only the providers that had the title are asked.
  - Duplicate URLs are dropped and the rest are sorted best quality first (4K, 1080p, 720p, …).
  - Each link is tagged with its provider, e.g. `4K · Mirror`.
- **Failures**:
  - A provider that errors or misses `AGGREGATE_TIMEOUT` is left out, and the others' answers are shown.
  - After `BREAKER_THRESHOLD` failures in a row, a provider is skipped for `BREAKER_COOLDOWN` seconds, then tried again.
  - The user sees an error only if every provider fails.
- **`/health`** shows each provider's status, live check, success and failure counts, and last error.

The title merge has a limit: two different films with the same title (a remake, say) become one result, and its links come from both. If your APIs return a year, adding it to the merge key would fix this.

With a single provider (just `API_BASE_URL`), the bot behaves exactly as before.

## Monitoring
Set `MONITOR_PORT` (the Docker image uses 9090) to start a small HTTP server inside the bot:

| Endpoint | Use | Returns |
|---|---|---|
| `/healthz` | Liveness | `200 {"status":"ok","version":…,"uptime_seconds":…}` whenever the bot's event loop responds |
| `/readyz` | Readiness | `200` while the bot is running and at least one provider is in rotation; `503` otherwise |
| `/metrics` | Prometheus | Counters and gauges (below); protect it with `METRICS_TOKEN` if exposed |

Metrics:
- **Bot:** `mbot_up`, `mbot_build_info`, `mbot_uptime_seconds`.
- **Activity (lifetime, persisted):**
  - `mbot_updates_total`, `mbot_searches_total`, `mbot_empty_searches_total`, `mbot_link_lookups_total`
  - `mbot_provider_errors_total`, `mbot_denied_total`, `mbot_errors_total`
- **Users and cache:** `mbot_users_seen`, `mbot_allowed_users`, `mbot_blocked_users`, `mbot_cache_entries`.
- **Per provider:**
  - `mbot_provider_requests_total{provider,outcome}`, `mbot_provider_last_latency_seconds`
  - `mbot_provider_in_rotation`, `mbot_provider_consecutive_failures`, `mbot_provider_skipped_total`

**Logs:**
- `LOG_FORMAT=json` writes one JSON object per line. The Docker image defaults to it.
- The bot token, API keys, the webhook secret and the metrics token are replaced with `***` in every log line and traceback.

**Alerts:** with several providers, admins get a DM when a provider is paused by its circuit breaker 🔴 and again when it recovers 🟢. These come on top of the error alerts from Phase 6.

The Docker image has a `HEALTHCHECK` that calls `/healthz`, so `docker ps` shows the container as healthy or unhealthy.

## Admin and access control
1. Send `/whoami` to your bot to get your numeric Telegram ID.
2. Put it in `.env` as `ADMIN_IDS=<your id>` and restart the bot.

Admins get:
- `/stats`: uptime, users seen, searches, link lookups, errors, denied users, cache size. The counters are lifetime totals and survive restarts.
- `/health`: the provider and API host, plus a live check of `HEALTH_PATH` if it's set. It also shows the last API success and the last API error.
- **Error alerts**: unhandled exceptions are sent to each admin by DM, at most one per minute.
- A command menu that includes `/stats` and `/health`. Each admin must `/start` the bot once to see it.

To make the bot private, set `ACCESS_MODE=private`. After that, only admins and allowed users can use it. Everyone else is told the bot is private and shown their ID, which they can send you to be added. `/whoami` always works.

### Managing users from Telegram
| Command | Effect |
|---|---|
| `/allow <id> [id …]` | Give access, and lift any block |
| `/deny <id> [id …]` | Remove access and block. Blocks work in public mode too |
| `/unblock <id> [id …]` | Lift a block. In private mode, the user still needs `/allow` |
| `/users` | List admins, allowed users (`.env` and `/allow`) and blocked users |

Admins can't be blocked. Changes made with these commands are saved to `DATA_DIR/state.json` and survive restarts. `.env` lists (`ADMIN_IDS`, `ALLOWED_USER_IDS`) are still respected, but a `/deny` overrides `ALLOWED_USER_IDS`.

Access checks run in a handler group (`-1`) before every other handler, in `handlers/access.py`.

## Persistence
With `PERSISTENCE=true` (the default), the bot stores two files in `DATA_DIR`:
- **`state.json`**: users added with `/allow`, users blocked with `/deny`, and lifetime stats.
  - It's readable JSON, written atomically and autosaved every 60 seconds and on shutdown.
  - If the file is ever corrupt, it's moved to `state.json.corrupt` and the bot starts fresh.
- **`sessions.pickle`**: each user's last search (python-telegram-bot `PicklePersistence`). Results buttons keep working after a restart until `SESSION_TTL` passes.

Back up `state.json` to keep your access lists. `sessions.pickle` can be deleted at any time. In Docker, both files live on the `bot-data` volume.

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
handlers/              access (gate + admin_only), admin (/stats, /health, /whoami),
                       start, search, callbacks (pagination, links, back)
stats.py               usage counters (lifetime totals)
storage.py             StateStore: state.json (access lists + stats), atomic writes
monitoring.py          logging (text/JSON, secret redaction), /healthz /readyz /metrics server
version.py             __version__
preflight.py           `python bot.py --check` pre-launch checks
deploy/                systemd unit, Caddy (webhook) and Prometheus examples
access_policy.py       who may use the bot: .env settings + runtime /allow, /deny
providers/
  base.py              BaseProvider interface + ProviderError
  api_provider.py      REST implementation (aiohttp, retries, cache)
  multi.py             MultiProvider: fan-out, merge, circuit breakers
  cache.py             async TTL cache
  __init__.py          provider registry + get_provider() (one provider or MultiProvider)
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
For webhook mode, see [DEPLOY.md](DEPLOY.md) (Option C).

## Development
```bash
pip install -r requirements-dev.txt
pytest
ruff check . && ruff format --check .
```

Point the bot only at APIs whose content you're licensed to distribute.
