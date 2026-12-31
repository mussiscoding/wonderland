from sqlmodel import Session, select

from app.models import User, UserArtist

# Signal weights exposed for templates and scoring logic
SIGNAL_WEIGHTS = {
    "followed": {"points": 30},
    "saved_tracks": {"per": 7, "cap": 35},
    "intentional_plays": {"per": 5, "cap": 35},
    "playlist_appearances": {"per": 4, "cap": 28},
    "unique_songs": {"per": 2, "cap": 28},
    "top_artist": {
        "short_term": 20,
        "medium_term": 10,
        "long_term": 5,
        "cap": 35,
        "legacy_points": 10,
    },
}


def score_breakdown(source_signals: dict) -> dict:
    """Build a breakdown of score components for display.

    Returns {rows: [{pts, label}], score: int}.
    """
    w = SIGNAL_WEIGHTS
    rows = []

    if source_signals.get("followed"):
        rows.append({"pts": w["followed"]["points"], "label": "followed"})

    saved = source_signals.get("saved_tracks", 0)
    if saved:
        pts = min(saved * w["saved_tracks"]["per"], w["saved_tracks"]["cap"])
        rows.append({"pts": pts, "label": f"{saved} saved"})

    intentional = source_signals.get("intentional_plays", 0)
    if intentional:
        pts = min(intentional * w["intentional_plays"]["per"], w["intentional_plays"]["cap"])
        rows.append({"pts": pts, "label": f"{intentional} active play{'s' if intentional != 1 else ''}"})

    playlists = source_signals.get("playlist_appearances", 0)
    if playlists:
        pts = min(playlists * w["playlist_appearances"]["per"], w["playlist_appearances"]["cap"])
        rows.append({"pts": pts, "label": f"{playlists} playlist{'s' if playlists != 1 else ''}"})

    unique = source_signals.get("unique_songs", 0)
    if unique:
        pts = min(unique * w["unique_songs"]["per"], w["unique_songs"]["cap"])
        rows.append({"pts": pts, "label": f"{unique} track{'s' if unique != 1 else ''} in library"})

    top_artist_ranges = source_signals.get("top_artist", [])
    if top_artist_ranges is True:
        rows.append({"pts": w["top_artist"]["legacy_points"], "label": "top artist"})
    elif top_artist_ranges:
        pts = min(
            sum(w["top_artist"].get(r, 0) for r in top_artist_ranges),
            w["top_artist"]["cap"],
        )
        if pts:
            rows.append({"pts": pts, "label": "top artist"})

    score = min(round(sum(r["pts"] for r in rows)), 100)

    return {"rows": rows, "score": score}


def compute_auto_score(source_signals: dict) -> float:
    return min(round(sum(r["pts"] for r in score_breakdown(source_signals)["rows"]), 1), 100.0)


def rescore_user_artists(session: Session, user_id: int) -> None:
    """Recompute auto_score for all of a user's artists."""
    for ua in session.exec(select(UserArtist).where(UserArtist.user_id == user_id)).all():
        ua.auto_score = compute_auto_score(ua.source_signals or {})
        session.add(ua)
    session.commit()


def rescore_all_users(session: Session) -> None:
    """Rescore all users' artists, e.g. after the scoring formula changes."""
    users = session.exec(select(User)).all()
    for user in users:
        rescore_user_artists(session, user.id)


def compute_event_score(matched_artists: list[tuple[float, float]]) -> float:
    """Compute an event score from matched artists.

    matched_artists: list of (artist_effective_score, match_confidence)
    """
    if not matched_artists:
        return 0.0

    # Sum effective scores, weighted by match confidence
    total = sum(score * (conf / 100.0) for score, conf in matched_artists)

    return min(round(total, 1), 100.0)
