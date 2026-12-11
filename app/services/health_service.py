"""Health check service verifying PostgreSQL and storage mode."""

from __future__ import annotations

from typing import Any

from app.config import settings
from app.db import ping_db


def check_health() -> tuple[bool, dict[str, Any]]:
    """Return (is_healthy, payload) after executing SELECT 1 on PostgreSQL."""
    try:
        db_ok = ping_db()
    except Exception as exc:
        return False, {
            "status": "error",
            "db": "disconnected",
            "detail": str(exc),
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
