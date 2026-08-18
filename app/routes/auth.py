import logging
import secrets
import time
from datetime import datetime, timezone
from smtplib import SMTPException
from urllib.parse import quote_plus

import spotipy
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.auth import (
    MAGIC_LINK_TTL,
    _build_user_oauth,
    _hash_email,
    _log_auth_event,
    consume_magic_link,
    encrypt_secret,
    encrypt_token_info,
    generate_magic_link_token,
    get_current_user,
)
from app.config import settings
from app.database import get_session
from app.email import send_magic_link
from app.migration import VALID_PROFILES
from app.models import MagicLink, User, UserGenreClassification
from app.scoring import rescore_user_artists, seed_user_genres
from app.templating import templates
from spotipy.cache_handler import MemoryCacheHandler

logger = logging.getLogger(__name__)

router = APIRouter()

_LOGIN_RATE_LIMIT = 5
_LOGIN_RATE_WINDOW = 3600
_LOGIN_HITS_MAX = 10_000
_login_hits: dict[str, list[float]] = {}


def _normalise_email(raw: str) -> str:
    return raw.strip().lower()


def _rate_limited(key: str) -> bool:
    """Sliding-window per-key throttle with opportunistic dict pruning."""
    now = time.monotonic()
    hits = [t for t in _login_hits.get(key, []) if now - t < _LOGIN_RATE_WINDOW]
    if not hits and len(_login_hits) >= _LOGIN_HITS_MAX:
        for k in [k for k, v in _login_hits.items() if not v or now - v[-1] > _LOGIN_RATE_WINDOW]:
            _login_hits.pop(k, None)
    if len(hits) >= _LOGIN_RATE_LIMIT:
        _login_hits[key] = hits
        return True
    hits.append(now)
    _login_hits[key] = hits
    return False


def _setup_error(msg: str) -> RedirectResponse:
    return RedirectResponse(f"/setup/spotify?error={quote_plus(msg)}", status_code=303)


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
    except SMTPException as e:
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

    try:
        spotipy.oauth2.SpotifyClientCredentials(
            client_id=client_id, client_secret=client_secret
        ).get_access_token(as_dict=False)
    except spotipy.SpotifyOauthError as e:
        return _setup_error(f"Spotify rejected those credentials: {str(e)[:120]}")

    user.spotify_client_id = client_id
    user.encrypted_spotify_client_secret = encrypt_secret(client_secret)
    if user.spotify_id:
        user.encrypted_token_info = None
    session.add(user)
    session.commit()
    session.refresh(user)

    oauth = _build_user_oauth(user, MemoryCacheHandler(), show_dialog=bool(user.spotify_id))
    state = secrets.token_urlsafe(16)
    request.session["oauth_state"] = state
    return RedirectResponse(oauth.get_authorize_url(state=state), status_code=303)


@router.get("/callback")
def callback(
    request: Request,
    code: str = "",
    state: str = "",
    error: str = "",
    session: Session = Depends(get_session),
):
    if error or not code:
        return _setup_error(f"Spotify returned: {error or 'no code'}")

    expected_state = request.session.pop("oauth_state", None)
    if not state or state != expected_state:
        _log_auth_event("oauth_state_mismatch")
        return _setup_error("Session state mismatch, please retry.")

    user = get_current_user(request, session)
    if not user or not user.spotify_client_id:
        return RedirectResponse("/login", status_code=303)

    oauth = _build_user_oauth(user, MemoryCacheHandler())

    try:
        token_info = oauth.get_access_token(code, as_dict=True, check_cache=False)
    except spotipy.SpotifyOauthError as e:
        return _setup_error(f"Spotify said: {str(e)[:120]}")

    sp = spotipy.Spotify(auth=token_info["access_token"])
    try:
        profile = sp.current_user()
    except spotipy.SpotifyException as e:
        return _setup_error(f"Spotify profile lookup failed: {str(e)[:120]}")

    user.spotify_id = profile["id"]
    user.display_name = profile.get("display_name") or profile["id"]
    user.encrypted_token_info = encrypt_token_info(token_info)
    session.add(user)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        return _setup_error("This Spotify account is already linked to another Wonderland account.")

    _log_auth_event("spotify_linked", user_id=user.id, email_hash=_hash_email(user.email))
    target = "/choose-profile" if not user.genre_profile else "/artists"
    return RedirectResponse(target, status_code=303)


@router.get("/choose-profile", response_class=HTMLResponse)
def choose_profile_page(request: Request, session: Session = Depends(get_session)):
    user = get_current_user(request, session)
    if not user:
        return RedirectResponse("/login", status_code=303)
    return templates.TemplateResponse(
        request, "choose_profile.html", {"current_profile": user.genre_profile}
    )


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

    user.genre_profile = profile_name
    session.add(user)
    # Wipe existing per-user classifications so the new template applies
    # cleanly. No-op for a first-time user with no artists imported yet.
    session.exec(
        delete(UserGenreClassification).where(UserGenreClassification.user_id == user.id)
    )
    session.commit()

    seed_user_genres(session, user.id, profile_name=profile_name)
    rescore_user_artists(session, user.id)
    return RedirectResponse("/artists", status_code=303)
