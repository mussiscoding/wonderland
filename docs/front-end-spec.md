# Front-End Spec

Describes the desired user interactions and page responses across all pages. Implementation-agnostic — this should read the same whether we're using HTMX, React, or anything else.

---

## Global

### Layout
- **Desktop**: horizontal nav bar with **Artists**, **Events**, **Genres**, **Admin** links. User area right-aligned: display name + "Switch" + "Log out" when logged in, or "Sign in" link when not (suppressed on `/login` itself)
- **Mobile** (<=600px): hamburger button (top-left, fixed). Opens a left-side overlay panel (~70% width) with nav links and user area at the bottom. Tapping outside closes it.
- Favicon: disco ball emoji (🪩)
- Dark theme throughout

### Auth states
- **Not logged in**: every gated page (`/artists`, `/events`, `/genres`, `/admin*`, `/notifications`, import + progress endpoints) redirects to `/login`. HTMX requests receive an `HX-Redirect` header + 204 instead of a redirect body.
- **Logged in, no Spotify linked**: every gated page redirects to `/setup/spotify` until the user pastes valid credentials and completes OAuth.
- **Fully logged in**: all pages show data scoped to the user's account.

### Sign-in flow
- `/login` — email input form. Submitting POSTs to `/login`, which always renders the "Check your email" page regardless of whether the email is known (unless SMTP send fails, in which case the form re-renders with an error banner).
- `/login/confirm?token=…` — clicking the magic link atomically consumes the token (single-use, 15-minute expiry), creates the user if they're new, sets a 30-day rolling session cookie, and redirects to `/setup/spotify` (if no Spotify linked yet) or `/artists`.
- Invalid, expired, or already-consumed tokens render a generic "Link expired or already used" page with a request-new-link link.
- Sign-out clears the session and returns to `/login`.

### Spotify setup / settings (`/setup/spotify`)
- Text-only walkthrough for creating a Spotify dev app: dashboard link → create app → paste the exact redirect URI (rendered dynamically from `settings.spotify_redirect_uri`) → copy Client ID + Secret → paste into the form below.
- Also acts as the settings page: if the user is already linked, it shows their current display name and lets them re-enter credentials to switch or rotate.
- Errors from Spotify (invalid credentials, wrong redirect URI, state mismatch) surface at the top of the page verbatim.

### Genre tags (shared component)
- Appear on Artists, Artist Detail, Genre Detail, and Events pages
- Pill-shaped tags showing genre name, colour-coded by user's classification: magenta (high), coral (medium), grey (low/unclassified)
- Clickable — link to `/genre/{name}` detail page
- Visually identical whether clickable or not (no underline, no link colour)
- When many genres: show all that fit in 2 rows, overflow hidden (height computed dynamically from actual tag size)

### Score display (shared component)
- Bold number, colour-coded: magenta (50+), coral (30-49), grey (<30)

---

## Artists (`/artists`)

### Empty states
- No user logged in: "Connect Spotify to get started" + connect button
- Logged in, no artists, no import running: "No artists imported yet" + Import button
- Logged in, no artists, import running: "Importing artists..." + polling progress bar (auto-refreshes to the artist list on completion) — no Import button

### Controls
- **Search box**: filters artists by name. Results update live after 300ms pause in typing, no submit needed. URL updates to reflect current filters.
- **Re-import button**: triggers background Spotify re-import. Shows inline progress indicator that polls every 1s until complete.

### Table
- Columns: select checkbox, Score, Artist, Genres
- **Score**: clickable — opens a modal to set a manual score (0–100). Shows "manual" label when overridden, "excluded" when excluded.
- **Score header**: clickable, toggles between descending (default, ▼) and ascending (▲)
- **Artist header**: clickable, toggles between A-Z (▲) and Z-A (▼)
- **Score divider**: when sorted by score descending, a dashed line appears between score 30 and below with text "below this line: probably not going to dance to these"
- **Artist name**: clickable, links to artist detail page
- **Genre tags**: shared component (see above)
- **Excluded artists**: hidden by default. The count line reads "N artists · M excluded (show)"; "show" adds `?show_excluded=1` (kept across sort links and search), where excluded rows are dimmed and the line offers "hide excluded".
- **Bulk exclude**: ticking row checkboxes (or the header checkbox for every visible row) shows a sticky bar at the bottom: "N selected · Exclude · Clear", plus "Include" when showing excluded. Actions post to `/artists/exclude` and re-render the list in place via htmx. Excluding only sets the flag: manual scores are untouched, and including again restores the artist as it was.

### Import progress
- When import is running, an inline progress indicator appears next to the Re-import button
- Polls for updates every 1 second
- Disappears when import completes

---

## Artist Detail (`/artist/{id}`)

### Navigation
- "← Back to artists" link at top

### Content (top to bottom)
1. Single-row table with: Score, Artist name, Genre tags, Signals (same format as artist list). Score shows "manual"/"excluded" labels when applicable.
2. **Manual score controls**: "Score manually" button (opens modal) + "Exclude artist" checkbox (auto-submits to `/artist/{id}/exclude`; setting a score and excluding are independent). "Clear manual score" available in modal when a manual score is set.
3. **Upcoming events section**: table of future events where this artist has a match (past events are hidden). Columns: Date, Event, Venue, City, Price, Links. Sorted by date ascending. Shows "No upcoming events found for this artist." if none. Rows for events the user has saved render with a left-edge magenta stripe on the date cell (see Events page for details).
4. Embedded Spotify artist player widget (iframe) + link to open in Spotify

---

## Events (`/events`)

### Controls
- **Search box**: filters events by title, venue, or artist name. Results update live after 300ms pause in typing. URL updates.
- **City picker**: checkbox dropdown to filter by one or more cities (London / Berlin / Edinburgh / Glasgow), plus an "All cities" button. Ticking none or every city means all. Label shows the city names (up to two) or "N cities". Updates live via htmx; closes on outside click. Default is London. URL param: `?city=london,glasgow` (comma-separated keys) or `?city=all`.
- **Date range**: two native date inputs (from/to) that filter events by date. Part of the main form — updates live via htmx like search.
- **Quick date buttons**: "Tonight", "This weekend", "This week", "This month", "All dates" — clicking one sets the date range inputs and triggers the filter. Pure client-side JS, no separate server logic.
- **View dropdown**: filters the list to one of three views — `My artists` (default; only events with matched artists), `Saved` (only events the user has saved via the star on `/event/{id}`), or `All events`. Part of the main form — updates live via htmx. URL param: `?view=mine|saved|all`. Legacy `?show_all=1` URLs still work and alias to `view=all`.
- **Default sort**: `Saved` view defaults to date ascending (chronological shortlist). Other views default to score descending.

### Table
- Columns: Score, Date, Event, Venue, Lineup
- **Score**: event relevance score (sum of matched artist contributions). Colour-coded like artist scores. Hover tooltip shows breakdown of which artists contribute how many points. Sortable (▼/▲).
- **Date header**: clickable, toggles between ascending (earliest first, ▲) and descending (▼)
- **Date**: formatted as "Mon 01/06"
- **Event title**: clickable, links to `/event/{id}` detail page
- **Lineup**: all artists as pills — matched artists highlighted in magenta (sorted first), others in grey. Capped at 6 with "+N" overflow. Matched artist pills link to `/artist/{id}`.
- **Saved-event indicator**: rows for events the user has saved render with a left-edge magenta stripe on the score cell (the row's first column). No extra column is added; the marker uses the row's existing vertical space via an inset box-shadow so it never shifts layout. Rows also carry `aria-label="Saved event"` for screen readers.

Source links live on the `/event/{id}` detail page, reached via the event title.

### Empty state
- **No matched events** (`view=mine`): suggests showing all events or fetching new ones. While the post-import matching run is going for this user, says "Your events are filling in" instead.
- **No events at all** (`view=all`): prompts to fetch events from the Admin page.
- **No saved events yet** (`view=saved`, no saves anywhere): prompts to open an event and tap the star.
- **All your saved events have passed** (`view=saved`, saves exist but all in the past): links back to upcoming-event discovery.
- **No saved events match these filters** (`view=saved`, saves exist and upcoming but excluded by current city/date/search): offers a "Clear filters" link.

---

## Event Detail (`/event/{id}`)

### Navigation
- "← Back to events" link at top

### Header
- Event title, date (full format: "Friday 05 June 2026"), venue name, city

### Save
- A single Save / Saved toggle button sits between the header and the Tickets section.
- Unsaved state: outlined `☆ Save` button. Saved state: filled magenta `★ Saved` button.
- Clicking toggles state via htmx (POST to `/event/{id}/save` or `/event/{id}/unsave`); only the button itself swaps — no page reload. The button is disabled mid-request to prevent double-submission.
- Carries `aria-pressed` + a label that switches between "Save event" and "Saved — click to remove".
- Saving is strictly private and per-user. Logged-out users never see the button (the page redirects to login). If the session expires mid-session, the route returns `HX-Redirect: /login` so the browser navigates rather than leaving the button in a half-toggled state.

### Tickets
- Buttons for each source (Resident Advisor, Dice, Skiddle, etc.) linking to the event page
- Each button shows the price from that source if available

### Lineup
- Full lineup as pills — matched artists in magenta (linked to artist detail), unmatched in grey
- Sorted: matched artists first, then resolved (have Spotify ID but not in user's library), then unresolved
- Resolved artists come from the admin "Resolve Lineup Artists" step which searches Spotify for lineup names

### Your score breakdown
- Headed "Your score breakdown" — personalised to the current user
- Columnar breakdown showing each matched artist's contribution to the event score
- Artist names link to their detail pages
- Total line shows colour-coded "your event score" label

### Listen
- Spotify embed players for all resolved artists (matched + resolved via Spotify search), compact 152px height
- Displayed in a flex-wrap grid (300px per embed)
- Only shown for artists with a known Spotify ID; unresolved lineup names are skipped

### Similar events
- Table of other events sharing matched artists with this event
- Columns: Date, Event (linked), Venue, Shared artists (as magenta pills)
- Requires 2+ shared artists (or 1 if the event has ≤2 matched artists)
- Limited to future events, sorted by shared count descending, max 10
- Rows for events the user has saved render with the same left-edge magenta stripe as the Events list.

---

## Genres (`/genres`)

Genre data is per-user — each user has their own genre classifications via `UserGenreClassification`. Artist counts are scoped to the user's library.

### Empty state
- No genres yet (user hasn't imported): "No genres yet" message with link to Artists page to import

### Controls
- **Search box**: filters genres by name. Results update live after 300ms pause in typing. URL updates.
- **Category dropdown**: filters by classification (All, Unclassified, High, Medium, Low). Triggers filter on change.
- **Clear all classifications button**: sets all genre classifications to unclassified. Requires confirmation dialog. Positioned right-aligned in controls bar.

### Table
- Columns: Genre, Artists, Category, Rating
- **Genre name**: clickable, links to genre detail page
- **Artists header**: clickable, toggles sort by artist count (descending ▼ → ascending ▲ → default)
- **Artists column**: count of user's artists with this genre
- **Category column**: shows classification as a coloured tag (magenta for high, coral for medium, grey for low/unclassified)
- **Rating column**: three small buttons (H, M, L) for classifying genre as High, Medium, or Low
  - Active classification is highlighted (magenta for H, coral for M, grey for L)
  - Clicking a button immediately reclassifies the genre for this user only, updates just that row inline (no full page reload), and triggers a rescore of the user's artists

---

## Genre Detail (`/genre/{name}`)

### Navigation
- "← Back to genres" link at top

### Header
- Genre name with classification badge (coloured tag showing user's classification: high/medium/low/unclassified)
- **Classification badge is clickable** — shows an H/M/L popup to reclassify the genre inline. Triggers rescore and page reload on selection.
- Artist count (scoped to user's library)

### Table
- Columns: Score, Artist, Genres
- Sorted by score descending
- Only shows artists in the user's library
- **Artist name**: clickable, links to artist detail page
- **Genre tags**: shared component

---

## Admin (`/admin`)

### Content
- **Fetch Events**: city selector (each city / All cities) + Fetch button. Triggers background event fetch from sources that support the selected city. Redirects to progress page. Progress messages include city name.

---

## Event Fetch Progress (`/admin/fetch/progress`)

- Full-page progress display during event fetching
- Shows current step (which source is being fetched)
- Progress bar with count (e.g. "42 / 100")
- Auto-polls every 1 second for updates
- Auto-redirects to events page when complete

### Sync notification toasts
- A unified bottom-right toast stack surfaces background sync state, driven by server-side per-user progress (not the browser).
- **Artists (all logged-in users)** — Spotify library sync: shows "Syncing your Spotify…" while running, then "Synced N artists — you match M upcoming events" on completion (M = upcoming matched-events count for that user). If the post-import matching run starts, this toast is skipped in favour of the matching one.
- **Matching (all logged-in users)** — after an import, if no other matching/nightly run holds the fetch lock, events are re-matched straight away: "Finding events for your artists…" while running, then "You match N upcoming events. We're still looking up genres…". Genre lookup for that user's artists carries on silently afterwards, then their artists are rescored. If the lock is held, nothing extra runs and the library is picked up by the nightly run.
- **Events (admin only)** — event fetch: shows "Fetching events…" while running, then "Events fetch complete — X new, Y updated, Z unchanged" (new = first-seen, updated = existing events whose lineup gained artists, unchanged = re-seen with no change).
- **Failures** show a dismissible error toast ("Library sync failed…" / "Event fetch failed…" / "Couldn't match your events yet…") rather than the running toast silently vanishing.
- Running toasts have no close button (auto-replaced on completion); completion and error toasts persist until manually dismissed via × and never auto-dismiss.
- Toasts appear on whatever page the user is on when a sync finishes, and re-appear on navigation until dismissed. If both an artists sync and an events fetch are active, both stack.
- One poller serves the stack: it polls (every 2s) only while something is running and stops the moment everything is terminal — idle pages make zero requests. Non-admins never receive the events toast; logged-out users get nothing.

---

## Choose Profile (`/choose-profile`)

- Shown once after a new user's first import completes (before they have any `UserGenreClassification` rows)
- Nav bar is hidden during onboarding
- Heading: "What music are you into?"
- Subtitle explains this is just a starting point and genres can be changed later
- Radio list: Dance & Electronic (default), Jazz, Rock, Pop, Country, "No preference — I'll classify genres myself"
- Single "Continue" button submits the form
- POST seeds `UserGenreClassification` from the chosen template, rescores artists, then redirects to `/artists`
- Returning users (who already have genre classifications) are redirected straight to `/artists` if they visit this page

---

## Artist Import Progress (`/import/progress`)

- Full-page progress display during Spotify import
- Shows current step (which data source is being pulled)
- Progress bar with count
- Auto-polls every 1 second for updates
- New users (no genre classifications): auto-redirects to `/choose-profile` when complete
- Returning users: auto-redirects to `/artists` when complete
