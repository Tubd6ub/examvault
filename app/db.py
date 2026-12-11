"""PostgreSQL 16 connection pool and idempotent schema initialization."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import settings

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    username VARCHAR(64) UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role VARCHAR(20) NOT NULL CHECK (role IN ('student', 'reviewer')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS exams (
    id SERIAL PRIMARY KEY,
    course_code VARCHAR(32) NOT NULL,
    semester VARCHAR(32) NOT NULL,
    exam_type VARCHAR(64) NOT NULL,
    display_name VARCHAR(255) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'Pending'
        CHECK (status IN ('Pending', 'Verified', 'Rejected')),
    reviewer_note TEXT NULL,
    s3_key VARCHAR(512) NOT NULL UNIQUE,
    submitted_by INTEGER NOT NULL REFERENCES users(id),
    reviewed_by INTEGER NULL REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_exams_status_course
    ON exams (status, course_code);

CREATE INDEX IF NOT EXISTS idx_exams_submitted_by
    ON exams (submitted_by);

CREATE INDEX IF NOT EXISTS idx_exams_created_at
    ON exams (created_at DESC);
"""

_pool: ConnectionPool | None = None


def get_pool() -> ConnectionPool:
    """Return (or lazily create) the global PostgreSQL connection pool."""
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            conninfo=settings.dsn,
            min_size=1,
            max_size=10,
            kwargs={"row_factory": dict_row, "connect_timeout": 5},
            # Fail fast (instead of hanging for 30 s) when PostgreSQL is down,
            # so /health and the Docker HEALTHCHECK report the outage promptly.
            timeout=5,
            open=True,
        )
    return _pool


def close_pool() -> None:
    """Close the global PostgreSQL connection pool gracefully."""
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


@contextmanager
def get_connection() -> Iterator[psycopg.Connection]:
    """Checkout a PostgreSQL connection from the pool."""
    pool = get_pool()
    with pool.connection() as conn:
        yield conn


def init_db() -> None:
    """Idempotently create required tables and indexes."""
    with get_connection() as conn:
        with conn.transaction():
            conn.execute(SCHEMA_SQL)


def ping_db() -> bool:
    """Verify PostgreSQL connectivity via SELECT 1."""
    with get_connection() as conn:
        row = conn.execute("SELECT 1 AS ok").fetchone()
        return bool(row and row.get("ok") == 1)
