# Going live

This guide covers the steps from "it runs on my laptop" to a bot that runs 24/7.

## 1. Launch checklist
- [ ] **Bot token:**
  - If a token has ever been pasted into a chat, an issue or a commit, revoke it: @BotFather → `/revoke`.
  - Put the new token only in `.env` on the server. `.env` is git-ignored and must never be committed.
- [ ] **API:** set `API_BASE_URL`, or `PROVIDERS` + `PROVIDER_<NAME>_BASE_URL`. Add `API_KEY` if your API needs it. Point the bot only at APIs whose content you're licensed to distribute.
- [ ] **Admins:** set `ADMIN_IDS` to your Telegram ID. Send `/whoami` to the bot to see it.
- [ ] **Access:** choose `ACCESS_MODE`, `public` or `private`.
- [ ] **Checks pass:** run the preflight. It must end in `READY`; read every `WARN`.
  ```bash
  python bot.py --check --query "a title your API has"
  ```
- [ ] **Single instance:** run one copy only. Telegram rejects a second process polling the same token (409 Conflict), and two copies would overwrite each other's `state.json`.

## 2. Pick a way to run it

### Option A: Docker Compose (recommended)
```bash
git clone <your repo> m-bot && cd m-bot
cp .env.example .env && nano .env
docker compose run --rm bot python bot.py --check --query "dune"
docker compose up -d --build
docker compose ps        # STATUS shows "healthy" after ~30 s
docker compose logs -f
```
- The image runs as a non-root user, logs JSON, and serves `/healthz` on 9090 inside the container, which the `HEALTHCHECK` uses.
- State lives on the `bot-data` volume.

### Option B: systemd (no Docker)
```bash
sudo useradd --system --home /opt/m-bot --shell /usr/sbin/nologin mbot
sudo git clone <your repo> /opt/m-bot && cd /opt/m-bot
sudo python3 -m venv .venv && sudo .venv/bin/pip install -r requirements.txt
sudo cp .env.example .env && sudo nano .env
sudo mkdir -p data && sudo chown -R mbot:mbot data && sudo chmod 600 .env
sudo -u mbot .venv/bin/python bot.py --check
sudo cp deploy/mbot.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now mbot
journalctl -u mbot -f
```

### Option C: webhook mode (optional)
Polling works everywhere, needs no domain, and is fine for most bots. Use a webhook only if you have a domain and want push delivery.
1. Point a DNS record (e.g. `bot.example.com`) at the server.
2. In `.env`, set:
   - `WEBHOOK_URL=https://bot.example.com`
   - `WEBHOOK_SECRET=<random 32+ chars of A-Z a-z 0-9 _ ->`
   - `PORT=8080`
3. Edit `deploy/Caddyfile`: set your domain, and use `reverse_proxy bot:8080` when running under Compose.
4. Start it:
   ```bash
   docker compose -f docker-compose.yml -f deploy/docker-compose.webhook.yml up -d --build
   ```
5. Run `python bot.py --check` again. It reports any webhook error Telegram has seen.

## 3. Verify in Telegram
1. Send `/start`, then a title. Page through the results, open one and press Back.
2. Send `/whoami`; it should show `Role: admin`.
3. Send `/health`; every provider should show ✅ or ➖ and none should show ❌.
4. Send `/stats`; the counters should be moving.
5. In private mode, ask a friend to message the bot. They should get "🔒 private" plus their ID; then `/allow <id>` them.

## 4. Monitoring
- **Liveness and readiness probes:** `GET /healthz` and `GET /readyz` on `MONITOR_PORT`.
- **Prometheus:** see `deploy/prometheus.yml`. It includes example alerts for bot down, provider paused and error spikes.
- **Alerts in Telegram:** admins get a DM for unhandled errors and for a provider being paused or recovering.
- **Reaching `/metrics` from outside:** set `MONITOR_HOST=0.0.0.0` and `METRICS_TOKEN`, and publish the port only to trusted networks.

## 5. Backups
Only `state.json` matters: it holds the access lists and lifetime stats. `sessions.pickle` is disposable.
```bash
# Docker volume
docker compose cp bot:/app/data/state.json ./backup-state-$(date +%F).json
# systemd
sudo cp /opt/m-bot/data/state.json ~/backup-state-$(date +%F).json
```
To restore, stop the bot, put the file back in `DATA_DIR`, and start the bot.

## 6. Upgrades and rollback
```bash
git pull
docker compose run --rm bot python bot.py --check
docker compose up -d --build        # systemd: sudo systemctl restart mbot
```
- **Rollback:** `git checkout <previous tag or commit>`, then `docker compose up -d --build`.
- **State compatibility:** `state.json` is versioned, and unknown fields are ignored.

## 7. Troubleshooting
| Symptom | Cause / fix |
|---|---|
| `Configuration error: …` at start | The message names the variable; compare it with `.env.example` |
| `409 Conflict: terminated by other getUpdates request` | Two copies are running with the same token; stop one |
| Bot silent, `--check` says token rejected | The token was revoked or mistyped; get the current one from @BotFather |
| "The search service is unavailable" | Every provider failed. Check `/health` and the provider's `Last error` |
| Buttons say "search expired" | Normal after `SESSION_TTL`, or after the user started a newer search |
| Container `unhealthy` | The event loop is stuck or the bot crashed; check `docker compose logs` |
| `/stats` and `/health` say admins only | Your ID isn't in `ADMIN_IDS`; check it with `/whoami`, then restart |
