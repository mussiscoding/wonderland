from fastapi.templating import Jinja2Templates

from app.config import settings

templates = Jinja2Templates(directory="app/templates")

_admin_emails = None


def _get_admin_emails() -> set[str]:
    global _admin_emails
    if _admin_emails is None:
        raw = settings.admin_emails
        _admin_emails = {s.strip().lower() for s in raw.split(",") if s.strip()} if raw else set()
    return _admin_emails


def is_admin_user(user) -> bool:
    if not user or not user.email:
        return False
    return user.email.lower() in _get_admin_emails()


_RUNNING_MSG = {
    "artists": "Syncing your Spotify…",
    "events": "Fetching events…",
    "matching": "Finding events for your artists — this takes a few minutes…",
}
_ERROR_MSG = {
    "artists": "Library sync failed — please try again",
    "events": "Event fetch failed — please try again",
    "matching": "Couldn't match your events yet — they'll appear after tonight's update",
}


def _done_message(p: dict, kind: str) -> str:
    if kind == "artists":
        return (
            f"Synced {p.get('total_artists', 0)} artists "
            f"— you match {p.get('matched_events', 0)} upcoming events"
        )
    if kind == "matching":
        return (
            f"You match {p.get('matched_events', 0)} upcoming events. We're still "
            "looking up genres, so rankings will improve over the next hour or so"
        )
    return (
        f"Events fetch complete — {p.get('new_events', 0)} new, "
        f"{p.get('updated_events', 0)} updated, {p.get('unchanged_events', 0)} unchanged"
    )


def _notice_from(p: dict | None, kind: str) -> dict | None:
    """Build a notice dict {kind, state, message} from a progress dict, or None."""
    if not p:
        return None
    if p.get("running"):
        return {"kind": kind, "state": "running", "message": _RUNNING_MSG[kind]}
    if not p.get("acknowledged", True):
        if p.get("error"):
            return {"kind": kind, "state": "error", "message": _ERROR_MSG[kind]}
        if p.get("done"):
            return {"kind": kind, "state": "done", "message": _done_message(p, kind)}
    return None


def notifications(user) -> list[dict]:
    """Active sync notices for this user: artists + matching (all users), events (admin only).

    Each notice is {"kind": "artists"|"events"|"matching", "state": "running"|"done"|"error", ...}.
    """
    if not user:
        return []
    from app.events import event_progress
    from app.matching import match_progress
    from app.spotify import import_progress

    notices = []
    artists = _notice_from(import_progress.get(user.id), "artists")
    if artists:
        notices.append(artists)
    matching = _notice_from(match_progress.get(user.id), "matching")
    if matching:
        notices.append(matching)
    if is_admin_user(user):
        events = _notice_from(event_progress.get(user.id), "events")
        if events:
            notices.append(events)
    return notices


templates.env.globals["is_admin_user"] = is_admin_user
templates.env.globals["notifications"] = notifications
