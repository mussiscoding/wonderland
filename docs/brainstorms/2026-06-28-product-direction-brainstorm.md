---
date: 2026-06-28
topic: product-direction
agents:
  - competitive-landscape (best-practices-researcher)
  - adjacent-uses (product-strategy)
  - ux-audit + unshipped-ideas (repo-research-analyst)
  - matching-engine-quality (repo-research-analyst)
---

# Wonderland — Product Direction Review

Multi-agent product review run on 2026-06-28 covering competitive landscape, adjacent use cases, current-app UX, and matching-engine quality. Each agent ran in parallel with no shared context. This file captures the synthesis and the four raw reports as appendices.

---

## Where wonderland sits

The competitive agent confirmed something worth saying out loud: **the Spotify-library × full-text-scraped-lineup primitive is genuinely under-exploited.** Every competitor either starts from a ticketing inventory (Bandsintown, DICE, Spotify Concerts) or from artist-follow lists (Songkick) — both miss support acts, B2Bs, and label-night billings, which is exactly where serious gig-goers find their best nights. Multi-source scraping sidesteps Bandsintown/DICE/Spotify's inventory blind spots. The personal-tool framing removes the structural pressure (affiliate fees, festival promotion) that makes peer apps worse over time.

**The thing to do is double down on the differentiator and stop treating "feature parity with Bandsintown" as a goal.**

## Convergent themes (multiple agents flagged independently)

| Theme | Why it landed across reports | Bet size |
|---|---|---|
| **Trip mode** ("I'm in Berlin Mar 14–17") | Strategy ranked 10x for the Berlin contingent; competitive named it white space #2; uses primitives that already exist (city + date + score) | **Small build, huge utility** |
| **Crew mode** (crew score + "who's saved this") | Strategy ranked 10x; competitive named white space #3; friend-group framing makes it cheap (hardcoded crew, no friend-request UX) | **Small build, transformative** |
| **Venue-as-curator** | Competitive named white space #1; strategy had it as "Venue Radar" | Small standalone, **10x in a digest** |
| **Deep-lineup matching** | Competitive said this *is* wonderland's right primitive; engine agent showed it's actually buggy today (`presents` split, Eventbrite missing lineups, festivals scraped as 1 event) | **Already half-broken; fix unlocks the differentiator** |
| **The freshness question** | UX audit: `/events` doesn't answer "anything new since I looked?" — the only question users have on a Tuesday | Single badge or a digest closes it |

## Single biggest finding from each agent

- **Strategy** → **Weekly digest** (compounds every other feature, fixes the "you only get value when you open the app" failure mode)
- **Competitive** → **wonderland's primitive is already right** — its job isn't to add features, it's to deliver the primitive's full promise (depth, freshness, completeness)
- **UX** → **Post-onboarding → `/events`** is a literal one-line change that fixes the "so what?" landing
- **Engine** → **Embeddings + ANN for artist resolution** is the step-change technique that fixes matching, scoring, AND unlocks Similar Vibes / "events that feel like ones I love" in one move

## Decisions summary

Triaged 2026-06-28. Counts: **6 🟢 ship now · 7 🟡 dig · 4 🟡 park · 1 ❓ explain · 8 🔴 skip.**

| Legend | Meaning |
|---|---|
| 🟢 | ship now (in the next bundle) |
| 🟡 dig | promising — investigate / spike before committing |
| 🟡 park | keep on radar, not now |
| ❓ | needs an explanation before triage |
| 🔴 | skip |

## Opportunity map (annotated)

### A. Trivial fixes that compound (ship in a day)
1. **Post-onboarding → `/events?view=mine`** — 🟢 **ship**
2. **Shrink the 352px artist-page Spotify embed to 152px** — 🔴 **skip** (intentional size)
3. **Collapse the event-detail Spotify embed grid behind a "Listen ▸" disclosure** — 🟢 **ship**
4. **Score sort + Saved view conflict** — 🟢 **ship** (suppress score sort on saved)
5. **Toast after H/M/L genre click confirming N artist re-scores** — 🟢 **ship**
6. **Rename "Tonight" → "Today"** — 🟢 **ship**

### B. Matching-engine fixes
1. **Fix `matching.py:86` `presents` split** — 🟡 **dig** (validate the split-direction fix against a sample of real lineup strings before shipping — risk of regressing "Anyma presents ÆDEN"-style cases)
2. **`unicodedata.normalize` for accented characters** — 🟢 **ship** (one-liner, no downside)
3. **Genre multiplier `mean()` → `max()`** — 🔴 **skip** (intentional — mean is the desired behaviour; cross-genre dilution is by design here)
4. **MusicBrainz alias table** — 🟡 **dig** (measure how many missed matches an alias map would actually recover on the current DB before building the persistence layer)
5. **Recency decay on Spotify signals** — 🔴 **skip**
6. **Festival-event recursion** — 🟡 **dig** (scope: which scrapers can detect "this is a festival entry, lineup is on a sub-page"? which festival sites parse cleanly?)
7. **Eventbrite description parsing** — 🟡 **dig** (sample a few Eventbrite events, see how reliable the description-text structure is; LLM extraction vs regex)

### C. New surfaces that exploit the existing engine
1. **Trip mode** — 🔴 **skip**
2. **Tour-following / artist watchlist** — 🟡 **dig** (worth exploring with push notifications too — PWA / web push as the delivery mechanism; what's the smallest version that ships?)
3. **Venue Radar** — 🟡 **dig**
4. **Crew mode** — 🟡 **park** (defer until there's more than 1 active user; revisit when 2nd person joins)
5. **Listened-but-never-seen** — 🔴 **skip**

### D. Lifecycle / outbound
1. **Weekly digest email** — 🔴 **hard skip**
2. **"Artists I'm seeing soon" auto-playlist** — 🟡 **park** (interesting, not now)
3. **iCal export of saved events** — 🟡 **park** (already in `docs/ideas/`, no new work here)
4. **Share-to-WhatsApp event format** — 🟡 **park** (already in `docs/ideas/`, no new work here)

### E. Engine architecture step-changes
1. **Embeddings + ANN over Spotify artist catalog** — ❓ **needs explanation before triage.**

   *What it is:* Instead of comparing artist names with fuzzy string matching (Levenshtein / token-ratio), you turn each artist into a vector of ~384 numbers — the "embedding" — derived from a small ML model that reads the artist's name plus their genres plus optionally a few track titles. Artists that are semantically similar (same scene, same aliases, same sub-genre) end up close together in that vector space. **ANN** (approximate nearest neighbour) is the data structure that lets you ask "give me the 10 artists most similar to this vector" in milliseconds without comparing to every artist one by one. Implementation-wise: `sentence-transformers` or OpenAI's embedding API to make the vectors; `sqlite-vec` extension to store and query them inside the existing SQLite DB — no new infra.

   *What it would do for wonderland:* (a) **Aliases for free** — "Ramadanman" and "Pearson Sound" land in the same neighbourhood without a hand-maintained alias table. (b) **Replaces the rate-limited Spotify-search loop** in "Resolve Lineup Artists" (`spotify.py:670-785`) which currently gives up at HTTP 429. (c) **Unlocks Similar Vibes** (`docs/ideas/2026-03-27-similar-vibes-discovery.md`) almost for free — cosine similarity between user's top artists and event lineups. (d) **Enables "events that feel like ones I love"** — average the vectors of a saved event's lineup, find lineups with similar average. The biggest single technique change available.

   *Pick a colour:* if this interests you, mark it 🟡 dig and we'd spike it; otherwise 🔴 skip.

2. **Berlin coverage expansion** (`restklub.de`, About Blank, Sameheads, Wilde Renate, Bandcamp event RSS) — 🔴 **skip**
3. **SQLite WAL + busy_timeout** — 🟡 **dig** (saved-events feature will expose this more; worth a small spike on cost + risk)

### F. Reflective
1. **Year in Wonderland** — 🔴 **hard skip**

---

## Next bundle (the 🟢 + the 🟡-digs)

### Ship bundle (one PR, half a day)
1. A1 — Post-onboarding → `/events?view=mine`
2. A3 — Event-detail Spotify embeds behind a "Listen ▸" disclosure
3. A4 — Fix Score sort × Saved view (rank `—` above 0, or suppress on saved)
4. A5 — Toast after H/M/L genre click
5. A6 — Rename "Tonight" → "Today"
6. B2 — `unicodedata.normalize` in `matching.py`

### Dig backlog (spike-then-decide, in roughly this order)
- **C2 — Artist watchlist (with push notifications angle)** — likely the most ambitious yellow; could grow into the next feature like saved-events did
- **C3 — Venue radar** — same shape as artist watchlist; build either, the other gets ~70% for free
- **B7 — Eventbrite description parsing** — biggest match-quality win in the matching bucket; depends on whether description text is structured enough
- **B6 — Festival-event recursion** — scope-heavy; probably needs to pick 1–2 specific festivals to start
- **B4 — MusicBrainz alias table** — measure first (how many misses would it actually catch?), then decide
- **B1 — `presents` split-direction fix** — small but needs a lineup sample to validate against
- **E3 — SQLite WAL + busy_timeout** — infrastructure work; do before the next concurrent-write feature

### Parked (keep on radar)
- C4 (crew mode — revisit when 2nd user joins)
- D2 (auto-playlist)
- D3 / D4 (iCal, WhatsApp — already in `docs/ideas/`)

### Awaiting explanation
- E1 (embeddings + ANN) — see above; needs your green/yellow/red call after reading the explanation.

---

# Deep dives — B1 & E1

Added 2026-06-28 to help triage the two items that weren't a simple ship/skip call.

## B1 — the `presents` split (in detail)

### What it does today

`app/matching.py:60-95`. The outer lineup parser splits on commas first (line 69), then for each fragment, if `"presents"` appears anywhere in it, it keeps everything *before* and throws away everything after:

```python
if "presents" in name.lower():
    before = name.lower().split("presents")[0].strip()
    if before:
        name = before
```

### Walk through four real-world cases

| Lineup string | Today's behaviour | What you'd want |
|---|---|---|
| `"Anyma presents ÆDEN"` | Keeps `"anyma"` ✅ | Anyma (he's the artist you'd follow) |
| `"Hessle Audio presents Pearson Sound, Pangaea, Ben UFO"` | After comma-split: `"Hessle Audio presents Pearson Sound"` → keeps `"hessle audio"` ❌ | Pearson Sound — Hessle is a label |
| `"Boiler Room presents Skee Mask"` | Keeps `"boiler room"` ❌ | Skee Mask — Boiler Room is a series |
| `"John Talabot presents OL"` | Keeps `"john talabot"` | Depends — you follow Talabot, not OL? You're fine. The other way? Lost. |

So the rule "keep the before-half" works for ~half (artist-presents-their-own-show) and breaks the other half (label/series presents a roster). **The matching engine is silently throwing away names you'd recognise on label nights.**

### The proposed fix

Emit *both* sides as candidates. Each candidate runs through the existing exact/fuzzy match path. Whichever side actually has an Artist row in your DB matches; the other side fails silently. Hessle Audio probably has no Artist row, so it just drops; Pearson Sound matches. No false positives for the common case.

### Why it's marked 🟡 dig, not 🟢 ship

1. **Validate against real data.** Need to know how many entries in your live `event.lineup_parsed` actually contain `"presents"`, and what the artist-presents-show vs label-presents-artist split looks like. That tells us the real-world ROI.
2. **De-dupe risk.** If "Anyma presents ÆDEN" emits both, and "Anyma" *also* appears elsewhere in the same lineup, naive scoring would count Anyma twice. The existing `_dedup_names` in matching.py handles within-list dedup, and the match-counting path (`run_matching`) has a `matched_artist_ids` guard that already protects against this — but worth confirming.
3. **It's part of a class.** Same issue arguably applies to `"X with Y"`, `"X feat. Y"`, `"X & Y"`, `"X meets Y"`, `"X b2b Y"` (handled), and stage/series prefixes. Worth deciding whether to fix one or fix the family.

### The spike (≤2 hours)

```sql
-- How big is the population?
SELECT COUNT(*) FROM event WHERE EXISTS (
  SELECT 1 FROM json_each(lineup_parsed)
  WHERE LOWER(value) LIKE '%presents%'
);

-- Sample 50 of them
SELECT lineup_parsed FROM event WHERE ... LIMIT 50;
```

Eyeball the sample, classify each as "before-side is right" vs "after-side is right" vs "both are right" vs "neither." That gives a decision in 30 minutes of reading.

---

## E1 — Embeddings + ANN (in detail)

The hand-wavy version is "use embeddings, it'll solve aliases magically." Below is the grounded version mapped to your actual code.

### What's broken today

`app/spotify.py:670-785` — `resolve_lineup_artists()`. The flow for an unresolved lineup name (one with no Artist row yet):

```
For "Ramadanman":
  1. Call Spotify search API: sp.search(q="Ramadanman", type="artist", limit=1)   ← rate-limited
  2. Take the first result back
  3. Accept only if fuzz.ratio("ramadanman", result_normalised) >= 75
  4. On HTTP 429: GIVE UP ENTIRELY (line 768-771: `break`)
  5. sleep 0.5s between every call
```

Failure modes embedded in this:

- **"Ramadanman"** — Spotify's search may not know it's the same person as Pearson Sound. Returns nothing useful, you lose the match even though Pearson Sound IS in your library.
- **"PEARSON SOUND (live)"** — Spotify search might find Pearson Sound but the fuzz.ratio cutoff against the normalised form might fail if there's residual junk.
- **Rate-limited halfway through 800 names** — line 771 hits `break`, the rest stays unresolved until next run, which will also rate-limit. Backlog grows.
- **Every lineup-name lookup costs a Spotify API call** — slow, rate-fragile, and uses Spotify as ground-truth for "is this a real artist?", which it isn't (Spotify's catalogue ≠ the world).

### What an embedding is

A fixed-length array of numbers (typically 384 or 1536) that represents an artist in a way that captures *meaning, not spelling*. A small ML model — an "encoder" — reads some text about the artist and outputs the vector.

The crucial property: artists that are *semantically similar* end up close in vector space, even if their text doesn't overlap.

| Artist text | Vector (illustrative) | Distance to "Pearson Sound" |
|---|---|---|
| `"Pearson Sound, dubstep dub techno UK"` | `[0.12, -0.34, 0.87, …]` | 0 (self) |
| `"Ramadanman, dubstep UK garage"` | `[0.14, -0.31, 0.85, …]` | very close — same person |
| `"PEARSON SOUND (LIVE)"` | `[0.13, -0.33, 0.86, …]` | very close — same artist, different casing |
| `"Pearson Sounds"` (typo) | `[0.11, -0.34, 0.88, …]` | very close — typo |
| `"Charlotte de Witte, techno Belgium"` | `[-0.51, 0.22, -0.40, …]` | far — different artist |
| `"DJ Tennis, italo disco"` | `[-0.30, 0.40, 0.05, …]` | far |

You get aliases, casing, typos, and "is this near other DJs in the same scene" — all from one vector representation. No alias table to maintain.

### What ANN is

**Approximate Nearest Neighbour** — the data structure that lets you ask "give me the 5 artists closest to this query vector" in <1ms without comparing to every artist one-by-one. `sqlite-vec` is a SQLite extension that adds this *inside the SQLite DB you already have*. No new infra, no Redis, no separate vector DB.

### What this replaces in wonderland

The Spotify-search-then-fuzz loop becomes:

```
ONE-TIME (after each Spotify import):
  For each new Artist row:
    text = artist.name + ", " + ", ".join(artist.genres_from_artistgenre)
    vector = embed(text)
    INSERT INTO artist_embedding (artist_id, vector) VALUES (...)
  ~10k artists × ~3ms each on CPU = 30 seconds. One time.

PER LINEUP NAME (replaces the Spotify search loop):
  query_vector = embed(lineup_name)
  nearest_5 = vec_search(query_vector, k=5)
  best = nearest_5[0]
  if best.similarity > 0.85:
    link this lineup name to best.artist_id
```

What this fixes:

- ✅ Aliases work without a hand-maintained table
- ✅ Zero Spotify API calls during resolution → zero rate limit risk
- ✅ Typos and styling variations match
- ✅ No more "give up at 429"
- ✅ Faster (no 0.5s sleep between names)

### What it unlocks beyond just matching

All fall out of the same vector infrastructure:

1. **Similar Vibes Discovery** (`docs/ideas/2026-03-27-similar-vibes-discovery.md`): cosine similarity between your top artists' vectors and event lineups surfaces events you'd love that don't match any single artist exactly. The "scene graph" feature in one query.
2. **"Events that feel like this one."** Average all lineup vectors of an event → that's the event's vector. ANN-search for the 10 nearest events. Becomes a "more like this" feature on `/event/{id}`.
3. **Personal taste vector.** Average your top-20 artists' vectors → that's your taste vector. Rank every event by cosine distance from it. Personalised ranking that doesn't depend on per-artist match at all — it captures vibe, not exact match.

### Cost

- **Local model** (sentence-transformers, all-MiniLM-L6-v2): ~80MB download once, no API. Free.
- **OpenAI** (text-embedding-3-small): $0.02 per 1M tokens. 10k artists × ~20 tokens = 200k tokens = **$0.004 total one-time**. Negligible.
- **`sqlite-vec` extension**: ~5MB SQLite plug-in. No infra change.

Either way: small. The hard part isn't infra — it's measuring whether the technique actually beats the current fuzz.ratio for *your* data.

### Honest risks

1. **It's a new technique in this codebase.** The current matching is small + dumb (~200 lines). This is medium + cleverer. Maintenance cost goes up.
2. **Quality is empirical.** The embedding model needs to have seen enough of your scene's artists during training to know aliases. Famous artists: definitely. Obscure underground DJs: maybe not. Need to measure on your data, not vibe-check.
3. **Threshold tuning replaces fuzz threshold tuning.** Cosine-similarity cutoff (probably 0.80–0.90) is the new equivalent of `fuzz.ratio >= 75`. Same kind of tuning, different number.
4. **Marginal benefit if matching is already 95% good.** If the existing path handles the common case fine, embeddings only help the tail. Whether that tail is high-value (aliased DJs you'd love) or low-value (obscure typos) is empirical.

### The validation spike (~half a day)

1. **Build ground truth.** Pull 100 currently-unresolved lineup names from your DB. For each, *you* answer: "is this an artist in my Spotify library? Which one?"
2. **Run embeddings + ANN on the same 100.** Measure how many it correctly resolves.
3. **Compare to the current Spotify-search-then-fuzz pipeline.** Apples-to-apples.
4. If embeddings resolve materially more (>20% lift): build it. If marginal: skip.

That spike gives a definitive answer in 4 hours and risks no code changes.

---

# Appendices — raw agent reports

<details>
<summary><strong>Appendix A — Competitive landscape & white space</strong></summary>

## 1. Direct competitors

**Bandsintown.** Distinctive: largest aggregator (60M+ users), best at "this artist you follow is touring" alerts, deep Apple Music/Spotify integration. Fails serious gig-goers because the Discovery feed is shaped by Bandsintown Pro paid placements — festivals and tour-supported artists buy reach. Notification reliability has degraded in 2026 (Reddit/Trustpilot: users repeatedly auto-unfollow artists, email spam despite unsubscribe). Cannot click a festival to see the full lineup. Treats a 200-cap club show and an arena tour as equivalent signal.

**Songkick.** Acquired by Suno (from Warner) in 2026 along with 25-staff cut. No longer a focused product — now infrastructure for AI-artist live monetisation. Brand still works for tracking, but the app is in maintenance mode and Spotify/Apple Music have absorbed the "concerts page" job it used to own.

**DICE.** Distinctive: best-in-class app UX, human + algo curation, strong in London/Berlin clubs, no resale/no bots. Fails because it only surfaces what's *on DICE's ticketing platform* — entire chunks of Berlin (Berghain direct sales, RA-only events, Telegram-only parties) are invisible. Discovery feed is shallow once you've followed 20 artists.

**Resident Advisor.** Distinctive: definitive techno/house listings for Berlin/London, club-night-first (not artist-first), great for "what's on at Tresor Saturday." Fails because there's zero personalisation — you must already know what you're looking for. No "match my taste" layer. RA Guide is curated *for* the scene, not *by* your listening.

**Last.fm Events.** Effectively abandoned. Independent again as of May 2026 but Events is a thin Songkick/Bandsintown wrapper, no recent product investment. Scrobbling data is the gold mine no one has properly mined for gig matching.

**Festicket.** Festival-only, marketplace economics push you toward whatever has inventory + commission. Fine for "I've already decided to go to Sónar," useless for discovery.

**Skiddle.** UK-only, strong in club/festival ticketing outside London (Manchester, Leeds, Bristol). Discovery is keyword/genre-filter based, not taste-based. Algorithm doesn't know who you listen to.

**Spotify Concerts / Concerts Near You / Live Events feed.** The biggest threat *on paper*. Weekly "Concerts Near You" playlist, daily Live Events feed, follow-a-venue (2026), SeatGeek in-app ticketing (US-only, 15 venues). Fails because: (a) sourced from Ticketmaster/SeatGeek/Bandsintown — same blind spots as Bandsintown, plus a US tilt; (b) optimised for ticket conversion, not lineup matching; (c) only surfaces *headline* artist match, ignores 3rd-on-the-bill and B2B sets.

## 2. Adjacent tools and the *jobs* they do

- **Setlist.fm** — "Will I actually hear the songs I love?" Set-list prediction is the unspoken question behind every ticket purchase. No discovery app touches this.
- **RA Guide / venue programme pages (Berghain.berlin)** — "What's the *vibe* of this venue this month?" Trusted-curator-as-filter.
- **Reddit (r/electronicmusic, r/aves, city subs) + Telegram channels** — "Catch the announcement before it sells out." Telegram beats every ticketing app by hours. Also: socially-validated lineups ("is this actually good?").
- **Friend group chats / paper diaries / Notion pages** — "What are *we* going to in March?" Coordination is done outside every app.
- **Apple Music New Releases / Spotify Release Radar** — "This artist dropped a record, are they touring it?" Release-to-tour linkage is broken everywhere.
- **Songsterr / YouTube live sets** — "Is the live show actually worth it?"

## 3. White space — five concrete unmet needs

1. **Venue-as-curator profiles.** "Show me venues that consistently book artists I love." Nobody ranks venues by *your* taste-match rate over 12 months. Berghain, Phonox, fabric, Cafe OTO each have a fingerprint — surface it.
2. **Trip mode.** "I'm in Berlin Mar 14–17, rank every gig by match score." DICE/RA can list, none can rank. Massive for the friend group's actual use case.
3. **Crew mode.** "What works for me + 3 friends?" Intersection of taste profiles. Spotify Blend exists for playlists, nothing exists for gigs.
4. **Deep-lineup matching.** Most apps only match headliners. A serious gig-goer cares that the warm-up is Hodge or the B2B is rRoxymore. Scrape every name, match every name.
5. **Announcement latency tracking.** "Tell me the *instant* this venue/promoter announces" — not when Ticketmaster ingests it 36 hours later. This is what Telegram does and what every app fails at.

Bonus: **listened-but-never-seen** (artists in your top-200 you've never seen live) and **scene graph** ("artists who play with artists you love").

## 4. What Wonderland already does that nobody else does

The **Spotify-library × scraped-lineup-as-text** primitive is genuinely under-exploited. Every competitor either (a) starts from a ticketing inventory and bolts on personalisation, or (b) starts from artist-follow lists. Wonderland starts from *actual listening behaviour* and matches it against *the full text of the lineup* — including support acts, B2Bs, festival 4pm slots. This is the right primitive because it's the only one that mirrors how a serious gig-goer actually decides: "wait, *who's* on this bill?" Multi-source scraping (RA + DICE + Skiddle + Eventbrite + Ticketmaster) sidesteps every single competitor's inventory-lock problem. Personal/friend-group scope means zero pressure to take affiliate money — the structural advantage Bandsintown can never have.

## 5. Anti-patterns to avoid

- **Affiliate-driven ranking.** Bandsintown's original sin. Wonderland has no commercial pressure — keep it that way; never re-rank by ticket-margin.
- **Headliner-only matching.** Spotify Concerts' failure mode. A 70%-match support slot beats a 95%-match arena tour you'll hate the room for.
- **Arena-tour bias.** Don't recommend Coldplay because someone played Yellow once. Weight by recency, play-count, and *recent* listening — not lifetime scrobbles.
- **Social-feed clutter.** Bandsintown drowns the signal in "your friend is interested in…" noise. Keep saved-events private by default.
- **Push-notification spam.** The single biggest complaint about every peer app in 2026 reviews. One digest > ten pings.
- **Ticketing lock-in.** Don't become a ticket reseller. Link out. Stay a *discovery layer*.
- **Festival over-promotion.** Festivals have 80+ artist lineups so they statistically win any naive match score. Normalise by lineup size, or score per-stage/per-day.
- **Genre-tag dependence.** RA-style genre filters are lossy ("techno" covers Surgeon and Charlotte de Witte — wildly different rooms). Trust the artist-level match; ignore the genre tag.

</details>

<details>
<summary><strong>Appendix B — Adjacent uses & product strategy</strong></summary>

## 1. Adjacent use cases (same engine, new question)

### Travel Mode
A date-range + city overlay: "I'm in Berlin Mar 14–17, what's on for me?"
**Why it works for wonderland:** city + date + per-user score already exist as first-class concepts. The only missing primitive is a saveable trip window — everything else is a tighter `WHERE` clause and a different page header. Solves a real friend-group pain (people travel between LDN/BER constantly) that no general listings site solves well.
**Sketch:** New `/trip` route. Pick city + date range, get a single dense page: top-scoring events, an "even-if-zero-match" curiosity section (your highest-scoring venues that week), and a one-tap "save all matches above 70". Trips persist so the page stays useful as new scrapes land.
**Build cost:** Small. Mostly a filtered view + a `Trip(user, city, start, end)` table.
**10x or 1.5x:** **10x** for the Berlin half of the friend group.

### Tour-Following ("Watchlist artists")
Pick an artist (in or outside your library), get pinged whenever any scraped lineup lists them in the cities you care about.
**Why it works for wonderland:** the lineup-extraction + fuzzy-match pipeline already runs on every fetch. A watchlist is just a denormalised query on the same data, with a notification stub on top. Critically, it covers the *most painful* failure mode of any gig app: "I missed Skee Mask play London because I wasn't checking that week."
**Sketch:** On any artist page, a "Watch" toggle (mirrors the saved-events star pattern). New `/watchlist` page lists upcoming matches across all watched artists, grouped by artist. Hooks into the weekly digest (below) so it stays passive.
**Build cost:** Small-to-medium. `UserArtistWatch` table + a query on event fetch + digest line.
**10x or 1.5x:** **10x.** This is the single feature most likely to make someone say "wonderland just saved me."

### Venue Radar
A lighter cousin of the already-logged Venue Affinity idea: subscribe to a *specific* venue and get its upcoming bookings ranked for you.
**Why it works for wonderland:** Venue Affinity (logged) is *derived* taste ("which venues suit me"). Venue Radar is *declared* loyalty ("I always go to Phonox / about blank / Cafe OTO regardless"). Both are valuable; they're different products. Declared loyalty is also the cheaper of the two to ship and probably more emotionally accurate — gig-goers have venues they're *in love with* that don't yet score well in their data.
**Sketch:** Star toggle on a venue name anywhere it appears. `/venues/{slug}` becomes a per-user ranked list. Feed into digest.
**Build cost:** Small. `UserVenueWatch` + a venue detail route.
**10x or 1.5x:** **1.5x** standalone; **10x** in combination with the digest.

## 2. Crew mode (4 friends on the app)

### Crew Score on every event
Alongside your personal score, show an aggregate "Crew" score and a row of friend avatars whose libraries match.
**Why it works for wonderland:** the existing per-user `Match` data trivially aggregates. Friction is purely a friend-graph concept — and for a closed group, that graph is just an admin-defined list of user IDs, not a friend-request UX.
**Sketch:** On `/events`, an extra column (or a discreet avatar cluster under the title): "You: 82 · Crew: 71 (JM, AK, RS)". Click the cluster to see per-person breakdown. Add a `Crew` filter to the existing dropdown — events where the crew average clears a threshold.
**Build cost:** Small. Reuses `Match`; needs a `Crew` (just a hardcoded list to start) + a view query.

### "Who's saved this?" peek
On any event detail page, show which crew members have saved it.
**Why it works for wonderland:** `UserEvent` already exists, currently private — opting into crew visibility is one boolean. This is the *one* social signal that actually changes plans ("oh Anna's going, I'll book"). It's also the lowest-cost way to demote pure-private mode without opening the full social can.
**Sketch:** Small line under the event title: "Saved by Anna, Rich." Toggle in settings: "Let crew see my saves." Default off; people opt in.
**Build cost:** Small. Visibility flag on `UserEvent` + a join query.

### Crew digest
The weekly digest (next bucket) gets a "Crew picks this week" section: top events by crew score, plus "Anna saved 3 things you haven't seen yet."
**Build cost:** Small once the digest exists.
**10x or 1.5x:** Crew Score and Who's-Saved together are a **10x** — they're the difference between wonderland being a personal tool and being *the* place the group makes plans. The digest crew section is a **1.5x** add-on.

## 3. Outbound integrations & lifecycle

### Weekly digest email
Friday morning: top 5 events scored for you, anything new on your tour watchlist, top crew picks, anything fresh at your subscribed venues.
**Why it works for wonderland:** every existing feature compounds in this one surface. It also fixes the app's biggest weakness — it only helps you when you remember to open it. For a small group, you can ship this as a cron + Postmark/Resend without building any preferences UI v1.
**Sketch:** Cron Friday 09:00. One template, sections only render if non-empty. Footer: "Open in wonderland" deep links to the saved-event detail pages.
**Build cost:** Medium (templating + email infra), but enormous payoff per build-hour.
**10x or 1.5x:** **10x.** This is the single most underrated idea in this brief.

### "Artists I'm seeing soon" auto-playlist
A Spotify playlist that auto-populates with top tracks from artists on your *saved* upcoming events, refreshed weekly. Drops artists once their event passes.
**Why it works for wonderland:** you already have the Spotify OAuth token, the saved events, and the artist links. This closes the loop between *discovery* (wonderland) and *listening* (Spotify) in the most natural possible way — the exact reason people booked the gig in the first place.
**Sketch:** Opt-in toggle in settings. Cron writes to one playlist per user. No UI beyond the toggle.
**Build cost:** Small-to-medium. One Spotify API call pattern you've already written.
**10x or 1.5x:** **10x** for anyone who DJs or makes playlists for car journeys; **1.5x** for everyone else. Net 10x because that's most of the friend group.

## 4. Reflective / journaling

### Year in Wonderland
End-of-year page: gigs saved, gigs attended (if you ship "I was there"), top artists you saw, the artist you saw earliest before they blew up (measurable via Spotify monthly listener growth between save-date and now), best month, longest gap.
**Why it works for wonderland:** the historical data accrues for free, and "I saw them before they got big" is the single most emotionally resonant flex a gig-goer has. Wonderland is uniquely positioned because it *knows what month you saved them* — Songkick et al. don't.
**Sketch:** `/year/2026`. Single scrollable page, screenshot-friendly. Drop in mid-December.
**Build cost:** Medium (one-off design polish matters here). Ship it in late November so it actually lands.
**10x or 1.5x:** **10x** for friend-group affection in December; **0x** the rest of the year. Worth it.

## What I'd build, in order

1. **Weekly digest** (unlocks half the other ideas)
2. **Tour-following / artist watchlist** (highest individual utility)
3. **Crew score + who's-saved** (turns wonderland into the group's planning surface)
4. **Travel Mode** (cheap, huge for the Berlin contingent)
5. **Auto-playlist** (delightful, low cost)
6. **Year in Wonderland** (ship in late Nov)

Everything else either already lives in `docs/ideas/` or is a 1.5x dressed up as a 10x. Don't pad the roadmap.

</details>

<details>
<summary><strong>Appendix C — UX audit + unshipped-ideas inventory</strong></summary>

## Part A — Friction & polish audit

### Onboarding (`/login` → `/import/progress` → `/choose-profile` → `/artists`)

- **Landing on `/artists` after onboarding is anticlimactic.** A new user just imported their library and picked a profile — they want to see *gigs*, not a 400-row spreadsheet of artists they already know. Redirect to `/events?view=mine`. The artist list is plumbing; events are the product. **trivial**
- **`/choose-profile` undersells what's happening.** "Dance & Electronic (default)" with no explanation of consequences. Add a one-line preview ("we'll rank house, techno, garage, etc. as high"). Also: "No preference" sends people into a barren `/artists` with no green scores — worth a warning. **small**
- **Genre backfill blocks the felt-completeness of import.** The toast says "Syncing..." for minutes (per the `livelier-sync-toasts` idea — MusicBrainz throttle is 1.1s/artist). On a 400-artist library that's *eight minutes* of dead air. Make import "done" the moment Spotify finishes and let genres trickle in — already flagged but unshipped. **medium**

### Returning user discovery (`/events`)

- **No "fresh signal" on the page.** A user opening `/events` on a Tuesday has no idea whether anything has changed since Sunday. No "X new events this week" badge, no "last fetched" stamp, no "3 new matches in your saved artists' future gigs." This is the single biggest missed opportunity — the whole app's value is "is there something new to go to?" and the page answers with a static-looking list. **medium**
- **Score sort + Saved view is broken UX.** Saved view defaults to date-asc (good), but if a user clicks Score, unmatched-but-saved events (score 0, shown as "—") sink to the bottom — the exact gigs they care most about (deliberately saved despite no match). Either suppress Score sort on Saved view, or treat `—` as "user-curated, rank above 0." **small**
- **"Tonight" is misleading at 9pm.** The button sets `date_from=today`, but most 9pm-clicked events have already started. No "starts at" data, but at minimum rename it "Today" — "Tonight" implies "still gettable-to." **trivial**
- **Quick-date buttons are desktop-only as a second row, mobile-only inside a dropdown.** On desktop you can't see which preset is active after a page reload (no server-side `active` class). The `.active` toggle is JS-only and ephemeral. **small**

### Event detail (`/event/{id}`)

- **The Spotify embed grid is the page's worst real estate.** Six 152px embeds × 300px wide = a wall of green iframes between the lineup and similar events. For a 10-artist lineup this is half a screen. Collapse behind a "Listen ▸" disclosure, or render only top-3-matched embeds with "more". **medium**
- **Save button placement is fine, but feedback is mute.** Tapping ☆ Save swaps to ★ Saved — no toast, no "see your saved list →" prompt. First-time savers won't know there's a Saved view in the dropdown on `/events`. Add a one-time inline hint after first save. **small**
- **Tickets section silently swallows missing prices.** A button with no price reads identically to one with price — but the user's actual question is "how much?" Add "Price unknown" greying if `src.price` is null, or sort priced sources first. **trivial**

### Artist detail (`/artist/{id}`)

- **352px Spotify iframe at the bottom is huge and lazy-loaded below the fold.** Drop to 152px compact embed, matching event detail — frees a screen-height of scroll. **trivial**
- **"Back to artists" is a dead-end if you came from an event.** Spec acknowledges this (`product-improvements.md`). Carry `?from=event/123` or use `document.referrer`. **trivial**
- **Manual score modal copies the auto-score as a default but doesn't explain the scale.** "Set score" → number from 0-100 with no anchor. The dashed divider on `/artists` says "below 30: probably not going to dance" — repeat that hint in the modal. **trivial**

### Library management (`/artists`, `/genres`)

- **Genre H/M/L clicks have no confirmation that they did anything.** Row swaps inline (good) but the global artist re-score that happens server-side is invisible. The `product-improvements.md` toast idea ("12 artist scores updated") is correct and cheap. **small**
- **`/genres` "Clear all classifications" is a button right next to category filters — terrifyingly easy to misclick on mobile.** Move out of the filter row, or require typing a confirm. **small**

## Part B — Unshipped ideas inventory

- **Similar Vibes Discovery** — co-occurrence graph from lineup history to surface unknown DJs who play with your favourites. **high-leverage** — the actual north-star differentiator; nothing else recommends gigs this way.
- **Manual Artist Entry** — add artists not in Spotify (Aidan Doherty case). **high-leverage** — directly fixes a known matching gap for power users; trivial schema.
- **Public Playlist Artist Import** — import label/editorial playlists you don't own. **nice-to-have** — large signal, but auth/scraping uncertainty makes it a multi-day spike.
- **Genre Lookup Caching** — stop re-hitting MusicBrainz for known-empty artists. **high-leverage** — directly causes the import sluggishness from Part A; ship with toasts work.
- **Group/Party Scoring** — combine N users' scores into a group event ranking. **nice-to-have** — viral on paper, but social coordination is heavy and the friend group is tiny.
- **Genre Profile Templates + Admin UI** — multiple onboarding profiles + admin classification UI. **probably skip** — five profiles already exist hardcoded; admin UI is for a problem no one has yet.
- **Expand City List** — Manchester, Bristol, Amsterdam, Paris. **nice-to-have** — purely config; ship when a friend asks.
- **Product Improvements (omnibus)** — see Part A; most items are already actioned mentally. **high-leverage individually.** Note: the "Interested/Going flags" entry is explicitly **superseded** by the saved-events plan (annotated in the file).
- **Livelier sync toasts** — animated ellipsis + step text. **nice-to-have** — the *real* fix is the genre cache (above); toasts paper over symptom.
- **SQLite concurrency hardening** — WAL + busy_timeout + non-destructive match rebuild. **high-leverage** — infrastructure; the `run_matching` delete-all is a latent footgun the saved-events feature will expose more (saves during fetch → 500).

**Overlap flag:** Per-event "interested/going" and "past event history / I was there" both partially overlap the saved-events feature — the `UserEvent.status` column was deliberately left nullable to absorb these without migration.

## Part C — Quick-wins shortlist (ship next week)

1. **Redirect post-onboarding to `/events?view=mine`** — fixes "so what?" landing; one-line change.
2. **Shrink the artist-detail Spotify embed to 152px** — recovers half a screen; one-number change.
3. **"X new events since your last visit" badge on `/events`** — answers the only question users actually have on a Tuesday night.
4. **Toast after H/M/L classification ("12 artist scores updated")** — closes the feedback loop on the most-used genres interaction.
5. **Collapse the event-detail Spotify embed grid behind a "Listen ▸" disclosure** — declutters the page that matters most for the "should I go?" decision.

</details>

<details>
<summary><strong>Appendix D — Matching engine & data quality audit</strong></summary>

## 1. Match quality

The core matcher (`app/matching.py`) is a hand-rolled normalise + `fuzz.ratio` loop. It works for clean RA `event.artists[]` data but is brittle on messy lineup strings. Specific failure modes:

- **"presents" handling is destructive and wrong-way** (`matching.py:86-89`): `split("presents")[0]` keeps "Anyma" but throws away "ÆDEN" — for "Hessle Audio presents Pearson Sound, Pangaea, Ben UFO" you keep "hessle audio" (a label, not the artist you follow). The split direction should usually be reversed (keep what comes *after* "presents"), and you should emit *both* sides as candidates.
- **No alias map.** "Daniel Avery" vs "DJ Daniel Avery" works because of the `^dj\s+` prefix strip (`matching.py:37`), but "Four Tet" vs "Kieran Hebden", "Burial" vs "William Bevan", "Bicep" listed as "Bicep (Live)" already works but "Bicep Live AV Show" doesn't. There's no source of truth for aliases.
- **Accented chars die.** `normalise_name` doesn't NFKD-fold (`matching.py:40`). "Bjork" vs "Björk" gets fuzz-ratio'd instead of matched exactly. "ÆDEN", "Rødhåd", "Møn" all suffer. One-liner fix with `unicodedata.normalize`.
- **B2B parsing is shallow.** `parse_lineup` (`matching.py:74`) handles "X b2b Y" but not "X b2b Y b2b Z" cleanly (greedy split works, but "X b2b2b Y" or "X vs Y" / "X & Y (live)" / "X meets Y" don't). Add `\bvs\b`, `\bmeets\b`, and the unicode B2B variants.
- **Fuzzy is O(artists × lineup_names)** and uses `fuzz.ratio` only (`matching.py:159`). `fuzz.ratio` punishes "Anyma" vs "Anyma (live AV)" even after suffix strip if any junk survives. Use `token_set_ratio` for multi-word and add a blocking step (first 2 chars, or trigram inverted index) — at thousands of artists × tens of thousands of lineup names this is also a perf gap.
- **Edition numbers / stage names not stripped:** "Anyma presents ÆDEN", "Keinemusik [Live]", "Boiler Room x Innervisions" — add a denylist of promoter/series tokens (boiler room, keinemusik, innervisions, hessle audio, …) treated as venue/promoter, not artist.

**Step-change fix:** seed an alias table from MusicBrainz (`artist-credit` + `aliases` fields you already touch in `spotify.py:325`) and persist it. That single change probably recovers 5–10% of missed matches and makes the rest of the pipeline cheaper.

## 2. Scoring

The math in `scoring.py` is *additive caps × averaged-genre multiplier*, and it's defensible as a v1 but has issues:

- **Genre multiplier averages classified genres only** (`scoring.py:74-84`). For an artist tagged `["techno", "ambient", "experimental"]` where only "techno" is high and the other two are "unclassified", the score = 1.0 (just techno). For an artist tagged `["techno", "pop"]` where pop is "low" (0.1), the score = 0.55. Same techno-ness, wildly different outcome. **Use max() not mean()**, or a weighted mean by tag count (you already have `count` from MusicBrainz/Last.fm — and you discard it at `spotify.py:333` and `:470`).
- **No recency decay.** `intentional_plays` from recently played (50-item window) treats a one-off skip the same as a deep listen. `top_artist` short_term already captures recency — but saved_tracks weight (`per: 7, cap: 35`) is identical whether you saved them in 2018 or last week. Spotify gives `added_at`; use it.
- **"Save rate" is missing** — saved_tracks is *count*, not *rate*. An artist with 200 tracks of which you saved 3 looks the same as one with 3 tracks of which you saved 3. The latter is a much stronger signal. Compute `saved / unique_songs_in_library` and reward density.
- **"Followed but cold" isn't penalised.** `followed: 30 pts` is a flat hit — but you can follow an artist once and never listen. Cross-check followed against listening signals; downgrade orphan follows.

**Single biggest scoring improvement:** switch genre_multiplier from mean to **max-of-classified** (one line in `scoring.py:84`). The current mean-dilution is silently killing scores for cross-genre artists, which is most artists worth seeing live.

## 3. Event data quality

What this pipeline misses:

- **Berlin is severely undercovered.** RA + Ticketmaster + Eventbrite only (`cities.py:25`). Berlin's actual scene runs on `restklub.de`, club Telegram channels, About Blank/Sameheads/Wilde Renate direct websites, and Bandcamp event pages. The big aggregators have <30% of the actual underground calendar.
- **Eventbrite scraper gives zero lineup data** (`eventbrite.py:161-162`): `lineup_parsed = [title]` — meaning matching is just title substring fuzzy. For any multi-artist Eventbrite night, you're matching against junk like "Saturday Sessions at Phonox". Either parse the description (you fetch it via `expand`? actually you don't — you can `expand=ticket_classes,description`) or LLM-extract artists from `description.text`.
- **Festivals listed as single events with no lineup.** A "Field Day 2026" entry on Skiddle or DICE comes through with `lineup=[]` and never matches anything despite featuring 30 of your artists. Special-case events with `lineup_parsed=[]` + `festival|fest|weekender` keywords: scrape the dedicated festival page.
- **DICE filter is too narrow despite the recent widening.** Recent commit `1d6e94f` widened it, but DICE still only shows `cities=london` — there's no second-pass scrape of suburb venues (Cause, FOLD, Drumsheds are sometimes coded as separate cities).

**Dedup edge cases:**
- `_dedupe_key` (`events.py:48-54`) uses venue+date+city only. **Same venue can run two events same night** (Phonox basement vs main, Corsica Studios Room 1 vs 2) — they merge incorrectly and lineups blend, polluting matches.
- **No date-fuzzy merge across sources.** RA lists a Saturday-night event as Saturday; Skiddle lists the same event as Sunday 02:00 (set start time). They dedupe as separate events. Compare within ±6 hours when venue matches.
- **No title-similarity dedup as fallback** when venue names differ slightly between sources ("Phonox" vs "Phonox London", "FOLD" vs "FOLD London").

**Top adds:** (1) `restklub.de` / Bandcamp event RSS for Berlin; (2) NTS Live calendar + Outernet for London; (3) festival-page recurse when lineup is empty; (4) parse Eventbrite `description.text` properly. The festival fix alone probably surfaces dozens of high-value events per user per year.

## 4. Architecture & techniques

The pipeline is currently: scrape → string-normalise → fuzz.ratio. It's a 2010-era IR pipeline. The two highest-leverage upgrades are (a) embeddings-based artist resolution and (b) the co-occurrence graph from `docs/ideas/2026-03-27-similar-vibes-discovery.md`. They compound.

**Pick: artist embeddings + ANN index for resolution.**

The "Resolve Lineup Artists" step (`spotify.py:670-785`) currently runs Spotify's search API for each unresolved name and accepts results above `fuzz.ratio >= 75` (`spotify.py:745`). This is rate-limited (the code literally just gives up at HTTP 429, `:768`), serial, and uses Spotify's opaque text search as ground truth — which works fine for "Four Tet" but fails for "Pearson Sound" vs "Ramadanman" (same person), or for lineup spellings Spotify itself doesn't index.

Replace this with: embed every Spotify artist (name + top genres + maybe a few track titles) into a vector store at import time. At resolve-time, embed the unresolved lineup string and ANN-search. This:
- handles aliases without an explicit alias table (semantic neighbours of "Ramadanman" include "Pearson Sound");
- enables the *Similar Vibes Discovery* tab almost for free (cosine between user's top artists and event lineups);
- enables "find events similar to ones I love" by averaging event-vector = mean of lineup vectors, then ANN searching;
- decouples from Spotify search rate limits.

Concretely: `sentence-transformers/all-MiniLM-L6-v2` or OpenAI text-embedding-3-small, SQLite-vec extension (you're already on SQLite, no infra change), ~5MB index for tens of thousands of artists. The co-occurrence graph from the ideas doc then becomes a secondary signal *on top* of embeddings rather than a parallel system.

LLM extraction for Eventbrite/festival descriptions is the obvious complement but is incremental, not step-change. Embeddings are the step-change because they fix matching, scoring (genre similarity), and discovery in one move.

</details>

---

## Next steps

- **Cherry-pick: ship Bucket A as one PR** — low-stakes validation of the "1-day quick wins" thesis
- **Pick a single workstream and brainstorm/plan it** — Trip mode and Crew mode are the most attractive 10x bets
- **Triage pass: convert this synthesis into individual `docs/ideas/` files** so the inventory is durable and pickable any time
