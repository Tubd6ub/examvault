"""FastAPI application entrypoint for ExamVault."""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.config import settings, validate_production_settings
from app.db import close_pool, init_db
from app.seed import seed_demo_users
from app.web.routes import router as web_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"

# Fail fast (before accepting traffic) if a public deployment still uses the
# placeholder SESSION_SECRET / POSTGRES_PASSWORD published in this repository.
validate_production_settings(settings)

_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _initialize_database_with_retries(attempts: int = 10, delay_seconds: float = 1.5) -> None:
    """Wait briefly for PostgreSQL readiness and run idempotent schema init."""
    last_exc: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            init_db()
            if settings.seed_demo_users:
                seed_demo_users()
            logger.info(
                "ExamVault initialized (storage_mode=%s, bucket=%s)",
                settings.storage_mode,
                settings.s3_bucket_name,
            )
            return
        except Exception as exc:
            last_exc = exc
            logger.warning(
                "Database initialization attempt %d/%d failed: %s",
                attempt,
                attempts,
                exc,
            )
            time.sleep(delay_seconds)
    if last_exc:
        raise last_exc


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    _initialize_database_with_retries()
    try:
        yield
    finally:
        close_pool()


app = FastAPI(
    title="ExamVault",
    description="Containerized past exam and verified solution archive",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
)

@app.middleware("http")
async def reject_cross_site_posts(request: Request, call_next) -> Response:
    """Basic CSRF defence: reject state-changing requests from other sites.

    Browsers attach an Origin header to cross-site form POSTs. If it is present
    and does not match this server's own host, the request did not come from an
    ExamVault page and is refused. (The session cookie is also SameSite=Lax.)
    Non-browser clients that send no Origin header (curl, smoke_test.py) are
    unaffected.
    """
    if request.method in _UNSAFE_METHODS:
        origin = request.headers.get("origin")
        if origin and origin != "null":
            origin_host = urlsplit(origin).netloc.lower()
            request_host = (request.headers.get("host") or "").lower()
            if origin_host != request_host:
                logger.warning(
                    "Blocked cross-site %s %s (Origin=%s, Host=%s)",
                    request.method,
                    request.url.path,
                    origin,
                    request_host,
                )
                return PlainTextResponse(
                    "Cross-site request blocked.", status_code=403
                )
        elif origin == "null":
            return PlainTextResponse("Cross-site request blocked.", status_code=403)
    return await call_next(request)


app.add_middleware(
    SessionMiddleware,
    secret_key=settings.session_secret,
    session_cookie="examvault_session",
    same_site="lax",
    # Enable (SESSION_COOKIE_SECURE=true) only once the site is served over HTTPS.
    https_only=settings.session_cookie_secure,
    max_age=60 * 60 * 12,
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.include_router(web_router)
