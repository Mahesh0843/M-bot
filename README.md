# M-bot

Modular Telegram bot that searches for movies through an external REST API.

## Setup
```bash
cp .env.example .env   # set BOT_TOKEN and API_BASE_URL
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python bot.py
```

## Structure
- `bot.py` – Telegram handlers (`/start`, text search, inline-button selection)
- `providers/base.py` – `BaseProvider` interface (`search`, `get_links`)
- `providers/api_provider.py` – `ApiProvider`, HTTP client for `API_BASE_URL`

Expected API: `GET /search?query=…` → `[{"title","id"}]`, `GET /links/<id>` → `[{"quality","url"}]`.
Edit `SEARCH_PATH` / `LINKS_PATH` in `ApiProvider` to match your service, or add another `BaseProvider` subclass and swap it in `bot.py`.
Point it only at an API whose content you are licensed to distribute.
