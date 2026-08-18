---
date: 2026-08-09
topic: byo-spotify-client-id
---

# BYO Spotify Client ID — open signups for friends

## What we're building

Let anyone create a Wonderland account with just an email, then attach their own Spotify developer credentials so they use their own 5-user Dev Mode quota instead of ours. Removes the Spotify-app cap as the bottleneck to onboarding friends without applying for Extended Quota (closed to hobbyists as of April 2025) and without dropping Spotify from the critical path (that's a separate jot, [[public-playlist-artist-import]] / [[manual-artist-entry]]).

Sign-in becomes: email → magic link → click → session. Then a mandatory one-time Spotify setup before the app is usable: user creates their own Spotify dev app, pastes Client ID + Secret, is walked through adding our callback URL as a Redirect URI, then OAuths against their own app. Extends [[multi-user-spotify-auth]] (per-user encrypted tokens are already in place). Existing accounts (maintainer + one test account) get wiped — no migration code.

## Why this approach

Option B (drop Spotify from the critical path) from the [[open-access-for-friends]] jot is lower friction but abandons the live-listening signal that makes scoring interesting. Option A keeps the whole product working as-is for each new user; the cost is a ~10-minute one-time setup they do themselves. For a friends-only tool where the target user is willing to spend ten minutes to get real value, that's the right trade.

Magic-link auth was chosen over passwords because it's a single primitive that also handles email verification and password reset, and because Gmail SMTP is already wired up for `AccessRequest` notifications. Daily systemd cron for event fetches keeps scraper load flat regardless of user count.

No signup gate: implicitly friends-only because we don't advertise it. If abuse ever happens, add an invite-token gate later.

## Server load analysis (does it scale with users? with artists?)

Verified against `app/matching.py:98`, `app/spotify.py:670`, `app/events.py:57`:

**With users:**
- **`fetch_all_events`** — pulls from configured cities via scrapers. Doesn't touch users. Constant per fetch.
- **Artist table growth is O(new artists per user)**, not sub-linear as I first claimed. Realistically ~10s–100s of new artists per new user for the first ~100 users (long-tail listening); overlap kicks in later. So ~10k artists at 100 users is plausible.

**With artists:**
- **`run_matching`** — cost dominated by **fuzzy fallback** at `app/matching.py:156`: for each unmatched lineup name, iterates every artist and runs `fuzz.ratio`. Worst case O(events × unmatched_lineup_names × artists). At 10k artists × ~1k unmatched lineup strings per fetch × rapidfuzz (C-implemented, microseconds per pair) ≈ 10–30 seconds. Runs daily → fine. If it ever hurts, add first-letter bucketing to prune candidates.
- **`resolve_lineup_artists`** — does **NOT** scale with artists. Iterates unresolved lineup names, filters against known artists at `app/spotify.py:719`. More artists = more "already known" = fewer Spotify searches. Gets *faster* as Artist table grows. Cost dominated by unresolved lineup name count + 0.5s sleep between Spotify calls (rate-limit politeness).

**Critical wrinkle:** `resolve_lineup_artists` uses **Client Credentials** (`app/spotify.py:656`) — app-level auth via `settings.spotify_client_id/_secret`, no user needed. **Not subject to the 5-user Dev Mode cap** (that cap only applies to per-user OAuth for listening history). So `settings.spotify_client_id/_secret` must remain configured for lineup resolution even after every user goes BYO. BYO only replaces the per-user OAuth path.

Also worth noting: resolve isn't "run once per artist and done" — new events keep introducing new lineup names, so resolve always has some new work each day. But it caches every resolved artist forever.

## Key decisions

- **No grandfathering — wipe user-scoped data** — only the maintainer + one test account exist today. Truncate `User`, `UserArtist`, `UserGenreClassification`, `UserEvent`. Every user must BYO from day one. No fallback logic, one code path. Maintainer accepts loss of: manual artist scores, exclusions, hand-tweaked genre categories, saved events. Regenerated on re-login: Spotify tokens, display_name, auto-scored artists, seeded genre categories. Preserved: `Artist`, `Event`, `Match`, `EventSource`, `GenreClassification`, `ArtistGenre` (all scraper work retained).
- **Shared `settings.spotify_client_id/_secret` stays** — but only for `resolve_lineup_artists` (Client Credentials, no user cap). Removed from the user OAuth path entirely.
- **Auth: magic links only** — signup, login, and email verify collapse to one flow. Reuses `settings.gmail_address` / `gmail_app_password`. No password hashing, no reset routes.
- **Magic link storage: DB table, single-use, no cleanup** — new `MagicLink` table: `email`, `token_hash`, `expires_at`, `consumed_at`. 15-min expiry, single-use (checked via `consumed_at IS NULL`). No cleanup sweep — indexed on `token_hash`, stays O(log n) even at millions of rows. Add cleanup later only if it ever matters.
- **Session: 30 days rolling** — cookie refreshes on activity.
- **Identity: email primary, Spotify attached post-signup** — `User.email` becomes the unique identifier. `User.spotify_id` becomes nullable, populated after the BYO OAuth callback.
- **BYO credentials: per-user, encrypted with existing Fernet** — new fields `User.spotify_client_id` and `User.encrypted_spotify_client_secret`. `_build_oauth` reads them from the user, no fallback.
- **Redirect URI is fixed and shared** — every user's dev app registers the same prod callback URL (e.g. `https://[wonderland-domain]/callback`). OAuth 2.0 requires exact match (trailing slash, http/https). The walkthrough tells friends: "paste this verbatim, no trailing slash." No code complexity — env var `spotify_redirect_uri` already handles local dev vs prod on our side; friends only ever see prod. If they typo, Spotify returns `INVALID_CLIENT: Invalid redirect URI` which we surface plainly.
- **Force Spotify setup post-signup** — after magic-link click, the app redirects to `/setup/spotify` and stays there until creds are attached and OAuth completes. No poking around an empty app.
- **Event fetches: systemd timer + admin manual retained** — daily systemd timer on the Hetzner VPS runs `fetch_all_events`. `/admin/fetch` stays for on-demand refreshes. Users never trigger scrapers.
- **Settings page: minimal `/settings`** — shows Spotify connection status and lets the user re-enter creds if they revoke their dev app or rotate secrets.
- **Walkthrough: text-only for MVP** — plain numbered steps in `/setup/spotify`. Screenshots and polish come later.
- **Error surfacing: minimal for MVP** — surface Spotify's error messages plainly (`INVALID_CLIENT`, token-exchange errors, etc.). Improve wording after MVP based on what actually trips people up.
- **Remove `AccessRequest` and `/request-access`** — dead code once there's no gate. Delete in this feature.
- **Account deletion: manual** — you delete rows for friends who ask.
- **Skip legals** — friends-only tone; no privacy policy or ToS.

## Migration approach

Follow CLAUDE.md's existing pattern (in-place detect-and-fix in `migration.py`, no migration framework). New function `migrate_to_email_auth()`:

1. Truncate `User`, `UserArtist`, `UserGenreClassification`, `UserEvent` (accepted data loss above).
2. `User` schema changes via SQLite rebuild pattern (per CLAUDE.md): drop NOT-NULL on `spotify_id`, keep unique; add `email` (unique, not-null); add `spotify_client_id` (nullable text); add `encrypted_spotify_client_secret` (nullable text).
3. Create `MagicLink` table.
4. Drop `AccessRequest` table.

Preserves scraped/resolved data — `Artist`, `Event`, `Match`, `EventSource`, `GenreClassification`, `ArtistGenre` all survive.

## Open questions

_(All previous open questions resolved. Any new ones discovered during planning go here.)_

## Next steps

→ `/workflows:plan` to break this into implementation phases:
1. Schema changes (add `email`, drop `spotify_id` NOT-NULL, add BYO cred fields, add `MagicLink`, drop `AccessRequest`)
2. Magic-link auth (send + verify + session)
3. BYO OAuth plumbing (per-user `_build_oauth`, callback attaches `spotify_id`)
4. `/setup/spotify` walkthrough page + guard rail redirect
5. `/settings` page
6. Systemd timer for daily fetch
7. Remove `/request-access` and `AccessRequest` model
