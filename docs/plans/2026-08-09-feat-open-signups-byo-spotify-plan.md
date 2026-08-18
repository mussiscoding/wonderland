---
title: Open signups via email + BYO Spotify Client ID
type: feat
status: active
date: 2026-08-09
---

# Open signups via email + BYO Spotify Client ID

## Enhancement summary

**Deepened on 2026-08-17** via 8 parallel expert reviews (security-sentinel, data-integrity-guardian, data-migration-expert, code-simplicity-reviewer, julik-frontend-races-reviewer, deployment-verification-agent, kieran-python-reviewer, architecture-strategist).

Key changes from the base plan:

### New critical gaps found
1. **SQLite FK enforcement is OFF** by default in `app/database.py`. Must enable via `PRAGMA foreign_keys=ON` connect-event before the destructive migration is safe.
2. **`deploy/deploy.sh` does NOT snapshot the DB.** Adding automated pre-restart backup is mandatory before shipping — migration is unrecoverable otherwise.
3. **Post-wipe users skip `/choose-profile`**, leaving `UserGenreClassification` empty → matching runs against unclassified genres → scores silently degraded. Auto-seed default `"dance"` profile on user creation.
4. **`app/routes/genres.py:27-33` duplicates the admin check** — Phase 7 must catch this call site or admin identity migration is incomplete.
5. **OAuth `state` must bind to `session["user_id"]`**, not just live in `_pending_oauth` — otherwise session-fixation-style attach attacks are viable.
6. **Raw magic-link token in URL is captured by uvicorn access logs**. Must strip the query param from access-log format.
7. **Session cookie collisions post-wipe** — old cookies carrying `user_id=1` will hit newly-created user rows. Deploy must rotate `SESSION_SECRET`.
8. **Genre-profile seeding + fetch CLI's engine bootstrap + `_build_oauth` split** — three architectural cleanups the base plan missed.

### Simplifications adopted (from simplicity reviewer)
- Drop enumeration timing defense (identical response + random sleep). Friends-only tool; overkill.
- Drop invalidate-on-new-link ceremony. Expiry + atomic single-use is enough.
- Collapse 4 Spotify error branches into one generic "Spotify said: {error}. Try again."
- Drop pre-check for `spotify_id` collision; catch `IntegrityError` and surface.
- Inline the "Settings" surface into `/setup/spotify` — one form, always accessible when logged in. Phase 6 deleted.

### Simplifications rejected (with reasoning)
- **Keep** `Referrer-Policy: no-referrer` on `/login/confirm` — one header, trivial cost.
- **Keep** idempotence check on migration — one-shot in intent, but detect-and-fix pattern matches CLAUDE.md and costs nothing.
- **Keep** login-while-signed-in acceptance criterion — this genuinely happens if you click a magic link in the same browser where another session is live.
- **Keep** cron overlap guard (`flock`) — SQLite serializes writes but two full scrape passes still burn API quota unnecessarily.

### Python quality upgrades adopted (from kieran-python-reviewer)
- `POST /login` handler becomes `async def` with `asyncio.sleep` (no blocking sleep — the enumeration sleep is dropped anyway, but any I/O sleep should be async).
- `generate_magic_link_token()` returns a `NamedTuple`.
- `app/fetch_cli.py` uses `def main() -> int: ... sys.exit(main())` shape + `logging`, not `print`.
- Structured logging helper `_log_auth_event(event, **fields)`; hash email (first 8 hex of SHA-256) for correlation without leaking PII; never log raw tokens.
- Let `smtplib.SMTPException` propagate; add `Message-ID` header for deliverability.

## Overview

Replace Wonderland's current Spotify-OAuth-only signin with **magic-link email auth**, and require each user to **bring their own Spotify Client ID** so we're no longer bottlenecked by the 5-user Dev Mode cap. Wipes the existing 2 user accounts, drops the `AccessRequest` gate, and switches admin identity from Spotify ID to email. Also wires up the already-scaffolded systemd fetch timer that's currently pointing at a nonexistent module.

Design decisions locked in during brainstorming — see `docs/brainstorms/2026-08-09-byo-spotify-client-id-brainstorm.md`.

## Problem statement

Spotify closed Extended Quota to individuals in April 2025 (requires org + 250k MAU + registered business). Feb 2026 dropped Dev Mode from 25 to 5 authorized users. Wonderland has 2 slots filled and can't onboard friends past 3 more without booting people. There's no "just apply for more" path anymore.

Two viable moves came out of the [[open-access-for-friends]] jot. This plan is Option A: keep Spotify in the critical path but shift the credentials to each user. Option B (drop Spotify entirely) is tracked as [[public-playlist-artist-import]] / [[manual-artist-entry]] and not addressed here.

## Proposed solution

Two new primitives, three cleanups.

**New:**
- **Magic-link email auth.** Email + one-click link, single-use, 15-min expiry. Session cookie 30 days rolling. Gmail SMTP via `smtplib` (config fields exist, no send code exists yet — net-new module).
- **Per-user Spotify credentials.** Users paste Client ID + Secret into `/setup/spotify` after email signup. Encrypted at rest with existing Fernet key. `_build_user_oauth(user)` reads from user, no fallback. Shared `settings.spotify_client_id/_secret` stays only for `_build_app_oauth()` at `app/spotify.py:656` (server-side lineup resolution, not subject to Dev Mode cap).

**Cleanups:**
- **Wipe user-scoped data** (`User`, `UserArtist`, `UserGenreClassification`, `UserEvent`). Preserve scraped `Artist`, `Event`, `Match`, `EventSource`, `GenreClassification`, `ArtistGenre` tables.
- **Admin identity: `admin_spotify_ids` → `admin_emails`.**
- **Delete `AccessRequest` model + `/request-access` route + template.**

**Adjacent fix (surfaced during research):**
- **Daily event fetch cron.** `deploy/wonderland-fetch.{service,timer}` already exist but target `app.fetch_cli` which doesn't exist, and `OnCalendar=weekly`. Create the CLI entry point, flip the interval.

## Data model changes

```mermaid
erDiagram
    User {
        int id PK
        string email UK "NEW - unique, not-null, COLLATE NOCASE"
        string spotify_id UK "was NOT NULL, now nullable"
        string display_name
        string encrypted_token_info "kept"
        string spotify_client_id "NEW - nullable, plaintext (public ID)"
        string encrypted_spotify_client_secret "NEW - nullable, Fernet"
        datetime created_at
        datetime updated_at
    }
    MagicLink {
        int id PK
        string email
        string token_hash UK "NEW - sha256 hex, UNIQUE index"
        datetime expires_at
        datetime consumed_at "nullable"
        datetime created_at
    }
    AccessRequest {
        int deleted "DROP TABLE"
    }
    User ||--o{ UserArtist : "wiped, regenerates"
    User ||--o{ UserGenreClassification : "wiped, seeded with dance profile"
    User ||--o{ UserEvent : "wiped, permanent loss"
```

### Exact User table DDL (post-review)

Since Phase 1 truncates all user data, **skip the CREATE-new/INSERT-SELECT/RENAME dance** entirely. That pattern preserves rows; we have none to preserve. Cleaner:

```sql
DELETE FROM userevent;
DELETE FROM usergenreclassification;
DELETE FROM userartist;
DROP TABLE IF EXISTS user;
DROP TABLE IF EXISTS accessrequest;
CREATE TABLE user (
    id INTEGER PRIMARY KEY,
    spotify_id VARCHAR,
    email VARCHAR NOT NULL COLLATE NOCASE,
    spotify_client_id VARCHAR,
    encrypted_spotify_client_secret VARCHAR,
    display_name VARCHAR NOT NULL DEFAULT '',
    encrypted_token_info VARCHAR,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL
);
CREATE UNIQUE INDEX ix_user_email ON user (email);
CREATE UNIQUE INDEX ix_user_spotify_id ON user (spotify_id);
CREATE TABLE magiclink (
    id INTEGER PRIMARY KEY,
    email VARCHAR NOT NULL COLLATE NOCASE,
    token_hash VARCHAR NOT NULL,
    expires_at DATETIME NOT NULL,
    consumed_at DATETIME,
    created_at DATETIME NOT NULL
);
CREATE UNIQUE INDEX ix_magiclink_token_hash ON magiclink (token_hash);
CREATE INDEX ix_magiclink_email ON magiclink (email);
```

**Wrap the entire sequence in `BEGIN IMMEDIATE ... COMMIT`.** SQLite supports transactional DDL; without an explicit outer transaction a crash between DROP and CREATE leaves the app unable to start.

**`COLLATE NOCASE`** on `email` makes uniqueness case-insensitive at the DB level — `Admin@Example.Com` and `admin@example.com` collide as intended, and the `admin_emails` check works with any case.

**`spotify_id` UNIQUE with nullable**: SQLite permits multiple NULLs in a UNIQUE index, which is exactly what BYO-Spotify needs (users can exist pre-Spotify-link).

## Technical approach

### Contradictions with the brainstorm

Research surfaced five items where the brainstorm was optimistic:

1. **Gmail SMTP is not wired up.** `settings.gmail_address` / `_password` are declared at `app/config.py:23-24` but never used. `AccessRequest` has no writer route. Building email is net-new.
2. **Systemd fetch timer targets a nonexistent module.** `deploy/wonderland-fetch.service` runs `python -m app.fetch_cli`; `app/fetch_cli.py` doesn't exist. `OnCalendar=weekly` currently.
3. **Session config is 14 days.** `app/main.py:27-31`. Bump to 30. Also `https_only=False` currently — set env-conditional.
4. **Admin identity references spread wider than expected.** `app/templating.py:10-21` for the helper, plus a duplicated inline check at `app/routes/genres.py:27-33`, plus `base.html:325,347`.
5. **`_pending_oauth` is module-level in-memory.** Single-process only. Fine today. Deferred.

### Auth security decisions

Adopting OWASP-aligned but proportional-to-friends-tool defaults:

- **Token**: `secrets.token_urlsafe(32)` (~43 chars, 256-bit entropy).
- **Storage**: `sha256(token)` hex, UNIQUE indexed. DB `WHERE token_hash=?` on an indexed column is the compare; no `hmac.compare_digest` overhead needed (the compare happens at DB layer).
- **Single-use**: atomic `UPDATE MagicLink SET consumed_at=? WHERE token_hash=? AND consumed_at IS NULL AND expires_at > ?`, check rowcount, get email via subquery or follow-up SELECT in same transaction. Defeats double-click races.
- **Expiry**: 15 minutes.
- **Invalidation of prior links**: **skip.** Expiry + single-use is enough; two valid links briefly is fine among friends.
- **Email enumeration defense**: **skipped.** Friends-only tool; the defense is theatre against a threat that doesn't apply.
- **Rate limiting**: light in-memory throttle on `POST /login` (per-IP + per-email, 5 requests / hour). Purely to protect the free Gmail 500/day cap from a scanner burst, not for auth security. slowapi deferred as follow-up.
- **Session cookie**: `HttpOnly` (Starlette default), `SameSite=Lax`, `Secure=True` when `settings.spotify_redirect_uri.startswith("https://")`, `max_age=30 days`.
- **`Referrer-Policy: no-referrer`** on `/login/confirm` response (single header, trivial).
- **Never log raw token**: `POST /login/confirm` handler must ensure the token is not written to uvicorn access log. Either (a) accept via POST with token in body (form-submit intermediate landing page), or (b) configure uvicorn access log format to strip the `token` query param. **Choice**: option (b), single-line config change; document the intermediate-landing-page alternative as fallback if the log config proves brittle.
- **OAuth `state` bound to session**: on `/setup/spotify` POST, store `state` value in `request.session["oauth_state"]`. On `/callback`, verify `request.args["state"] == request.session.get("oauth_state")`. Reject mismatch. Prevents attach-attacks via observed/guessed state values.
- **CSRF on Spotify cred POSTs**: `SameSite=Lax` blocks the cross-site attack in modern browsers. Document as accepted; add explicit CSRF tokens only if evidence emerges of a bypass. Same treatment for other state-changing POSTs (unchanged from base plan).
- **`_pending_oauth` size cap**: cap at 1000 entries, drop oldest on overflow (existing TTL sweep also runs, but need a bound in case sweep is starved).
- **Skip**: JWT, two-step click (email scanner defense — friends aren't on corporate email), CAPTCHA, `next=` redirect param (deterministic destinations).

### Reuse of existing patterns

- **SQLModel `create_all(engine)`** called after the raw-SQL rebuild to backfill any indexes the ORM expects; verify with `PRAGMA index_list('user')`.
- **`DatabaseCacheHandler`** at `app/auth.py:25-48` already handles per-user token cache correctly. `_build_user_oauth` is where the client_id/secret injection changes.
- **Session middleware** already installed at `app/main.py:27-31`. Just change constants.
- **HTMX progress-polling pattern** exists in fetch/import flows. Skip a custom OAuth spinner for MVP.
- **Existing admin-check helper structure** at `app/templating.py:10-21` reused verbatim, switched to email.

### `_build_oauth` split (architecture-strategist finding)

Base plan proposed one function with an optional `user` param — that's the shape that invites contamination bugs. Split into two, no fallback:

```python
def _build_user_oauth(user: User, show_dialog: bool = False) -> SpotifyOAuth:
    """OAuth for a specific user's own Spotify Dev app. Requires user creds set."""
    if not user.spotify_client_id or not user.encrypted_spotify_client_secret:
        raise ValueError("User has no Spotify credentials configured")
    secret = _fernet.decrypt(user.encrypted_spotify_client_secret.encode()).decode()
    cache = DatabaseCacheHandler(db_session, user.id)
    return SpotifyOAuth(
        client_id=user.spotify_client_id,
        client_secret=secret,
        redirect_uri=settings.spotify_redirect_uri,
        scope=" ".join(SCOPES),
        cache_handler=cache,
        open_browser=False,
        show_dialog=show_dialog,
    )

def _build_app_client_credentials() -> spotipy.Spotify:
    """App-level Client Credentials for server-side lineup resolution.
    Uses shared settings.spotify_client_id/_secret. Never accepts a user."""
    return spotipy.Spotify(
        auth_manager=SpotifyClientCredentials(
            client_id=settings.spotify_client_id,
            client_secret=settings.spotify_client_secret,
        ),
        retries=0,
    )
```

Callers of the old `_build_oauth` audited and switched to whichever fits.

### System-wide impact

- **Interaction graph**: `POST /login` → `MagicLink` insert + SMTP send. `GET /login/confirm?token=…` → atomic consume → `User` upsert-by-email (auto-seed `UserGenreClassification` with `"dance"` profile) → session cookie set → 302 to `/setup/spotify` or `/artists` based on `spotify_id`. `POST /setup/spotify` → validate creds via Client Credentials call → encrypt + store → store `state` in session → 302 to Spotify authorize URL built with user creds → `/callback` (verify `state` matches session) → attach `spotify_id` atomically (single transaction with `encrypted_token_info`) → 302 to `/artists`.
- **Error propagation**: Spotify errors on callback redirect to `/setup/spotify?error=…` with the raw Spotify error surfaced verbatim ("Spotify said: {error}"). Bad Fernet decrypt on stored secret → force re-entry via `/setup/spotify`. SMTP failure on magic-link send → show "email send failed, try again" (infra failure, override generic response).
- **State lifecycle**: user starts `/setup/spotify`, closes browser, comes back days later — `_pending_oauth` state expired. `/setup/spotify` renders again with prior `spotify_client_id` prefilled; user resubmits, fresh `state` issued.
- **API surface parity**: HTMX progress-polling endpoints (`/admin/fetch/progress-bar`, `/artists/import/progress-bar`) need the guard rail to return `HX-Redirect` header + empty 204 body, not a 302 with HTML redirect body that HTMX would swap.
- **Integration test scenarios** (manual, since no test infra): (a) fresh install → wipe → new email signup → paste bad creds → paste good creds → OAuth → import → see events; (b) magic link click after 20 min → shows expired; (c) magic link click twice quickly → second click shows already-used; (d) two accounts try to link the same Spotify → second one shows conflict; (e) admin runs `/admin/fetch` while cron fires → SQLite lock serializes, no corruption; (f) session cookie from pre-wipe deploy carrying `user_id=1` — post-`SESSION_SECRET`-rotate, cookie signature invalid, treated as logged out.

## Implementation phases

**Ordering constraint**: Phases 1 + 2 + 3 + 5 + 7 must ship as a single deploy unit. Phase 1 alone locks everyone out; Phase 5 guard depends on Phase 7's admin rename. Phases 4, 6, 8, 9 can be sequenced after or in the same PR at your discretion.

### Phase 1 — Config, schema, migration foundation

Files:
- `app/database.py` — add SQLAlchemy `connect` event listener that runs `PRAGMA foreign_keys=ON` on every new SQLite connection. Currently FKs are OFF by default; migration correctness requires them ON.
- `app/config.py` — add `admin_emails: str = ""`. Delete `admin_spotify_ids`.
- `app/models.py` — add `email: str = Field(unique=True, index=True)` to `User`; change `spotify_id` to `Optional[str] = Field(default=None, unique=True, index=True)`; add `spotify_client_id: Optional[str]` and `encrypted_spotify_client_secret: Optional[str]`. Add `MagicLink` model with `email`, `token_hash` (unique), `expires_at`, `consumed_at` (optional), `created_at`. Delete `AccessRequest` model.
- `app/migration.py` — add `_migrate_to_email_auth(session)` following the detect-and-fix pattern:
  1. Detect: `try: session.exec(text("SELECT email FROM user LIMIT 1")).all(); return` on success (idempotent).
  2. Open transaction: `session.exec(text("BEGIN IMMEDIATE"))`.
  3. `DELETE FROM userevent; DELETE FROM usergenreclassification; DELETE FROM userartist;` (children before parent).
  4. `DROP TABLE IF EXISTS accessrequest; DROP TABLE IF EXISTS user;`
  5. `CREATE TABLE user (…)` per DDL above; unique indexes on email and spotify_id.
  6. `CREATE TABLE magiclink (…)`; unique index on token_hash, index on email.
  7. `COMMIT`.
  8. Call `SQLModel.metadata.create_all(engine)` to reconcile any indexes SQLModel expects.
- **`.env` documentation** in `docs/setup.md`: new required vars `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD`, `ADMIN_EMAILS`. Also note: `SESSION_SECRET` must be rotated on this deploy (invalidates pre-wipe cookies).

Verify: copy prod DB locally, run migration twice; second run is a no-op. `PRAGMA index_list('user')`, `PRAGMA index_list('magiclink')`, `PRAGMA foreign_key_list('userartist')` all show expected shape.

### Phase 2 — Email sending primitive

New file `app/email.py`:
```python
import logging
import smtplib
from email.message import EmailMessage
from email.utils import make_msgid
from app.config import settings

logger = logging.getLogger(__name__)

def send_magic_link(to_email: str, link_url: str) -> None:
    """Send a magic-link email. Raises smtplib.SMTPException on failure."""
    msg = EmailMessage()
    msg["Subject"] = "Sign in to Wonderland"
    msg["From"] = f"Wonderland <{settings.gmail_address}>"
    msg["To"] = to_email
    msg["Message-ID"] = make_msgid(domain=settings.gmail_address.split("@")[-1])
    msg.set_content(
        f"Click to sign in (valid 15 minutes):\n\n{link_url}\n\n"
        "Didn't request this? Ignore this email."
    )
    with smtplib.SMTP("smtp.gmail.com", 587) as s:
        s.starttls()
        s.login(settings.gmail_address, settings.gmail_app_password)
        s.send_message(msg)
    logger.info("magic_link_sent", extra={"event": "magic_link_sent"})
```

`SMTPException` propagates — the caller decides UX. Not swallowed.

### Phase 3 — Magic-link auth

Files:
- `app/auth.py`:
  ```python
  class MagicLinkToken(NamedTuple):
      raw: str
      hash: str

  def generate_magic_link_token() -> MagicLinkToken:
      raw = secrets.token_urlsafe(32)
      return MagicLinkToken(raw=raw, hash=hashlib.sha256(raw.encode()).hexdigest())

  def consume_magic_link(session: Session, raw_token: str) -> str | None:
      """Atomically consume a valid unused magic link. Returns email or None."""
      token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
      now = _utcnow()
      result = session.exec(
          text("UPDATE magiclink SET consumed_at = :now "
               "WHERE token_hash = :h AND consumed_at IS NULL AND expires_at > :now "
               "RETURNING email").bindparams(now=now, h=token_hash)
      ).first()
      session.commit()
      if result:
          _log_auth_event("magic_link_consumed", email_hash=_hash_email(result))
          return result
      _log_auth_event("magic_link_rejected", token_hash_prefix=token_hash[:8])
      return None

  def _log_auth_event(event: str, **fields: object) -> None:
      logger.info("auth_event", extra={"event": event, **fields})

  def _hash_email(email: str) -> str:
      return hashlib.sha256(email.lower().encode()).hexdigest()[:8]
  ```
- `app/routes/auth.py`:
  - `GET /login` renders `login.html` (email input form).
  - **`async def POST /login`** — normalize email (`email.strip().lower()`), light in-memory rate check (per-IP + per-email), create `MagicLink`, send email. On unknown-email: log event, still render success page (identical response acceptable without the sleep). On SMTP failure: render "couldn't send email, try again in a minute".
  - `GET /login/confirm?token=…` — call `consume_magic_link`, on success upsert `User` by email:
    ```python
    user = session.exec(select(User).where(User.email == email)).first()
    if not user:
        user = User(email=email)
        session.add(user); session.commit(); session.refresh(user)
        seed_user_genres(session, user.id, profile_name="dance")   # NEW - critical!
    request.session["user_id"] = user.id
    response = RedirectResponse("/setup/spotify" if not user.spotify_id else "/artists")
    response.headers["Referrer-Policy"] = "no-referrer"
    return response
    ```
  - Delete `GET /request-access`.
- `app/main.py:30` — `max_age = 30 * 24 * 60 * 60`; `https_only = settings.spotify_redirect_uri.startswith("https://")`.
- **Uvicorn access log config** — strip `token` query param. Either configure via `--log-config` YAML in `deploy/wonderland.service` or use a small `LogFilter` in `app/main.py` that redacts.
- New templates:
  - `login.html` — email form; `<button type="submit" onclick="this.disabled=true; this.form.submit()">Send link</button>` to defeat double-click.
  - `check_email.html` — "we sent a link to X, click within 15 minutes".
  - `login_expired.html` — "link expired or already used, request a new one".
- Delete `request_access.html`.

**Critical: auto-seed `UserGenreClassification`** on user creation. Without this, `run_matching` scores against empty/unclassified genres for every new user. Reuse existing `seed_user_genres(session, user_id, profile_name="dance")` from `app/scoring.py:141`.

Verify: send self a link, click it. Fresh user has `UserGenreClassification` rows populated. Click same link again → expired. Click a link 20 minutes old → expired.

### Phase 4 — BYO Spotify OAuth wiring

Files:
- `app/auth.py`:
  - Split `_build_oauth` into `_build_user_oauth(user, show_dialog)` (required user; raises if no creds) and `_build_app_client_credentials()` (no user; uses `settings`).
  - Audit all callers: user OAuth path → `_build_user_oauth`; `resolve_lineup_artists` in `app/spotify.py:670-780` → `_build_app_client_credentials`.
- `app/routes/auth.py`:
  - **`async def POST /setup/spotify`** — accepts `client_id`, `client_secret`. Validates by attempting a Client Credentials token exchange with the pasted creds (async HTTP call; wrap in `asyncio.to_thread` if using sync spotipy). On failure: re-render walkthrough with `Spotify said: {raw_error}`. On success: encrypt secret, store on `User`, generate OAuth object, store `state` in `request.session["oauth_state"]`, redirect to Spotify authorize URL. Disable submit button on client side to prevent double-fire.
  - `GET /callback`:
    ```python
    if request.args.get("state") != request.session.get("oauth_state"):
        return RedirectResponse("/setup/spotify?error=state-mismatch")
    request.session.pop("oauth_state", None)
    # ... exchange code for token via user's oauth ...
    profile = sp.current_user()
    with session.begin_nested():
        user.spotify_id = profile["id"]
        user.display_name = profile.get("display_name") or profile["id"]
        user.encrypted_token_info = encrypt_token_info(token_info)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            return RedirectResponse("/setup/spotify?error=spotify-already-linked")
    return RedirectResponse("/artists")
    ```
  - Failure paths: single generic renderer for `?error=…` values. No branching by Spotify error taxonomy.

Verify: paste bad creds → inline error, no DB write. Paste good creds but wrong redirect URI in dev app → Spotify's own error page; return via "Try again" restarts OAuth cleanly.

### Phase 5 — Setup walkthrough + guard rail

Files:
- New template `setup_spotify.html` — text-only for MVP. Numbered steps: (1) developer.spotify.com/dashboard, (2) create app, (3) copy Client ID + Secret, (4) add exact redirect URI `{{ settings.spotify_redirect_uri }}`, no trailing slash, (5) paste + submit. Error banner from `?error=…` query. Prefill `client_id` from DB. **Includes the "Change credentials" affordance inline** — no separate `/settings` page.
- `app/routes/auth.py` — `GET /setup/spotify` renders template; also acts as the settings surface when the user already has creds (shows "connected as X, change if needed").
- **Guard rail** — new dependency `require_spotify_linked(user)` used on gated routes:
  ```python
  def require_spotify_linked(request: Request, user: User = Depends(get_current_user)):
      if not user:
          return _gated_redirect(request, "/login")
      if not user.spotify_id:
          return _gated_redirect(request, "/setup/spotify")
      return user

  def _gated_redirect(request: Request, target: str):
      # Scoped: only progress-polling endpoints need HX-Redirect semantics
      if request.headers.get("HX-Request") == "true":
          resp = Response(status_code=204)
          resp.headers["HX-Redirect"] = target
          return resp
      return RedirectResponse(target, status_code=302)
  ```
  Applied to `/artists`, `/artist/{id}`, `/events`, `/event/{id}`, `/genres`, `/genre/{name}`, `/import`, `/admin*`, all HTMX progress endpoints.

Verify: brand-new account gets stuck on `/setup/spotify` until Spotify is linked. Log out mid-import → progress bar cleanly redirects.

### Phase 6 — REMOVED

Rolled into Phase 5. The Settings surface is `/setup/spotify` itself, always reachable when logged in. Saves a route, a template, and a nav item.

### Phase 7 — Admin identity migration

Files:
- `app/templating.py:10-21` — rename `_get_admin_ids()` → `_get_admin_emails()` (parse via `.split(",")`, strip, lowercase), switch `is_admin_user(user)` to check `user.email.lower() in _get_admin_emails()`.
- `app/routes/genres.py:27-33` — **duplicated admin check inline**. Replace with import + call to `is_admin_user`.
- `app/routes/admin.py:14,50,76` — already imports `is_admin_user`; verify behaviour unchanged.
- `app/config.py` — `admin_emails: str = ""`; delete `admin_spotify_ids`.
- `base.html:325,347` — unchanged (uses `is_admin_user` via globals).

Verify: grep the codebase for `admin_spotify_ids` and `spotify_id` — no user-identity uses remain (only `Artist.spotify_id` legitimately survives).

### Phase 8 — Systemd cron fix

Files:
- New `app/fetch_cli.py` — `if __name__ == "__main__":` entrypoint calling `init_db()` + `run_migration()`, then `fetch_all_events`, `run_matching`, and the moved genre backfills (see next bullet). `def main() -> int` shape, `sys.exit(main())`, `logging.basicConfig` at INFO.
- **Move genre backfill from `import_all_artists` into the daily cron.** Real UX issue confirmed during local testing: 186 unknown artists × ~2s per MusicBrainz call = ~6 min wait on the import progress page. Split out:
  - `_backfill_genres` (`app/spotify.py:260`) — currently invoked inline from `import_all_artists:137`. Move the call out; leave the function in place. Cron calls a new `backfill_all_missing_genres(session)` that sweeps `Artist LEFT JOIN ArtistGenre WHERE ArtistGenre.id IS NULL`, iterates, and MusicBrainz-fetches.
  - `_backfill_genres_lastfm` (`app/spotify.py:440`) — same treatment. Currently triggered from `POST /backfill-lastfm`. Move into the same cron sweep, drop the manual admin route (or keep it as an admin-only re-trigger).
  - Trade-off: first-time import shows unclassified genres for artists Spotify didn't return genres for (usually the long tail — maybe 20% of a typical user's library). Scores update at the next cron run. Rescore step in `import_all_artists` still runs synchronously with whatever genres Spotify returned. Acceptable — the alternative is the 6-minute wait.
  - After cron backfill completes, run `rescore_all_users(session)` so scoring reflects new genres without waiting for individual users to next-visit.
- `app/events.py:57` — `fetch_all_events(session, user_id, cities)` currently uses `_get_event_progress(user_id)` — accept `user_id=None` and skip progress reporting in that branch.
- `deploy/wonderland-fetch.timer` — change `OnCalendar=weekly` → `OnCalendar=*-*-* 06:00:00 Europe/London`. Keep `Persistent=true`.
- `deploy/wonderland-fetch.service` — verify `ExecStart` uses venv Python. Wrap in `flock -n /var/lock/wonderland-fetch.lock` to prevent overlap with manual `/admin/fetch`.
- `deploy/deploy.sh` — add `systemctl daemon-reload && systemctl restart wonderland-fetch.timer` if timer file changed.

Verify: `python -m app.fetch_cli` runs cleanly on empty DB and populated DB. `systemctl list-timers | grep wonderland` shows daily schedule. Do a fresh user import — confirm it completes in <30s without the MB backfill blocking.

### Phase 9 — Cleanup + docs

- Delete: `app/templates/request_access.html`. `AccessRequest` model already dropped in Phase 1.
- Update `docs/front-end-spec.md` — new routes (`POST /login`, `GET /login/confirm`, `GET /setup/spotify`, `POST /setup/spotify`), removed routes (`/request-access`, `/settings`), guard-rail behaviour.
- Update `docs/project-structure.md` — new files (`app/email.py`, `app/fetch_cli.py`, new templates).
- Update `docs/setup.md` — new required env vars (list above), note SESSION_SECRET rotation required on this deploy, note Spotify dev app instructions link.
- Add `docs/decisions.md` entry (propose entry and **wait for user confirmation** per CLAUDE.md) for switch to email-first identity + BYO Spotify + `_build_oauth` split rationale + `spotify_client_id` stored plaintext (public identifier).
- Move `docs/jots/2026-07-31-open-access-for-friends.md` → `docs/jots/done/`.

## Deployment runbook

Full deployment steps produced by deployment-verification-agent, adapted for this repo. **Follow this exactly** — plan is high-blast-radius.

### Pre-deploy

**1. Stage env vars on VPS**:
```bash
ssh root@46.225.17.228
# In /etc/wonderland.env add:
#   GMAIL_ADDRESS=...
#   GMAIL_APP_PASSWORD=...
#   ADMIN_EMAILS=john.musson@nous.co,...
# Also ROTATE:
#   SESSION_SECRET=<new value>   # invalidates all pre-wipe session cookies
```

**2. DB snapshot (mandatory)**:
```bash
ssh root@46.225.17.228 "sudo -u deploy bash -c '
  cd /srv/wonderland/data &&
  sqlite3 wonderland.db \".backup wonderland.db.pre-magiclink-$(date +%Y%m%d-%H%M%S).bak\" &&
  ls -lh wonderland.db*
'"
```

**3. Baseline counts (save output)**:
```bash
ssh root@46.225.17.228 "sudo -u deploy sqlite3 /srv/wonderland/data/wonderland.db '
  SELECT \"users\", COUNT(*) FROM user;
  SELECT \"artists\", COUNT(*) FROM artist;
  SELECT \"events\", COUNT(*) FROM event;
  SELECT \"matches\", COUNT(*) FROM match;
'"
```

**4. Dry-run migration on the snapshot locally**:
```bash
scp root@46.225.17.228:/srv/wonderland/data/wonderland.db.pre-magiclink-*.bak /tmp/
cp /tmp/wonderland.db.pre-magiclink-*.bak /tmp/dryrun.db
DATABASE_URL="sqlite:////tmp/dryrun.db" .venv/bin/python -c \
  "from app.database import engine, init_db; from app.migration import run_migration; \
   from sqlmodel import Session; init_db(); \
   with Session(engine) as s: run_migration(s)"
sqlite3 /tmp/dryrun.db "SELECT sql FROM sqlite_master WHERE name='user';"
sqlite3 /tmp/dryrun.db "SELECT sql FROM sqlite_master WHERE name='magiclink';"
```

**5. Add automated snapshot to `deploy/deploy.sh`** (before `systemctl restart`):
```bash
ssh root@46.225.17.228 "sudo -u deploy sqlite3 /srv/wonderland/data/wonderland.db \
  '.backup /srv/wonderland/data/wonderland.db.pre-deploy-$(date +%Y%m%d-%H%M%S).bak'"
```
(Retain last 10; add a `ls -t | tail -n +11 | xargs rm -f` for the backup files.)

### Deploy

1. `bash deploy/deploy.sh` — pushes, git resets, pip installs, takes DB snapshot, restarts `wonderland` (lifespan runs migration).
2. Reload timer (config file changed):
```bash
ssh root@46.225.17.228 "systemctl daemon-reload && systemctl restart wonderland-fetch.timer"
```
3. Smoke-run the fetch CLI once manually before waiting for cron:
```bash
ssh root@46.225.17.228 "sudo -u deploy systemctl start wonderland-fetch.service && \
  journalctl -u wonderland-fetch -n 100 --no-pager"
```

### Post-deploy verification

```bash
ssh root@46.225.17.228 "sudo -u deploy sqlite3 /srv/wonderland/data/wonderland.db '
  SELECT COUNT(*) FROM user;                                     -- expect 0
  SELECT sql FROM sqlite_master WHERE name=\"user\";             -- email UNIQUE NOT NULL, spotify_id nullable, COLLATE NOCASE on email
  SELECT sql FROM sqlite_master WHERE name=\"magiclink\";        -- exists, token_hash UNIQUE
  SELECT name FROM sqlite_master WHERE name=\"accessrequest\";   -- empty result
  SELECT COUNT(*) FROM artist;                                    -- matches baseline
  SELECT COUNT(*) FROM event;                                     -- matches baseline
'"
ssh root@46.225.17.228 "systemctl list-timers wonderland-fetch.timer --no-pager"
```

**First-login smoke test** (from your laptop):
1. Visit `https://<wonderland-domain>/login` → submit your admin email.
2. Confirm email arrives within 30s. Click link.
3. Land on `/setup/spotify`. Paste creds. Complete OAuth. Land on `/artists`.
4. `SELECT email, spotify_id FROM user;` — one row, both populated.
5. `SELECT COUNT(*) FROM usergenreclassification WHERE user_id = 1;` — non-zero (auto-seed worked).

### Rollback (migration crash → uvicorn won't come up)

```bash
ssh root@46.225.17.228 "
  systemctl stop wonderland &&
  sudo -u deploy bash -c '
    cd /srv/wonderland/data &&
    mv wonderland.db wonderland.db.failed &&
    cp wonderland.db.pre-magiclink-*.bak wonderland.db &&
    cd /srv/wonderland &&
    git reset --hard <PREVIOUS_SHA> &&
    .venv/bin/pip install --quiet -r requirements.txt
  ' &&
  systemctl start wonderland
"
```
Then locally: `git revert <deploy_sha> && git push`.

### Monitoring (first 24h)

```bash
# App: watch lifespan/migration errors, session decode failures, SMTP errors
journalctl -u wonderland -f -n 200
# Red flags: "run_migration", "OperationalError", "Fernet", "smtplib", "sqlite3.IntegrityError"

# Cron: verify daily run at 06:00 tomorrow
journalctl -u wonderland-fetch --since '24 hours ago' --no-pager
# Red flags: non-zero exit, "ModuleNotFoundError: app.fetch_cli", SQLite lock timeout
```

## Acceptance criteria

### Auth flow
- [x] `POST /login` normalizes email (lowercase + strip) and returns "check your email" on any submission.
- [x] `POST /login` handler is `async def`.
- [x] Magic-link token is 32-byte URL-safe random; stored as SHA-256 hex.
- [x] `MagicLink.token_hash` has a UNIQUE index.
- [x] Atomic `UPDATE ... WHERE consumed_at IS NULL AND expires_at > ?` single-use enforcement; concurrent double-click only logs in once.
- [x] Clicking a valid unused link within 15 min logs in the corresponding user; a new one is created (with dance profile seeded) if the email is unknown.
- [x] Clicking an expired or already-consumed link renders "expired or already used".
- [ ] SMTP send failure returns "couldn't send email, try again".
- [x] Session cookie: `HttpOnly`, `SameSite=Lax`, `Secure=True` in prod, `max_age=30 days`.
- [x] `/login/confirm` response includes `Referrer-Policy: no-referrer`.
- [x] Uvicorn access log strips or redacts the `token` query parameter.
- [x] Login while already signed in as a different account: link wins, previous session replaced.
- [x] `POST /login` throttled per-IP + per-email (5/hour) via in-memory counter.
- [x] `_pending_oauth` size capped at 1000 entries; oldest evicted on overflow.
- [x] Structured log line emitted for every auth event; raw tokens and raw emails never logged; email hashed to first 8 hex of SHA-256.
- [x] New user creation invokes `seed_user_genres(session, user.id, profile_name="dance")`.

### BYO Spotify
- [x] `/setup/spotify` renders text walkthrough with the actual redirect URI to paste.
- [x] `POST /setup/spotify` validates pasted creds via Client Credentials exchange before storing.
- [x] Valid creds are stored: `spotify_client_id` plaintext, `spotify_client_secret` Fernet-encrypted.
- [x] Spotify OAuth uses `_build_user_oauth(user)`, never falls back to `settings`.
- [x] `_build_app_client_credentials()` exists as a separate function that uses only `settings`; no shared code path with user OAuth.
- [x] OAuth `state` stored in `request.session["oauth_state"]` on `/setup/spotify` POST; verified on `/callback`; mismatch redirects with error.
- [x] `/callback` attaches `spotify_id` to the logged-in user's row atomically with `encrypted_token_info` in a single transaction.
- [x] `IntegrityError` on `spotify_id` uniqueness surfaces "already linked" without partial write.
- [x] Spotify errors on callback surface as `Spotify said: {raw_error}` in `/setup/spotify?error=…`.
- [ ] Fernet decrypt failure on stored secret → force re-entry, log ERROR.
- [x] `/setup/spotify` re-entry when a user already has creds invalidates stored `encrypted_token_info` and re-runs OAuth with `show_dialog=True`.
- [x] Submit button on `/setup/spotify` disables on click to prevent double-fire.

### Guard rails
- [x] Public routes: `/`, `/login`, `/login/confirm`, `/logout`, `/setup/spotify`, `/callback`.
- [x] Gated routes: `/artists`, `/artist/{id}`, `/events`, `/event/{id}`, `/genres`, `/genre/{name}`, `/import`, `/admin*`, all HTMX progress endpoints.
- [x] Not-logged-in on gated route → 302 `/login` (or `HX-Redirect` header + 204 for HTMX requests).
- [x] Logged-in but no `spotify_id` on gated route → 302 `/setup/spotify` (or `HX-Redirect`).
- [x] Log-out mid-import: progress bar cleanly navigates away, no session-page fragment swapped into progress target.

### Data & migration
- [x] `PRAGMA foreign_keys=ON` set on every SQLite connection via SQLAlchemy connect-event listener.
- [ ] Migration wrapped in `BEGIN IMMEDIATE ... COMMIT`.
- [x] Migration is idempotent — safe to run twice; second run is a no-op.
- [ ] `email` column has `COLLATE NOCASE`.
- [x] `User`, `UserArtist`, `UserGenreClassification`, `UserEvent` truncated on first migration run.
- [x] `Artist`, `Event`, `Match`, `EventSource`, `GenreClassification`, `ArtistGenre` preserved.
- [x] `AccessRequest` table dropped.
- [x] `User.spotify_id` uniqueness preserved after rebuild; nullable.
- [x] `MagicLink.token_hash` UNIQUE.
- [x] Session pointing at a deleted user id treats it as logged-out; cookie invalidated.
- [ ] `SESSION_SECRET` rotated on deploy (invalidates all pre-wipe session cookies).

### Admin
- [x] `is_admin_user(user)` checks `user.email.lower()` against `settings.admin_emails` (comma-separated, case-insensitive, trimmed).
- [x] `app/routes/genres.py` duplicated admin check replaced with a call to `is_admin_user`.
- [ ] First admin sign-in works before any admin User row exists (magic link creates it; email matches `admin_emails`).
- [x] Grep of codebase shows no remaining references to `admin_spotify_ids` or `user.spotify_id` for identity purposes.

### Cron
- [ ] `python -m app.fetch_cli` runs cleanly against an empty DB.
- [ ] `python -m app.fetch_cli` runs cleanly against a populated DB with events + matches.
- [ ] `app/fetch_cli.py` uses `def main() -> int` + `sys.exit(main())` + `logging` (not `print`).
- [ ] `app/fetch_cli.py` calls `init_db()` + `run_migration()` explicitly at startup.
- [ ] `deploy/wonderland-fetch.timer` shows in `systemctl list-timers` on the VPS.
- [ ] Manual `/admin/fetch` while cron is running does not corrupt data (SQLite lock + `flock`).

### Deployment safety
- [ ] `deploy/deploy.sh` takes an automatic DB snapshot before `systemctl restart wonderland`.
- [ ] Last 10 pre-deploy snapshots retained; older ones auto-pruned.
- [ ] Rollback runbook tested with the dry-run copy.

### Cleanup
- [x] No references to `AccessRequest` or `/request-access` remain in code or templates.
- [x] No references to `admin_spotify_ids` remain.
- [x] `docs/front-end-spec.md`, `docs/project-structure.md`, `docs/setup.md` updated.

## Explicitly not in scope

- Full CSRF middleware on state-changing POSTs (relying on `SameSite=Lax`; documented as accepted risk).
- Self-serve account deletion.
- Email change flow (email is immutable; contact admin).
- Two-step click / email-scanner defense.
- Screenshot-rich walkthrough (text-only for MVP).
- Bootstrapping pytest / tests. Accepted tech debt.
- Privacy policy / ToS.
- Signed-state (JWT) replacement for `_pending_oauth`.
- Refactoring `event_progress` module dict to callback-based (nice-to-have, deferred).
- slowapi migration for `POST /login` throttle (in-memory throttle is enough for MVP).
- Migration to invite/allowlist gate.

## Dependencies & risks

- **Gmail deliverability**: sending from `@gmail.com` via app password is fine at friends-only scale (personal cap: 500/day; expected send rate: 3-10/day). Risk low. Mitigation: switch to Postmark/Resend free tier — one file change if we ever hit throttling.
- **Spotify walkthrough drift**: Spotify's developer dashboard UI changes occasionally, invalidating written steps. Mitigation: text-only means quick fix.
- **Wiped user data**: maintainer accepts loss of manual scores, exclusions, hand-tweaked genre categories, saved events. Confirmed in brainstorm.
- **Single-worker uvicorn assumption**: `_pending_oauth`, in-memory rate throttle, progress dicts all module-level. Multi-worker deploy would break. Not fixed here.
- **`_pending_oauth` state loss on process restart**: user mid-OAuth loses `state`; redirected back to `/setup/spotify`. Acceptable.
- **Startup migration on live VPS**: destructive; runs on next deploy. `deploy/deploy.sh` snapshot + explicit rollback runbook cover this.
- **Session cookie collisions post-wipe**: mitigated by rotating `SESSION_SECRET` in the same deploy.
- **FK enforcement change**: enabling `PRAGMA foreign_keys=ON` on every connection could surface latent orphaned rows in `Match`/`UserArtist`/etc. from historical bugs. Verify with `PRAGMA foreign_key_check;` on the snapshot before deploy; clean up any hits.

## Success metrics

- 3+ friends onboarded without hitting Spotify's cap.
- Zero support tickets for the walkthrough that aren't Spotify UI drift.
- Daily cron runs 7 days straight without failure in `journalctl -u wonderland-fetch`.
- Zero magic-link-related errors in `journalctl -u wonderland` after first-week bedding-in.

## References

### Internal
- Brainstorm: `docs/brainstorms/2026-08-09-byo-spotify-client-id-brainstorm.md`
- Jot: `docs/jots/2026-07-31-open-access-for-friends.md`
- SQLite rebuild reference: `app/migration.py:325-354` (`_add_profile_name_to_genre_classification`)
- Existing OAuth machinery: `app/auth.py:25-88`, `app/routes/auth.py:20-98`
- Existing session config: `app/main.py:27-31`
- Admin check to migrate: `app/templating.py:10-21`
- Duplicated admin check to catch: `app/routes/genres.py:27-33`
- Existing genre-seed helper: `app/scoring.py:141` (`seed_user_genres`)
- Systemd units (already scaffolded): `deploy/wonderland-fetch.service`, `deploy/wonderland-fetch.timer`

### External
- [OWASP Authentication Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html)
- [OWASP Session Management Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)
- [Python `secrets` module docs](https://docs.python.org/3/library/secrets.html)
- [spotipy 2.26 README](https://spotipy.readthedocs.io/en/2.26.0/)
- [starlette SessionMiddleware source](https://github.com/encode/starlette/blob/master/starlette/middleware/sessions.py)
- [SQLite ALTER TABLE reference](https://www.sqlite.org/lang_altertable.html)
- [cryptography.Fernet docs](https://cryptography.io/en/stable/fernet/)
- Spotify Dev Mode 5-user cap (Feb 2026); Extended Quota closed April 2025.
