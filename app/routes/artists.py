import fcntl
import logging
import threading
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session, select

from app.auth import get_current_user, get_spotify_client
from app.database import get_session, engine
from app.matching import match_progress, run_matching
from app.models import Artist, ArtistGenre, Event, EventSource, Match, UserArtist, UserEvent
from app.routes.events import count_user_matched_events
from app.scoring import get_genre_map, rescore_user_artists, score_breakdown
from app.spotify import (
    import_all_artists, import_progress, _get_progress, backfill_lastfm, backfill_missing_genres,
)
from app.templating import templates

logger = logging.getLogger(__name__)

router = APIRouter()

_EMPTY_PROGRESS = {"running": False, "done": False, "step": "", "current": 0, "total": 0}


def _user_progress(user) -> dict:
    """Get progress dict for user, or empty default if no user."""
    return _get_progress(user.id) if user else _EMPTY_PROGRESS


# Shared with wonderland-fetch.service, so this never overlaps the nightly run
_FETCH_LOCK = Path("/var/lock/wonderland-fetch.lock")


def _try_fetch_lock():
    """Take the fetch lock without waiting; returns the open lock file, or None if held."""
    path = _FETCH_LOCK if _FETCH_LOCK.parent.is_dir() else Path("data/fetch.lock")
    f = open(path, "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()
        return None
    return f


def _match_and_backfill(session: Session, user_id: int):
    """Match the new library to events now, then fill in its genres, rather than
    leaving both to the nightly run."""
    progress = match_progress[user_id] = {"running": True, "done": False, "acknowledged": False}
    try:
        run_matching(session)
        progress.update(running=False, done=True,
                        matched_events=count_user_matched_events(session, user_id))
        backfill_missing_genres(session, user_id)
        rescore_user_artists(session, user_id)
    except Exception as e:
        logger.error(f"Post-import matching failed: {e}")
        if progress["running"]:
            progress.update(running=False, error=str(e))


def _run_import_background(sp, user_id: int):
    """Run import in a background thread with its own DB session."""
    progress = _get_progress(user_id)
    with Session(engine) as session:
        try:
            summary = import_all_artists(sp, session, user_id)
        except Exception as e:
            logger.error(f"Background import failed: {e}")
            progress.update(running=False, step=f"Error: {e}", done=False,
                            error=str(e), acknowledged=False)
            return

        lock = _try_fetch_lock()
        if not lock:
            # Something else is matching; tonight's run picks this library up.
            progress.update(
                total_artists=summary["total_artists"],
                matched_events=count_user_matched_events(session, user_id),
                acknowledged=False,
                error=None,
            )
            return
        # The matching notice takes over from the sync one
        progress.update(total_artists=summary["total_artists"], acknowledged=True, error=None)
        try:
            _match_and_backfill(session, user_id)
        finally:
            lock.close()


@router.post("/import")
def run_import(request: Request, session: Session = Depends(get_session)):
    user = get_current_user(request, session)
    if not user:
        return RedirectResponse("/login", status_code=303)

    sp = get_spotify_client(session, user.id)
    if not sp:
        return RedirectResponse("/login", status_code=303)

    progress = _get_progress(user.id)
    if not progress["running"]:
        threading.Thread(
            target=_run_import_background, args=(sp, user.id), daemon=True
        ).start()

    # If HTMX request, return the progress bar fragment inline
    if request.headers.get("HX-Request"):
        return templates.TemplateResponse(
            request,
            "import_progress_inline.html",
            {"progress": progress},
        )

    return RedirectResponse("/import/progress", status_code=303)


@router.get("/import/progress", response_class=HTMLResponse)
def show_progress(request: Request, session: Session = Depends(get_session)):
    user = get_current_user(request, session)
    progress = _user_progress(user)

    if progress["done"] and not progress["running"]:
        return RedirectResponse("/artists", status_code=303)

    return templates.TemplateResponse(
        request,
        "import_progress.html",
        {"progress": progress, "current_user": user},
    )


@router.get("/import/progress-bar", response_class=HTMLResponse)
def progress_bar(request: Request, session: Session = Depends(get_session)):
    user = get_current_user(request, session)
    progress = _user_progress(user)
    ctx = {"progress": progress, "current_user": user}
    if progress["done"]:
        ctx["redirect_url"] = "/artists"
    return templates.TemplateResponse(request, "import_progress_bar.html", ctx)


@router.get("/import/progress-inline", response_class=HTMLResponse)
def progress_inline(request: Request, session: Session = Depends(get_session)):
    user = get_current_user(request, session)
    progress = _user_progress(user)
    return templates.TemplateResponse(
        request,
        "import_progress_inline.html",
        {"progress": progress},
    )


@router.post("/backfill-lastfm")
def run_lastfm_backfill(request: Request, session: Session = Depends(get_session)):
    user = get_current_user(request, session)
    if not user:
        return RedirectResponse("/login", status_code=303)

    progress = _get_progress(user.id)
    if not progress["running"]:
        progress.update(running=True, step="Starting Last.fm backfill...", current=0, total=0, done=False, error=None)

        uid = user.id
        def _run():
            with Session(engine) as bg_session:
                try:
                    backfill_lastfm(bg_session, uid)
                except Exception as e:
                    logger.error(f"Last.fm backfill failed: {e}")
                    _get_progress(uid).update(running=False, step=f"Error: {e}", done=False,
                                              error=str(e), acknowledged=False)

        threading.Thread(target=_run, daemon=True).start()

    if request.headers.get("HX-Request"):
        return templates.TemplateResponse(
            request,
            "import_progress_inline.html",
            {"progress": progress},
        )

    return RedirectResponse("/import/progress", status_code=303)


@router.get("/artist/{artist_id}", response_class=HTMLResponse)
def show_artist(
    request: Request,
    artist_id: int,
    session: Session = Depends(get_session),
):
    user = get_current_user(request, session)
    if not user:
        return RedirectResponse("/login", status_code=303)

    artist = session.get(Artist, artist_id)
    if not artist:
        return RedirectResponse("/artists", status_code=303)

    # Load genres from junction table
    artist_genres = session.exec(
        select(ArtistGenre.genre_name).where(ArtistGenre.artist_id == artist_id)
    ).all()

    # Load user-specific scoring data
    user_artist = session.exec(
        select(UserArtist).where(
            UserArtist.user_id == user.id,
            UserArtist.artist_id == artist_id,
        )
    ).first()

    # Load events where this artist is matched
    matches = session.exec(
        select(Match).where(Match.artist_id == artist_id)
    ).all()
    event_ids = [m.event_id for m in matches]
    events = []
    sources_by_event: dict[int, list] = {}
    if event_ids:
        today = date.today()
        events = session.exec(
            select(Event).where(Event.id.in_(event_ids))
        ).all()
        events = [e for e in events if e.date.date() >= today]
        events.sort(key=lambda e: e.date)
        event_sources = session.exec(
            select(EventSource).where(EventSource.event_id.in_(event_ids))
        ).all()
        for src in event_sources:
            sources_by_event.setdefault(src.event_id, []).append(src)
    match_by_event = {m.event_id: m for m in matches}

    # Saved-event stripes for the events table
    saved_event_ids: set[int] = set()
    if event_ids:
        saved_event_ids = set(session.exec(
            select(UserEvent.event_id).where(
                UserEvent.user_id == user.id,
                UserEvent.event_id.in_(event_ids),
            )
        ).all())

    genre_map = get_genre_map(session, user.id)
    breakdown = score_breakdown(
        user_artist.source_signals or {}, artist_genres, genre_map
    ) if user_artist else None

    return templates.TemplateResponse(
        request,
        "artist_detail.html",
        {
            "artist": artist,
            "artist_genres": artist_genres,
            "user_artist": user_artist,
            "breakdown": breakdown,
            "genre_map": genre_map,
            "current_user": user,
            "events": events,
            "match_by_event": match_by_event,
            "sources_by_event": sources_by_event,
            "saved_event_ids": saved_event_ids,
        },
    )


@router.get("/artists", response_class=HTMLResponse)
def list_artists(
    request: Request,
    q: str = "",
    genre: str = "",
    sort: str = "score",
    show_excluded: str = "",
    session: Session = Depends(get_session),
):
    user = get_current_user(request, session)

    if not user:
        # Show connect prompt for unauthenticated users
        return templates.TemplateResponse(
            request,
            "artists.html",
            {
                "artists": [],
                "q": q,
                "genre": genre,
                "sort": sort,
                "current_user": None,
                "genre_map": {},
                "total_count": 0,
                "library_count": 0,
                "import_progress": _EMPTY_PROGRESS,
            },
        )

    # Load user's artists with their scores
    user_artists = session.exec(
        select(UserArtist).where(UserArtist.user_id == user.id)
    ).all()

    artist_ids = [ua.artist_id for ua in user_artists]
    artists_by_id = {}
    if artist_ids:
        artists_by_id = {
            a.id: a for a in session.exec(
                select(Artist).where(Artist.id.in_(artist_ids))
            ).all()
        }

    # If filtering by genre, get the set of matching artist IDs from junction table
    genre_filter_ids = None
    if genre:
        genre_lower = genre.lower()
        genre_filter_ids = set(
            row for row in session.exec(
                select(ArtistGenre.artist_id).where(
                    ArtistGenre.genre_name.contains(genre_lower)
                )
            ).all()
        )

    # Load genres for all user's artists from junction table
    genres_by_artist: dict[int, list[str]] = {}
    if artist_ids:
        genre_rows = session.exec(
            select(ArtistGenre).where(ArtistGenre.artist_id.in_(artist_ids))
        ).all()
        for ag in genre_rows:
            genres_by_artist.setdefault(ag.artist_id, []).append(ag.genre_name)

    # Build merged artist+score objects for the template
    genre_map = get_genre_map(session, user.id)
    merged = []
    for ua in user_artists:
        artist = artists_by_id.get(ua.artist_id)
        if not artist:
            continue
        if genre_filter_ids is not None and ua.artist_id not in genre_filter_ids:
            continue
        artist_genres = genres_by_artist.get(artist.id, [])
        merged.append({
            "id": artist.id,
            "name": artist.name,
            "genres": artist_genres,
            "effective_score": ua.effective_score,
            "auto_score": ua.auto_score,
            "manual_score": ua.manual_score,
            "excluded": ua.excluded,
            "breakdown": score_breakdown(ua.source_signals or {}, artist_genres, genre_map),
            "spotify_id": artist.spotify_id,
        })

    if q:
        q_lower = q.lower()
        merged = [a for a in merged if q_lower in a["name"].lower()]

    excluded_count = sum(1 for a in merged if a["excluded"])
    if not show_excluded:
        merged = [a for a in merged if not a["excluded"]]

    if sort == "score":
        merged.sort(key=lambda a: a["effective_score"], reverse=True)
    elif sort == "score_asc":
        merged.sort(key=lambda a: a["effective_score"])
    elif sort == "name":
        merged.sort(key=lambda a: a["name"].lower())
    elif sort == "name_desc":
        merged.sort(key=lambda a: a["name"].lower(), reverse=True)

    progress = _get_progress(user.id)

    return templates.TemplateResponse(
        request,
        "artists.html",
        {
            "artists": merged,
            "q": q,
            "genre": genre,
            "sort": sort,
            "current_user": user,
            "genre_map": genre_map,
            "total_count": len(merged),
            "library_count": len(user_artists),
            "excluded_count": excluded_count,
            "show_excluded": show_excluded,
            "import_progress": progress,
        },
    )


@router.post("/artist/{artist_id}/score")
def set_artist_score(
    request: Request,
    artist_id: int,
    manual_score: str = Form(""),
    session: Session = Depends(get_session),
):
    user = get_current_user(request, session)
    if not user:
        return RedirectResponse("/login", status_code=303)

    user_artist = session.exec(
        select(UserArtist).where(
            UserArtist.user_id == user.id,
            UserArtist.artist_id == artist_id,
        )
    ).first()

    if not user_artist:
        return RedirectResponse(f"/artist/{artist_id}", status_code=303)

    # Parse manual score: empty string clears it
    if manual_score.strip() == "":
        user_artist.manual_score = None
    else:
        try:
            score = float(manual_score)
            user_artist.manual_score = max(0.0, min(100.0, score))
        except ValueError:
            return RedirectResponse(f"/artist/{artist_id}", status_code=303)

    session.add(user_artist)
    session.commit()

    # Redirect back to wherever the request came from
    referer = request.headers.get("referer", f"/artist/{artist_id}")
    return RedirectResponse(referer, status_code=303)


@router.post("/artist/{artist_id}/exclude")
def set_artist_excluded(
    request: Request,
    artist_id: int,
    excluded: bool = Form(False),
    session: Session = Depends(get_session),
):
    return _set_excluded(request, session, [artist_id], excluded, f"/artist/{artist_id}")


@router.post("/artists/exclude")
def bulk_set_excluded(
    request: Request,
    artist_ids: list[int] = Form([]),
    excluded: bool = Form(False),
    session: Session = Depends(get_session),
):
    return _set_excluded(request, session, artist_ids, excluded, "/artists")


def _set_excluded(request: Request, session: Session, artist_ids: list[int], excluded: bool, fallback: str):
    user = get_current_user(request, session)
    if not user:
        return RedirectResponse("/login", status_code=303)
    if artist_ids:
        for ua in session.exec(
            select(UserArtist).where(
                UserArtist.user_id == user.id,
                UserArtist.artist_id.in_(artist_ids),
            )
        ).all():
            ua.excluded = excluded
            session.add(ua)
        session.commit()
    return RedirectResponse(request.headers.get("referer", fallback), status_code=303)
