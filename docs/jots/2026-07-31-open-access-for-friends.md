---
date: 2026-07-31
idea: Let friends use Wonderland without hitting Spotify's 5-user dev cap
type: extension
extends: spotify auth / onboarding
status: idea
---

# Open Access For Friends

Spotify's Extended Quota is now closed to individuals (org + 250k MAU + registered business as of April 2025), and Dev Mode dropped from 25 to 5 users in Feb 2026. So the "just apply for extended access" path is dead. Instead, do two things in parallel so friends can actually use the app.

## Rough shape

**Option A — Bring your own Client ID**
- Friend spends ~10 min creating their own Spotify dev app, pastes Client ID + Secret into Wonderland
- Each friend gets their own 5-user quota (only needs 1 slot for themselves)
- Unbounded and fully legal — Spotify's blessed hobbyist path
- Needs: per-user credential storage, docs/walkthrough with screenshots, sane onboarding UX

**Option B — Drop Spotify from the critical path**
- Accept a one-time artist list instead of live OAuth: Exportify CSV, manual paste, Last.fm import
- Owner still uses Spotify auth for their own convenience; friends never need it
- Sidesteps API access entirely for the friend flow
- Overlaps with existing ideas: [[manual-artist-entry]] and [[public-playlist-artist-import]] — this is basically the same shape at a larger scale

Both together = friends pick their poison (setup friction vs. one-time import friction), and Wonderland stops being blocked by Spotify's tightening.

## Open questions

- Which lands first? B is probably faster (leverages the manual-entry work already sketched out) and lower friction; A is more powerful for heavy users.
- For B, what's the minimum viable import format? Just a text list of artist names, or do we want genres/scores too?
- For A, where do per-user credentials live — encrypted in the DB, or session-only?
- Do we want a "friend mode" account type that's clearly lower-featured, or does every account get the same UI with import as one of several signal sources?
- How do we message this in onboarding without making Spotify's restrictions the first thing a new user reads about?
