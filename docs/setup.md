# Setup

## Running locally

```bash
source .venv/bin/activate          # Always activate venv first
cp .env.example .env               # Fill in API keys
python -m uvicorn app.main:app --reload
```

SQLite DB lives at `data/wonderland.db`. Created automatically on first run.

## Environment variables

See `.env.example`. Key ones:
- `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET` — shared app used only for server-side lineup resolution via Client Credentials (not per-user OAuth; users bring their own credentials)
- `SPOTIFY_REDIRECT_URI` — the URL friends paste into their own dev app's Redirect URIs
- `SKIDDLE_API_KEY`, `DICE_API_KEY` — Event scraper API keys
- `LAST_FM_API_KEY` — Last.fm genre backfill
- `SESSION_SECRET`, `FERNET_KEY` — Session signing and token encryption
- `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD` — Gmail SMTP for magic-link sends (2FA + app password required)
- `ADMIN_EMAILS` — Comma-separated admin emails
- `EVENTBRITE_TOKEN`, `TICKETMASTER_API_KEY` — Additional scraper auth

## Auth model

Users sign in with a magic link sent to their email. On first login they're
routed to `/setup/spotify` to paste their own Spotify Client ID + Secret
(so each friend uses their own 5-user Dev Mode quota rather than sharing
this app's).

## Deploying this change

**One-time destructive migration wipes existing user data.** Before deploy:

1. Snapshot the DB:
   ```bash
   sqlite3 data/wonderland.db ".backup data/wonderland.db.pre-magiclink.bak"
   ```
2. Set new env vars on the server (`/etc/wonderland.env`): `GMAIL_ADDRESS`,
   `GMAIL_APP_PASSWORD`, `ADMIN_EMAILS`. Rotate `SESSION_SECRET` too — pre-wipe
   session cookies would otherwise resolve to fresh user IDs on the new schema.
3. Deploy as normal. Migration runs on lifespan startup.
4. Rollback: restore the `.bak` file, `systemctl restart wonderland`.
