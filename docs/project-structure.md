# Project Structure

```
app/
  main.py           - FastAPI app, lifespan (init_db + run_migration), auth middleware (require_spotify_linked), access-log token redaction
  config.py         - Pydantic BaseSettings, all env vars
  database.py       - SQLite engine (PRAGMA foreign_keys=ON), init_db, get_session
  models.py         - SQLModel table definitions (User, MagicLink, Artist, UserArtist, ArtistGenre, GenreClassification, UserGenreClassification, UserEvent, Event, EventSource, Match)
  auth.py           - Per-user Spotify OAuth, magic-link helpers, token/secret Fernet encryption, session helpers
  email.py          - Magic-link email sending via stdlib smtplib + Gmail SMTP
  migration.py      - Startup migrations (detect-and-fix), genre profile seeds
  scoring.py        - Auto-scoring (signal weights + genre multipliers), rescoring
  matching.py       - Fuzzy artist matching against event lineups
  events.py         - Event fetch orchestration, dedup by venue+date+city
  spotify.py        - Spotify import (artists, genres, signals), Last.fm backfill
  cities.py         - Multi-city config (London, Berlin) with per-scraper params
  templating.py     - Jinja2 template setup, admin identity check (email-based)

  routes/
    auth.py         - /login (magic-link form + send + confirm), /logout, /setup/spotify (BYO credential paste), /callback (Spotify OAuth completion), /choose-profile (manual profile switch)
    artists.py      - /artists, /artist/{id}, /import, progress endpoints
    genres.py       - /genres, /genre/{name}, classify, bulk-classify, reset
    events.py       - /events list (view + date/city/search filters), /event/{id} detail, /event/{id}/save and /unsave
    admin.py        - /admin, background event fetch + matching trigger

  scrapers/         - See app/scrapers/README.md
    base.py         - Shared utilities (RateLimiter, date parsing, price formatting)
    ra.py           - Resident Advisor (GraphQL)
    dice.py         - Dice (REST API)
    skiddle.py      - Skiddle (REST API)
    eventbrite.py   - Eventbrite (REST API + HTML scraping for venue discovery)
    ticketmaster.py - Ticketmaster Discovery API

  templates/        - Jinja2 HTML templates (base.html + page templates)

data/               - SQLite DB, scraper caches (gitignored)
docs/               - Plans, specs, decisions, project structure
```
