---
title: Remove genres; rank on listening plus manual control
type: refactor
status: proposed
date: 2026-12-31
---

# Remove genres; rank on listening plus manual control

## Summary

Genres were the second half of the artist score (`signal points × genre multiplier`). Every source of genre data has now broken. The plan is to drop genres entirely and rank artists on listening signals alone. Users get faster ways to say "not this artist", and John's current genre tuning is baked in so his rankings don't suddenly fill with Toto and Fall Out Boy.

Size: medium. Mostly deletion (~1,100 lines of Python, ~250 of templates), plus two small new controls and one migration.

## Why

**Genre data has dried up (checked 31 Dec 2026):**

- **Spotify** returns no genres to apps created after its Feb 2026 change. User 2's 78 top and 42 followed artists came back with none.
- **Last.fm** rejects our key on every call: "Pro Required – the owner of this API key must have an active Pro subscription".
- **MusicBrainz** throttles heavily. Last night 1,382 of 1,838 requests got a 503. With a contactable User-Agent and retries, a local test still got 34 × 503 out of 42.
- The nightly backfill spends about 40 minutes retrying the same ~740 artists that are in nobody's library. Recent nights it found 0, 0, 25 and 2 genres.

**What genres do today:**

| | User 1 (John) | User 2 |
|---|---|---|
| Classified genres | 213 (35 high, 24 medium, 154 low) | 0 (340 unclassified) |
| Artist multipliers | 482 of 1,085 at ×0.1, 170 at ×0.3, 57 at ×1 | all ×0.3 |
| Manual scores used | 2 | 0 |
| Artists scoring ≥50 (with → without genres) | 3 → 10 | 0 → 52 |
| Upcoming events scoring ≥50 (with → without) | 6 → 10 | 0 → 12 |

- **For new users, genres only hurt.** Every artist is ×0.3, so every score looks grey "low" and sits below the artists-page divider. Ranking order is unchanged, but the colours and the divider are wrong for them.
- **For John, genres do real filtering.** Without them, 11 of his top 25 artists change (Imagine Dragons, Linkin Park, Avril Lavigne and Bastille come in). 8 of his top 30 London events change: Toto, Fall Out Boy, alt-J and aespa in; Peggy Gou, David Guetta and Yotto out. Whatever replaces genres has to cover this.
- **Event scores won't bunch up at the top:** no event hits the 100 cap with or without genres, for either user.

## Decisions to confirm

1. **Remove completely, or keep genres as an optional extra?** *Recommend remove.* Optional genres would mean keeping the data pipeline alive for one user, with no working data source. The genre UI would sit empty for everyone else.
2. **How to keep John's tuning:** *recommend a one-off "bake" in the migration.*
   - Every artist of John's at **≤ ×0.1** (482 artists) becomes **excluded**.
   - Everything else falls back to listening-only scoring.
   - The baked artist IDs go to `data/genre-bake-2026-12-31.json`, so the bake can be inspected or reversed.
   - Alternative: bake into manual scores (current multiplier × points). That freezes those artists' scores, so they'd stop following his listening. Not recommended.
3. **What replaces genres day to day:** *recommend two quick ways to exclude* (Phase 1) rather than anything genre-like:
   - from an event's lineup chip;
   - bulk-select on the artists page.
4. **Drop the tables, or leave them unused?** *Recommend drop*, after a DB snapshot (deploy doesn't currently take one). Leaving dead tables invites half-removed code.

## Phases

Each phase is one commit. Phases 0–1 ship first while genres still work, so John can try the new controls. Phases 2–5 ship together in one deploy.

### Phase 0: fix manual score / exclude clobbering (small, ship now)

Both forms post to `POST /artist/{id}/score` (`app/routes/artists.py:387`), which always writes both fields:

- Ticking **Exclude** on the artist page sends no `manual_score`, which **wipes the manual score**.
- **Setting a score** from the artists-list modal sends no `excluded`, which **un-excludes** the artist.

Fix: split into `POST /artist/{id}/score` (manual score only) and `POST /artist/{id}/exclude` (excluded only). Update `artist_detail.html` and the modal in `artists.html`.

Also: `app/ARCHITECTURE.md:70` says excluded artists "get 0". In fact they keep their score and are skipped in event scoring (`routes/events.py:31, :115, :299`). Fix the doc.

### Phase 1: quick exclusion controls (small to medium)

- **Events:** each matched lineup chip in `events.html` and `event_detail.html` gets a small "×", meaning "not into this artist". It HTMX-posts to `/artist/{id}/exclude` and re-renders the results, so the event drops or re-ranks straight away.
- **Artists page:** a checkbox per row with an "Exclude selected" action, posting to a new `POST /artists/exclude` with a list of IDs. There's also a "Show excluded" toggle; today excluded artists are listed with only a label.
- **Spec:** update `docs/front-end-spec.md` (Events, Artists, Artist Detail).

### Phase 2: scoring without genres (small)

- `app/scoring.py`:
  - `auto_score = min(signal points, 100)`;
  - remove `CATEGORY_MULTIPLIERS`, `genre_multiplier`, `get_genre_map`, `seed_user_genres`, and the dead `user_has_genres`;
  - `score_breakdown` stops returning `mult`;
  - `compute_auto_score(signals)` and `rescore_user_artists` stop loading `ArtistGenre`.
- `_score_breakdown.html:9`: remove the "×N genre match" line.
- `artists.html:82-87`: the divider at score <30 says "probably not going to dance to these". Reword it to something neutral ("lighter listening below"), or drop it.
- Callers to update: `spotify.py:162, 182-204, 292, 464, 474`; `routes/artists.py:249-262, 335-354`; `routes/auth.py:285-286`; `routes/genres.py` (deleted in Phase 4).

### Phase 3: remove the genre data pipeline (medium, mostly deletion)

- `app/spotify.py`: remove all of the following:
  - the MusicBrainz and Last.fm constants and `_mb_get`;
  - `_backfill_genres`, `backfill_missing_genres`, `backfill_lastfm`, `_backfill_genres_lastfm`;
  - `_sync_genre_classifications`, `_sync_artist_genres`;
  - the genre handling in `import_all_artists` (:131-162) and `_ensure_artist`.
  - The source-ordering comments ("genre-bearing sources last") go too.
- `app/fetch_cli.py`: drop the backfill and `rescore_all_users` steps. Rescoring only needed new genres.
- `app/routes/artists.py`:
  - `_match_and_backfill` becomes match-only;
  - delete the unlinked `POST /backfill-lastfm`;
  - delete the unused `?genre=` filter.
- `app/templating.py:42-46`: the matching toast drops "still looking up genres…" and just says "You match N upcoming events".
- Config:
  - remove `last_fm_api_key` from `app/config.py:31`;
  - remove `LAST_FM_API_KEY` and `LAST_FM_SHARED_SECRET` from `/etc/wonderland.env` (by hand, after deploy) and `docs/setup.md:19`;
  - update the descriptions in `deploy/wonderland-fetch.service` and `.timer`.
- Keep the fetch lock shared between post-import matching and the nightly run. It still prevents two matching runs at once.

### Phase 4: remove the genre UI and onboarding step (medium, mostly deletion)

- Delete `app/routes/genres.py` and its include in `main.py:18, :85`.
- Delete these templates: `genres.html`, `genre_detail.html`, `genre_row.html`, `_genre_tags.html`, `choose_profile.html`.
- `routes/auth.py`:
  - remove `/choose-profile` (GET and POST);
  - `/callback` (:250) always redirects to `/artists`;
  - drop the `VALID_PROFILES` import.
- `base.html`:
  - remove the Genres nav links (:349, :371) and `clampGenreTags()` (:390-401);
  - remove the `.genres-table` and `.genre-mult` CSS.
- `.genre-tag` is reused for event lineup chips (`events.html:159-167`, `event_detail.html:41, :43, :99`). Rename it to `.artist-chip` rather than deleting it. Drop the `.high`/`.medium`/`.low` variants.
- Remove the Genres column and tags from `artists.html` (:74, :111-114) and `artist_detail.html` (:12, :31).

### Phase 5: data migration (small, the one risky step)

Add a step to `app/migration.py`, following the usual "detect the old schema, fix it in place" pattern:

1. **Detect:** `artistgenre` table exists.
2. **Bake** (decision 2): for each user with classified genres, compute the current multiplier per artist with the old formula, inlined in the migration. Set `excluded = 1` where it is ≤ 0.1. Write the IDs to `data/genre-bake-<date>.json`. Expected: about 482 artists, all John's.
3. **Drop** the `artistgenre`, `genreclassification` and `usergenreclassification` tables, and the `user.genre_profile` column. The server's SQLite is 3.45, so `DROP COLUMN` works.
4. **Rescore** all users with the new formula, so scores are right straight after deploy rather than at 6am.

Then:

- Remove the old genre migrations and seeds that are now dead: `_migrate_genres_to_junction_table`, `_add_genre_profile_column`, `_add_profile_name_to_genre_classification`, `_PROFILE_SEEDS`/`_seed_profile_templates`, `_migrate_genre_categories`, `_seed_user_genre_classifications` and `_CATEGORY_REMAP`.
- Remove the genre lines in `_migrate_to_email_auth` (:347) and `_add_user_fk_cascade` (:374).
- Remove the models `ArtistGenre`, `GenreClassification`, `UserGenreClassification` and `User.genre_profile`.

**Before deploying:** snapshot the live DB by hand (`sqlite3 … ".backup /srv/wonderland/data/wonderland.db.pre-genres-<date>.bak"`). `deploy.sh` takes no backup. Adding one there is a sensible small extra.

### Phase 6: docs

- `docs/decisions.md`:
  - propose an entry, "Genres removed; ranking is listening signals plus manual control", with the data above;
  - mark the "Genre multipliers are per-user" section as superseded;
  - reword the scoring-philosophy paragraph (:13) and the build-order line (:9).
  - Per `working-with-me.md`, propose the wording to John before writing it.
- `app/ARCHITECTURE.md`: flow diagram, scoring formula, the Genre System section, schema.
- `docs/front-end-spec.md`: remove the Genres, Genre Detail and Choose Profile sections; update nav, artists, artist detail and toasts. Also fix the stale choose-profile timing (:229, :236, :246).
- `docs/project-structure.md`, `docs/working-with-me.md:25-26`, `README.md:22`.
- Move to `docs/jots/done/` (as dropped):
  - `2026-03-30-genre-lookup-caching`;
  - `2026-04-01-genre-profile-templates-admin-ui`.
- Close `docs/known-issues/stephen-wrong-genres.md`.
- Historical plans and brainstorms stay as they are.

## Ship order

1. **Phase 0 + Phase 1:** deploy. John uses the × and bulk-exclude for a few days with genres still on, to check the controls feel right.
2. **Snapshot the DB.**
3. **Phases 2–5:** one deploy.
4. **Check on live:**
   - `artistgenre` is gone;
   - John has about 482 newly excluded artists;
   - spot-check his top 30 London events against the "without genres + bake" list;
   - user 2's scores are spread out (expect about 52 artists ≥50);
   - the nightly run finishes in minutes, not the current ~50.
5. **Phase 6 docs**, after confirming the decisions entry.
6. **Remove the Last.fm env vars** from the server.

## Risks

- **John's ranking shifts** even with the bake. The artists the bake leaves at ×0.3–×0.5 (about 300) will rise by 2–3×. Mitigation: Phase 1's quick controls, and a before/after top-30 list for John to look over.
- **Scores rise for everyone.** Colour thresholds (≥30, ≥50) and the divider will look different. That's intended for new users, but worth eyeballing.
- **The drop can't be undone without the snapshot.** Hence the manual backup step, and the bake list written to `data/`.
- **New genre data won't come back.** If a working genre source appears later, re-adding means rebuilding the pipeline. Accepted.

## Out of scope

- Genre-based discovery ("similar vibes") or embeddings. The product-direction brainstorm idea would need its own data source anyway.
- Per-event "hide this event" (separate from excluding an artist).
- Manual artist entry (`docs/jots/2026-03-28-manual-artist-entry.md`).
