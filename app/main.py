import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.sessions import SessionMiddleware

from app.config import settings

logging.basicConfig(level=logging.INFO)

from app.database import engine, init_db
from app.migration import run_migration
from app.models import User
from app.routes import admin, auth, artists, events, genres, notifications


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    run_migration()
    yield


app = FastAPI(title="wonderland", lifespan=lifespan)

# Routes accessible without an active Spotify link.
_PUBLIC_PATHS = {
    "/",
    "/login",
    "/login/confirm",
    "/logout",
    "/setup/spotify",
    "/callback",
}


def _guard_redirect(request: Request, target: str) -> Response:
    if request.headers.get("HX-Request") == "true":
        resp = Response(status_code=204)
        resp.headers["HX-Redirect"] = target
        return resp
    return RedirectResponse(target, status_code=303)


async def require_spotify_linked(request: Request, call_next):
    path = request.url.path
    if path in _PUBLIC_PATHS or path.startswith("/static/"):
        return await call_next(request)

    user_id = request.session.get("user_id")
    if not user_id:
        return _guard_redirect(request, "/login")

    with Session(engine) as db:
        user = db.get(User, user_id)
        if not user:
            request.session.clear()
            return _guard_redirect(request, "/login")
        if not user.spotify_id:
            return _guard_redirect(request, "/setup/spotify")

    return await call_next(request)


# Middleware added later wraps outer. We want SessionMiddleware outer
# (parses cookie) and the guard inner (reads request.session).
app.add_middleware(BaseHTTPMiddleware, dispatch=require_spotify_linked)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.session_secret,
    max_age=30 * 24 * 60 * 60,  # 30 days rolling
    https_only=settings.spotify_redirect_uri.startswith("https://"),
    same_site="lax",
)

app.mount("/static", StaticFiles(directory="app/static"), name="static")
app.include_router(admin.router)
app.include_router(auth.router)
app.include_router(artists.router)
app.include_router(events.router)
app.include_router(genres.router)
app.include_router(notifications.router)


@app.get("/")
def home():
    return RedirectResponse("/events")


# Strip magic-link token from uvicorn access logs so it never lands in journalctl.
_uvicorn_access = logging.getLogger("uvicorn.access")


class _RedactMagicLinkToken(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple):
            record.args = tuple(_redact(a) for a in args)
        return True


def _redact(value):
    if isinstance(value, str) and "/login/confirm?" in value and "token=" in value:
        return value.split("token=", 1)[0] + "token=REDACTED"
    return value


_uvicorn_access.addFilter(_RedactMagicLinkToken())
