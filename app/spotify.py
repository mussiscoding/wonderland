import logging
import time
from collections import defaultdict

import spotipy
from sqlmodel import Session, select

from spotipy.oauth2 import SpotifyClientCredentials

from app.config import settings
from app.matching import normalise_name
from app.models import Artist, Event, Match, UserArtist
from app.scoring import compute_auto_score

logger = logging.getLogger(__name__)

# Per-user import progress tracking: user_id -> progress dict
import_progress: dict[int, dict] = {}


def _get_progress(user_id: int) -> dict:
    """Get or create progress dict for a user."""
    if user_id not in import_progress:
        import_progress[user_id] = {
            "running": False,
            "step": "",
            "current": 0,
            "total": 0,
            "done": False,
            "acknowledged": True,
            "total_artists": 0,
            "matched_events": 0,
            "error": None,
        }
    return import_progress[user_id]


def import_all_artists(sp: spotipy.Spotify, session: Session, user_id: int) -> dict:
    """Import artists from all Spotify sources and compute auto-scores.

    Writes to the shared Artist catalog and per-user UserArtist records.
    Returns a summary dict with counts.
    """
    progress = _get_progress(user_id)
    progress.update(running=True, step="", current=0, total=0, done=False, error=None)

    # Collect signals per artist: spotify_id -> {name, signals}
    artist_data: dict[str, dict] = {}

    progress["step"] = "Fetching saved tracks..."
    logger.info("Fetching saved tracks...")
    _fetch_saved_tracks(sp, artist_data)

    progress["step"] = "Fetching playlist artists..."
    logger.info("Fetching playlist artists...")
    _fetch_playlist_artists(sp, artist_data)

    progress["step"] = "Fetching recently played..."
    logger.info("Fetching recently played...")
    _fetch_recently_played(sp, artist_data)

    progress["step"] = "Fetching top artists..."
    logger.info("Fetching top artists...")
    _fetch_top_artists(sp, artist_data)

    progress["step"] = "Fetching followed artists..."
    logger.info("Fetching followed artists...")
    _fetch_followed_artists(sp, artist_data)

    # Upsert shared Artist catalog (name, spotify_id)
    existing_by_sid = {
        a.spotify_id: a for a in session.exec(select(Artist)).all()
    }

    new_count = 0
    updated_count = 0

    for spotify_id, data in artist_data.items():
        existing = existing_by_sid.get(spotify_id)
        if existing:
            existing.name = data["name"]
            existing.name_normalised = normalise_name(data["name"])
            session.add(existing)
            updated_count += 1
        else:
            artist = Artist(
                spotify_id=spotify_id,
                name=data["name"],
                name_normalised=normalise_name(data["name"]),
            )
            session.add(artist)
            new_count += 1

    session.commit()

    # Reload to get IDs for newly inserted artists
    existing_by_sid = {
        a.spotify_id: a for a in session.exec(select(Artist)).all()
    }

    progress["step"] = "Scoring artists..."
    _upsert_user_artists(session, user_id, artist_data, existing_by_sid)

    progress.update(running=False, step="Done", done=True)

    summary = {
        "total_artists": len(artist_data),
        "new": new_count,
        "updated": updated_count,
    }
    logger.info(f"Import complete: {summary}")
    return summary


def _upsert_user_artists(
    session: Session,
    user_id: int,
    artist_data: dict,
    existing_by_sid: dict,
) -> None:
    """Create or update UserArtist records with current scores."""
    existing_ua = {
        ua.artist_id: ua for ua in session.exec(
            select(UserArtist).where(UserArtist.user_id == user_id)
        ).all()
    }

    for spotify_id, data in artist_data.items():
        artist = existing_by_sid.get(spotify_id)
        if not artist:
            continue
        auto_score = compute_auto_score(data["signals"])

        ua = existing_ua.get(artist.id)
        if ua:
            ua.source_signals = dict(data["signals"])
            ua.auto_score = auto_score
            session.add(ua)
        else:
            ua = UserArtist(
                user_id=user_id,
                artist_id=artist.id,
                source_signals=dict(data["signals"]),
                auto_score=auto_score,
            )
            session.add(ua)

    session.commit()


def _ensure_artist(artist_data: dict, spotify_id: str, name: str):
    """Ensure an artist entry exists in our collection dict."""
    if spotify_id not in artist_data:
        artist_data[spotify_id] = {"name": name, "signals": defaultdict(int)}


def _fetch_top_artists(sp: spotipy.Spotify, artist_data: dict):
    """Fetch top artists across all three time ranges."""
    for time_range in ["short_term", "medium_term", "long_term"]:
        try:
            results = sp.current_user_top_artists(limit=50, time_range=time_range)
            for item in results.get("items", []):
                _ensure_artist(artist_data, item["id"], item["name"])
                signals = artist_data[item["id"]]["signals"]
                if not isinstance(signals.get("top_artist"), list):
                    signals["top_artist"] = []
                if time_range not in signals["top_artist"]:
                    signals["top_artist"].append(time_range)
        except Exception as e:
            logger.warning(f"Failed to fetch top artists ({time_range}): {e}")


def _fetch_followed_artists(sp: spotipy.Spotify, artist_data: dict):
    """Fetch all followed artists (paginated)."""
    try:
        results = sp.current_user_followed_artists(limit=50)
        while results:
            artists = results.get("artists", {})
            for item in artists.get("items", []):
                _ensure_artist(artist_data, item["id"], item["name"])
                artist_data[item["id"]]["signals"]["followed"] = True

            if artists.get("next"):
                after = artists["cursors"]["after"]
                results = sp.current_user_followed_artists(limit=50, after=after)
            else:
                break
    except Exception as e:
        logger.warning(f"Failed to fetch followed artists: {e}")


def _fetch_saved_tracks(sp: spotipy.Spotify, artist_data: dict):
    """Fetch saved/hearted tracks and count per artist."""
    total_tracks = 0
    try:
        offset = 0
        while True:
            results = sp.current_user_saved_tracks(limit=50, offset=offset)
            items = results.get("items", [])
            if not items:
                break

            total_tracks += len(items)
            for item in items:
                track = item.get("track", {})
                for artist in track.get("artists", []):
                    _ensure_artist(artist_data, artist["id"], artist["name"])
                    artist_data[artist["id"]]["signals"]["saved_tracks"] += 1

            offset += len(items)
            if not results.get("next"):
                break
    except Exception as e:
        logger.warning(f"Failed to fetch saved tracks (at offset {offset}): {e}")
    logger.info(f"  Saved tracks: fetched {total_tracks} tracks")


def _fetch_playlist_artists(sp: spotipy.Spotify, artist_data: dict):
    """Fetch artists from user's own playlists and count playlist appearances."""
    try:
        user_id = sp.current_user()["id"]
        playlists = sp.current_user_playlists(limit=50)
        while playlists:
            for playlist in playlists.get("items", []):
                if playlist.get("owner", {}).get("id") != user_id:
                    continue
                _process_playlist(sp, playlist["id"], artist_data)

            if playlists.get("next"):
                playlists = sp.next(playlists)
            else:
                break
    except Exception as e:
        logger.warning(f"Failed to fetch playlists: {e}")

    # Convert collected track ID sets into unique_songs counts
    for data in artist_data.values():
        track_ids = data.pop("_playlist_track_ids", None)
        if track_ids:
            data["signals"]["unique_songs"] = len(track_ids)


def _process_playlist(sp: spotipy.Spotify, playlist_id: str, artist_data: dict):
    """Process a single playlist, extracting unique artists and track IDs."""
    seen_in_playlist: set[str] = set()
    try:
        results = sp.playlist_items(playlist_id, limit=100, additional_types=("track",))
        track_count = 0
        while results:
            for item in results.get("items", []):
                track = item.get("track") or item.get("item")
                if not track:
                    continue
                track_count += 1
                track_id = track.get("id")
                for artist in track.get("artists", []):
                    artist_id = artist["id"]
                    if artist_id is None:
                        continue
                    _ensure_artist(artist_data, artist_id, artist["name"])
                    # Count each playlist only once per artist
                    if artist_id not in seen_in_playlist:
                        artist_data[artist_id]["signals"]["playlist_appearances"] += 1
                        seen_in_playlist.add(artist_id)
                    # Track unique songs per artist
                    if track_id:
                        if "_playlist_track_ids" not in artist_data[artist_id]:
                            artist_data[artist_id]["_playlist_track_ids"] = set()
                        artist_data[artist_id]["_playlist_track_ids"].add(track_id)

            if results.get("next"):
                results = sp.next(results)
            else:
                break
        logger.info(f"    Playlist {playlist_id}: {track_count} tracks, {len(seen_in_playlist)} artists")
    except Exception as e:
        logger.warning(f"Failed to process playlist {playlist_id}: {e}")


def _fetch_recently_played(sp: spotipy.Spotify, artist_data: dict):
    """Fetch recently played tracks, noting intentional listening context."""
    try:
        results = sp.current_user_recently_played(limit=50)
        for item in results.get("items", []):
            track = item.get("track", {})
            context = item.get("context")

            # Check if this was intentional listening (artist or album context)
            is_intentional = False
            if context and context.get("type") in ("artist", "album"):
                is_intentional = True

            for artist in track.get("artists", []):
                _ensure_artist(artist_data, artist["id"], artist["name"])
                if is_intentional:
                    artist_data[artist["id"]]["signals"]["intentional_plays"] += 1
    except Exception as e:
        logger.warning(f"Failed to fetch recently played: {e}")


# ---------------------------------------------------------------------------
# Resolve lineup artists to Spotify IDs
# ---------------------------------------------------------------------------

# Progress tracking for resolve task
resolve_progress: dict = {
    "running": False, "step": "", "current": 0, "total": 0, "done": False,
}


def _get_client_credentials_sp() -> spotipy.Spotify:
    """Create a Spotify client using client credentials (no user token).

    Retries disabled — we handle rate limits ourselves by stopping early.
    """
    return spotipy.Spotify(
        auth_manager=SpotifyClientCredentials(
            client_id=settings.spotify_client_id,
            client_secret=settings.spotify_client_secret,
        ),
        retries=0,
    )


def resolve_lineup_artists(session: Session) -> dict:
    """Search Spotify for unresolved lineup artists on matched events.

    Only processes events that have at least one Match record (i.e. events
    relevant to at least one user). Skips names already in the Artist table.
    Returns a summary dict.
    """
    progress = resolve_progress
    progress.update(running=True, step="Finding unresolved lineup names...", current=0, total=0, done=False)

    # Find event IDs that have at least one match
    matched_event_ids = set(
        row for row in session.exec(select(Match.event_id).distinct()).all()
    )
    if not matched_event_ids:
        progress.update(running=False, step="No matched events", done=True)
        return {"resolved": 0, "already_known": 0, "not_found": 0}

    # Load those events
    events = session.exec(
        select(Event).where(Event.id.in_(matched_event_ids))
    ).all()

    # Collect all unique normalised lineup names
    all_names: dict[str, str] = {}  # norm -> original display name
    for event in events:
        for name in (event.lineup_parsed or []):
            norm = normalise_name(name)
            if norm and norm not in all_names:
                all_names[norm] = name

    # Query which of these names already have Artist rows
    all_norm_list = list(all_names.keys())
    known_norms: set[str] = set()
    # Batch query in chunks (SQLite has a variable limit)
    for i in range(0, len(all_norm_list), 500):
        batch = all_norm_list[i:i + 500]
        known_norms.update(
            row for row in session.exec(
                select(Artist.name_normalised).where(Artist.name_normalised.in_(batch))
            ).all()
        )

    # Filter to unresolved names
    unresolved = {
        norm: display for norm, display in all_names.items()
        if norm not in known_norms
    }

    already_known = len(all_names) - len(unresolved)
    if not unresolved:
        progress.update(running=False, step="All lineup artists already resolved", done=True)
        return {"resolved": 0, "already_known": already_known, "not_found": 0}

    logger.info(f"Resolving {len(unresolved)} lineup artists via Spotify search...")
    progress.update(step="Searching Spotify...", current=0, total=len(unresolved))

    from rapidfuzz import fuzz

    sp = _get_client_credentials_sp()
    known_spotify_ids = set(
        row for row in session.exec(select(Artist.spotify_id)).all()
    )
    resolved = 0
    not_found = 0

    for i, (norm, display_name) in enumerate(unresolved.items()):
        progress["current"] = i + 1
        try:
            results = sp.search(q=display_name, type="artist", limit=1)
            items = results.get("artists", {}).get("items", [])
            if items:
                found = items[0]
                found_norm = normalise_name(found["name"])
                # Only accept if the Spotify result is a reasonable match
                if fuzz.ratio(norm, found_norm) >= 75:
                    if found["id"] not in known_spotify_ids:
                        artist = Artist(
                            spotify_id=found["id"],
                            name=found["name"],
                            name_normalised=found_norm,
                        )
                        session.add(artist)
                        known_spotify_ids.add(found["id"])
                        resolved += 1
                    else:
                        already_known += 1
                else:
                    not_found += 1
            else:
                not_found += 1

            # Batch commit every 50
            if (i + 1) % 50 == 0:
                session.commit()

            time.sleep(0.5)
        except spotipy.exceptions.SpotifyException as e:
            if e.http_status == 429:
                logger.warning(f"Spotify rate limit hit after {resolved} resolved. Stopping early.")
                progress["step"] = f"Rate limited — resolved {resolved} so far"
                break
            logger.warning(f"Spotify search failed for '{display_name}': {e}")
            not_found += 1
            time.sleep(1)
        except Exception as e:
            logger.warning(f"Spotify search failed for '{display_name}': {e}")
            not_found += 1
            time.sleep(1)

    session.commit()

    summary = {"resolved": resolved, "already_known": already_known, "not_found": not_found}
    logger.info(f"Lineup resolve complete: {summary}")
    progress.update(running=False, step="Done", done=True)
    return summary
