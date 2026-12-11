"""FastAPI application entrypoint for ExamVault."""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.config import settings
from app.db import close_pool, init_db
from app.seed import seed_demo_users
from app.web.routes import router as web_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"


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

app.add_middleware(
    SessionMiddleware,
    secret_key=settings.session_secret,
    session_cookie="examvault_session",
    same_site="lax",
    https_only=False,
    max_age=60 * 60 * 12,
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.include_router(web_router)
