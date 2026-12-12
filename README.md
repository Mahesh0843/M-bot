# M-bot: Telegram Movie Search Bot

Search any movie or series and get details, trailers and **where to watch it legally** in your country, with hints for services that stream in 4K.

Data comes from [TMDB](https://www.themoviedb.org/). Streaming availability is provided by JustWatch through TMDB.

## Features
- Send a title to get paginated search results across movies and TV
- Title card: poster, rating, runtime, genres, cast, overview, ▶️ trailer
- 📺 Where to watch: Stream / Free / Rent / Buy for your region, with 4K hints
- ➕ Watchlist (`/watchlist`), 🎯 similar titles
- `/trending`, `/upcoming`, `/lang te|hi|ta|ml|kn|en|ko|ja`
- `/region` to switch country (default `IN`)
- Inline mode: `@YourBot title` in any chat

## Setup
1. Create a bot with [@BotFather](https://t.me/BotFather) and copy the token. For inline mode, also send `/setinline` there.
2. Get a free TMDB API key at themoviedb.org → Settings → API.
3. Configure and run:
   ```bash
   cp .env.example .env   # fill in BOT_TOKEN and TMDB_API_KEY
   python -m venv .venv && . .venv/bin/activate
   pip install -r requirements.txt
   python -m bot
   ```
   Or with Docker: `docker compose up -d --build`

For production you can set `WEBHOOK_URL` (a public HTTPS URL) to use webhooks instead of long polling.

## Architecture
```
bot/
  __main__.py      entrypoint, dispatcher wiring, polling/webhook
  config.py        settings from .env
  handlers/        thin Telegram handlers (start, search, details, watchlist, discover, inline)
  services/        tmdb.py (API client + cache + retries), watch.py (provider grouping, 4K hints)
  storage/db.py    SQLite: users, watchlist, response cache with TTL
  ui/              message formatters and inline keyboards
  middlewares/     per-user throttling, user registration
```
Handlers call services and render through `ui/`. Services hold no Telegram types, so they can be tested with mocked HTTP.

## Tests
```bash
pip install -r requirements-dev.txt
pytest
```

## Note on 4K
TMDB doesn't report resolution per title. The "4K on some plans" label means the service offers 4K in general (for example, Netflix Premium or Prime Video). It doesn't guarantee that this specific title is available in 4K.
