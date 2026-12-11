"""Authentication and user lookup services."""

from __future__ import annotations

from typing import Any

from app.db import get_connection
from app.security import hash_password, verify_password

VALID_ROLES = {"student", "reviewer"}


def authenticate_user(username: str, password: str) -> dict[str, Any] | None:
    """Validate credentials and return a safe user dict (without password_hash)."""
    clean_username = (username or "").strip()
    if not clean_username or not password:
        return None

    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT id, username, password_hash, role, created_at
            FROM users
            WHERE username = %s
            """,
            (clean_username,),
        ).fetchone()

    if not row or not verify_password(password, row["password_hash"]):
        return None

    return {
        "id": row["id"],
        "username": row["username"],
        "role": row["role"],
        "created_at": row["created_at"],
    }


def get_user_by_id(user_id: int) -> dict[str, Any] | None:
    """Fetch a user by primary key (without password_hash)."""
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT id, username, role, created_at
            FROM users
            WHERE id = %s
            """,
            (user_id,),
        ).fetchone()
    return dict(row) if row else None


def create_user_if_missing(username: str, password: str, role: str) -> bool:
    """Idempotently insert a user; returns True if inserted, False if existing."""
    if role not in VALID_ROLES:
        raise ValueError(f"Invalid role: {role}")

    pw_hash = hash_password(password)
    with get_connection() as conn:
        with conn.transaction():
            row = conn.execute(
                """
                INSERT INTO users (username, password_hash, role)
                VALUES (%s, %s, %s)
                ON CONFLICT (username) DO NOTHING
                RETURNING id
                """,
                (username.strip(), pw_hash, role),
            ).fetchone()
    return row is not None
