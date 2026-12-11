"""Session helpers, flash messaging, and authentication dependencies."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

from app.config import settings
from app.services.auth_service import get_user_by_id

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def format_bytes(num_bytes: int | None) -> str:
    """Format byte counts into concise human-readable units."""
    size = float(num_bytes or 0)
    if size < 1024:
        return f"{int(size)} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.2f} MB"


def format_dt(value: datetime | None) -> str:
    """Format timestamps consistently in UTC."""
    if value is None:
        return "-"
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc)
    return value.strftime("%Y-%m-%d %H:%M UTC")


templates.env.filters["format_bytes"] = format_bytes
templates.env.filters["format_dt"] = format_dt


def get_current_user(request: Request) -> dict[str, Any] | None:
    """Resolve the currently signed-in user from the signed session cookie."""
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        request.session.clear()
        return None

    user = get_user_by_id(uid)
    if not user:
        request.session.clear()
        return None
    return user


def add_flash(request: Request, category: str, message: str) -> None:
    """Queue a one-time flash notification inside the signed session cookie."""
    flashes = list(request.session.get("_flashes", []))
    flashes.append({"category": category, "message": message})
    request.session["_flashes"] = flashes


def pop_flashes(request: Request) -> list[dict[str, str]]:
    """Retrieve and clear queued flash notifications."""
    return list(request.session.pop("_flashes", []))


def safe_next_url(raw_next: str | None, fallback: str = "/") -> str:
    """Prevent open redirects by allowing only local relative paths."""
    if not raw_next:
        return fallback
    candidate = raw_next.strip()
    if candidate.startswith("/") and not candidate.startswith("//"):
        return candidate
    return fallback


def login_redirect(request: Request) -> RedirectResponse:
    """Redirect unauthenticated browser requests to /login preserving destination."""
    dest = request.url.path
    if request.url.query:
        dest = f"{dest}?{request.url.query}"
    return RedirectResponse(
        url=f"/login?next={quote(dest, safe='')}",
        status_code=303,
    )


def base_context(request: Request, user: dict[str, Any] | None, **extra: Any) -> dict[str, Any]:
    """Assemble shared Jinja2 template context."""
    ctx: dict[str, Any] = {
        "request": request,
        "current_user": user,
        "flashes": pop_flashes(request),
        "storage_mode": settings.storage_mode,
        "max_upload_mb": settings.max_upload_mb,
        "active_path": request.url.path,
    }
    ctx.update(extra)
    return ctx
