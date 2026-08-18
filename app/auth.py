import hashlib
import json
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

import spotipy
from cryptography.fernet import Fernet
from fastapi import Request
from spotipy.cache_handler import CacheHandler, MemoryCacheHandler
from spotipy.oauth2 import SpotifyOAuth
from sqlalchemy import text
from sqlmodel import Session

from app.config import settings
from app.models import User

logger = logging.getLogger(__name__)

MAGIC_LINK_TTL = timedelta(minutes=15)

SCOPES = [
    "user-top-read",
    "user-follow-read",
    "user-library-read",
    "user-read-recently-played",
    "playlist-read-private",
    "playlist-read-collaborative",
]

_fernet = Fernet(settings.fernet_key)


class DatabaseCacheHandler(CacheHandler):
    """Stores Spotify tokens encrypted in the User table."""

    def __init__(self, db_session: Session, user_id: int):
        self.db_session = db_session
        self.user_id = user_id

    def get_cached_token(self):
        user = self.db_session.get(User, self.user_id)
        if not user or not user.encrypted_token_info:
            return None
        try:
            decrypted = _fernet.decrypt(user.encrypted_token_info.encode())
            return json.loads(decrypted)
        except Exception:
            return None

    def save_token_to_cache(self, token_info):
        user = self.db_session.get(User, self.user_id)
        if not user:
            return
        user.encrypted_token_info = encrypt_token_info(token_info)
        self.db_session.add(user)
        self.db_session.commit()


def encrypt_token_info(token_info: dict) -> str:
    """Encrypt a token_info dict for storage."""
    return _fernet.encrypt(json.dumps(token_info).encode()).decode()


def encrypt_secret(plaintext: str) -> str:
    return _fernet.encrypt(plaintext.encode()).decode()


def decrypt_secret(ciphertext: str) -> str:
    return _fernet.decrypt(ciphertext.encode()).decode()


class MagicLinkToken(NamedTuple):
    raw: str
    hash: str


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _hash_email(email: str) -> str:
    """Short SHA-256 prefix of normalised email for log correlation without PII."""
    return hashlib.sha256(email.lower().strip().encode()).hexdigest()[:8]


def _log_auth_event(event: str, **fields) -> None:
    logger.info("auth_event %s %s", event, fields)


def generate_magic_link_token() -> MagicLinkToken:
    raw = secrets.token_urlsafe(32)
    return MagicLinkToken(raw=raw, hash=_hash_token(raw))


def consume_magic_link(session: Session, raw_token: str) -> str | None:
    """Atomically claim a valid, unused, unexpired magic link.

    Returns the email if the token is valid, else None. Uses a single
    UPDATE...RETURNING to defeat double-click races.
    """
    token_hash = _hash_token(raw_token)
    now = datetime.now(timezone.utc)
    row = session.exec(
        text(
            "UPDATE magiclink "
            "SET consumed_at = :now "
            "WHERE token_hash = :h "
            "  AND consumed_at IS NULL "
            "  AND expires_at > :now "
            "RETURNING email"
        ).bindparams(now=now, h=token_hash)
    ).first()
    session.commit()
    if row:
        email = row[0]
        _log_auth_event("magic_link_consumed", email_hash=_hash_email(email))
        return email
    _log_auth_event("magic_link_rejected", token_hash_prefix=token_hash[:8])
    return None


def _build_user_oauth(
    user: User,
    cache_handler: CacheHandler,
    show_dialog: bool = False,
) -> SpotifyOAuth:
    """OAuth for a specific user's own Spotify dev app. Requires user creds."""
    if not user.spotify_client_id or not user.encrypted_spotify_client_secret:
        raise ValueError(f"User {user.id} has no Spotify credentials configured")
    return SpotifyOAuth(
        client_id=user.spotify_client_id,
        client_secret=decrypt_secret(user.encrypted_spotify_client_secret),
        redirect_uri=settings.spotify_redirect_uri,
        scope=" ".join(SCOPES),
        cache_handler=cache_handler,
        open_browser=False,
        show_dialog=show_dialog,
    )


def get_setup_oauth(user: User, show_dialog: bool = False) -> tuple[SpotifyOAuth, MemoryCacheHandler]:
    """Build a user-scoped OAuth for the initial Spotify link flow.

    The user must already have client_id/secret stored. Returns (oauth, cache)
    so /callback can retrieve the freshly-exchanged token.
    """
    cache = MemoryCacheHandler()
    oauth = _build_user_oauth(user, cache, show_dialog=show_dialog)
    return oauth, cache


def get_spotify_client(db_session: Session, user_id: int) -> spotipy.Spotify | None:
    """Get an authenticated Spotify client for a specific user."""
    user = db_session.get(User, user_id)
    if not user or not user.encrypted_token_info:
        return None
    if not user.spotify_client_id or not user.encrypted_spotify_client_secret:
        return None
    cache_handler = DatabaseCacheHandler(db_session, user_id)
    oauth = _build_user_oauth(user, cache_handler)
    token_info = oauth.get_cached_token()
    if not token_info:
        return None
    return spotipy.Spotify(auth_manager=oauth)


def get_current_user(request: Request, db_session: Session) -> User | None:
    """Load the current user from the session cookie."""
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    return db_session.get(User, user_id)
