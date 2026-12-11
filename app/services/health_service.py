"""Health check service verifying PostgreSQL and storage mode."""

from __future__ import annotations

import logging
from typing import Any

from app.config import settings
from app.db import ping_db

logger = logging.getLogger(__name__)


def check_health() -> tuple[bool, dict[str, Any]]:
    """Return (is_healthy, payload) after executing SELECT 1 on PostgreSQL.

    The endpoint is public, so database error details are logged server-side
    only and never returned to the caller.
    """
    try:
        db_ok = ping_db()
    except Exception:
        logger.exception("Health check: PostgreSQL ping failed")
        return False, {
            "status": "error",
            "db": "disconnected",
            "storage_mode": settings.storage_mode,
        }

    if not db_ok:
        return False, {
            "status": "error",
            "db": "disconnected",
            "storage_mode": settings.storage_mode,
        }

    return True, {
        "status": "ok",
        "db": "connected",
        "storage_mode": settings.storage_mode,
    }
