import logging
import time
from datetime import datetime, timezone

import spotipy
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.auth import (
    MAGIC_LINK_TTL,
    _hash_email,
    _log_auth_event,
    consume_magic_link,
    encrypt_secret,
    encrypt_token_info,
    generate_magic_link_token,
    get_current_user,
    get_setup_oauth,
)
from app.config import settings
from app.database import get_session
from app.email import send_magic_link
from app.migration import VALID_PROFILES
from app.models import MagicLink, User
from app.scoring import rescore_user_artists, seed_user_genres, user_has_genres
from app.templating import templates

logger = logging.getLogger(__name__)

router = APIRouter()

# OAuth state between /setup/spotify and /callback. Single-process only.
_pending_oauth: dict[str, tuple] = {}
_OAUTH_TTL = 600
_OAUTH_MAX_ENTRIES = 1000

# In-memory rate throttle on POST /login (protects Gmail send cap).
# Single-process only, no persistence. Sufficient for friends scale.
_LOGIN_RATE_LIMIT = 5
_LOGIN_RATE_WINDOW = 3600  # 1h
_login_hits: dict[str, list[float]] = {}


def _normalise_email(raw: str) -> str:
    return raw.strip().lower()


def _rate_limited(key: str) -> bool:
    now = time.monotonic()
    hits = [t for t in _login_hits.get(key, []) if now - t < _LOGIN_RATE_WINDOW]
    if len(hits) >= _LOGIN_RATE_LIMIT:
        _login_hits[key] = hits
        return True
    hits.append(now)
    _login_hits[key] = hits
    return False


def _store_oauth_state(state: str, oauth, cache):
    now = time.monotonic()
    stale = [k for k, (_, _, t) in _pending_oauth.items() if now - t > _OAUTH_TTL]
    for k in stale:
        del _pending_oauth[k]
    if len(_pending_oauth) >= _OAUTH_MAX_ENTRIES:
        oldest = min(_pending_oauth, key=lambda k: _pending_oauth[k][2])
        del _pending_oauth[oldest]
    _pending_oauth[state] = (oauth, cache, now)


# ---------------------------------------------------------------------------
# Magic-link auth
# ---------------------------------------------------------------------------


@router.get("/login", response_class=HTMLResponse)
def login_form(request: Request):
    return templates.TemplateResponse(request, "login.html")


@router.post("/login", response_class=HTMLResponse)
async def send_login_link(
    request: Request,
    email: str = Form(...),
    session: Session = Depends(get_session),
):
    normalised = _normalise_email(email)
    ip = request.client.host if request.client else "unknown"

    if _rate_limited(f"ip:{ip}") or _rate_limited(f"email:{normalised}"):
        _log_auth_event("magic_link_rate_limited", email_hash=_hash_email(normalised), ip=ip)
        return templates.TemplateResponse(request, "check_email.html", {"email": normalised})

    token = generate_magic_link_token()
    expires_at = datetime.now(timezone.utc) + MAGIC_LINK_TTL
    session.add(MagicLink(email=normalised, token_hash=token.hash, expires_at=expires_at))
    session.commit()

    link_url = f"{str(request.base_url).rstrip('/')}/login/confirm?token={token.raw}"

    try:
        send_magic_link(normalised, link_url)
    except Exception as e:
        logger.error("magic_link_send_failed: %s", e)
        return templates.TemplateResponse(
            request,
            "login.html",
            {"error": "Couldn't send email — try again in a minute.", "email": normalised},
        )

    _log_auth_event("magic_link_sent", email_hash=_hash_email(normalised))
    return templates.TemplateResponse(request, "check_email.html", {"email": normalised})


@router.get("/login/confirm")
def login_confirm(
    request: Request,
    token: str = "",
    session: Session = Depends(get_session),
):
    if not token:
        return templates.TemplateResponse(request, "login_expired.html", status_code=400)

    email = consume_magic_link(session, token)
    if not email:
        return templates.TemplateResponse(request, "login_expired.html", status_code=400)

    user = session.exec(select(User).where(User.email == email)).first()
    is_new_user = user is None
    if not user:
        user = User(email=email)
        session.add(user)
        session.commit()
        session.refresh(user)
        _log_auth_event("user_created", email_hash=_hash_email(email), user_id=user.id)

    request.session["user_id"] = user.id
    _log_auth_event(
        "session_established",
        email_hash=_hash_email(email),
        user_id=user.id,
        new_user=is_new_user,
    )

    target = "/setup/spotify" if not user.spotify_id else "/artists"
    response = RedirectResponse(target, status_code=303)
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login")


# ---------------------------------------------------------------------------
# BYO Spotify setup
# ---------------------------------------------------------------------------


@router.get("/setup/spotify", response_class=HTMLResponse)
def setup_spotify_page(
    request: Request,
    error: str = "",
    session: Session = Depends(get_session),
):
    user = get_current_user(request, session)
    if not user:
        return RedirectResponse("/login", status_code=303)
    return templates.TemplateResponse(
        request,
        "setup_spotify.html",
        {
            "current_user": user,
            "redirect_uri": settings.spotify_redirect_uri,
            "client_id": user.spotify_client_id or "",
            "error": error,
            "already_linked": bool(user.spotify_id),
        },
    )


@router.post("/setup/spotify")
def submit_spotify_creds(
    request: Request,
    client_id: str = Form(...),
    client_secret: str = Form(...),
    session: Session = Depends(get_session),
):
    user = get_current_user(request, session)
    if not user:
        return RedirectResponse("/login", status_code=303)

    client_id = client_id.strip()
    client_secret = client_secret.strip()

    # Validate creds by attempting a Client Credentials token exchange
    try:
        cc = spotipy.oauth2.SpotifyClientCredentials(
            client_id=client_id, client_secret=client_secret
        )
        cc.get_access_token(as_dict=False)
    except spotipy.SpotifyOauthError as e:
        return RedirectResponse(
            f"/setup/spotify?error=Spotify+rejected+those+credentials:+{str(e)[:120]}",
            status_code=303,
        )

    user.spotify_client_id = client_id
    user.encrypted_spotify_client_secret = encrypt_secret(client_secret)
    # If re-entering creds, invalidate any existing token — old refresh will fail under new app
    if user.spotify_id:
        user.encrypted_token_info = None
    session.add(user)
    session.commit()
    session.refresh(user)

    # Kick off the user OAuth
    oauth, cache = get_setup_oauth(user, show_dialog=bool(user.spotify_id))
    _store_oauth_state(oauth.state, oauth, cache)
    request.session["oauth_state"] = oauth.state
    return RedirectResponse(oauth.get_authorize_url(), status_code=303)


@router.get("/callback")
def callback(
    request: Request,
    code: str = "",
    state: str = "",
    error: str = "",
    session: Session = Depends(get_session),
):
    if error or not code:
        return RedirectResponse(f"/setup/spotify?error=Spotify+returned:+{error or 'no+code'}", status_code=303)

    expected_state = request.session.pop("oauth_state", None)
    if not state or state != expected_state:
        _log_auth_event("oauth_state_mismatch")
        return RedirectResponse("/setup/spotify?error=Session+state+mismatch,+please+retry.", status_code=303)

    user = get_current_user(request, session)
    if not user:
        return RedirectResponse("/login", status_code=303)

    pending = _pending_oauth.pop(state, None)
    if not pending:
        return RedirectResponse("/setup/spotify?error=Login+session+expired,+please+retry.", status_code=303)
    oauth, cache, _ = pending

    try:
        token_info = oauth.get_access_token(code, as_dict=True, check_cache=False)
    except spotipy.SpotifyOauthError as e:
        return RedirectResponse(f"/setup/spotify?error=Spotify+said:+{str(e)[:120]}", status_code=303)

    sp = spotipy.Spotify(auth=token_info["access_token"])
    try:
        profile = sp.current_user()
    except spotipy.SpotifyException as e:
        return RedirectResponse(f"/setup/spotify?error=Spotify+profile+lookup+failed:+{str(e)[:120]}", status_code=303)

    spotify_id = profile["id"]
    display_name = profile.get("display_name") or spotify_id

    user.spotify_id = spotify_id
    user.display_name = display_name
    user.encrypted_token_info = encrypt_token_info(token_info)
    session.add(user)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        return RedirectResponse(
            "/setup/spotify?error=This+Spotify+account+is+already+linked+to+another+Wonderland+account.",
            status_code=303,
        )

    _log_auth_event("spotify_linked", user_id=user.id, email_hash=_hash_email(user.email))
    return RedirectResponse("/artists", status_code=303)


# ---------------------------------------------------------------------------
# Genre profile picker (optional post-import switch)
# ---------------------------------------------------------------------------


@router.get("/choose-profile", response_class=HTMLResponse)
def choose_profile_page(request: Request, session: Session = Depends(get_session)):
    user = get_current_user(request, session)
    if not user:
        return RedirectResponse("/login", status_code=303)
    if user_has_genres(session, user.id):
        return RedirectResponse("/artists", status_code=303)
    return templates.TemplateResponse(request, "choose_profile.html")


@router.post("/choose-profile")
def choose_profile_submit(
    request: Request,
    profile_name: str = Form(),
    session: Session = Depends(get_session),
):
    user = get_current_user(request, session)
    if not user:
        return RedirectResponse("/login", status_code=303)
    if profile_name not in VALID_PROFILES:
        profile_name = "dance"
    seed_user_genres(session, user.id, profile_name=profile_name)
    rescore_user_artists(session, user.id)
    return RedirectResponse("/artists", status_code=303)
