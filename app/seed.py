"""Idempotent demo user seed script (synthetic accounts only).

Run manually if needed:
    python -m app.seed
"""

from __future__ import annotations

import logging
import os

from app.config import settings
from app.db import close_pool, init_db
from app.services.auth_service import create_user_if_missing

logger = logging.getLogger(__name__)

PUBLIC_DEMO_PASSWORDS = {"StudentPass123!", "ReviewerPass123!"}

# (username, password env var, public default password, role)
_DEMO_ACCOUNTS: list[tuple[str, str, str, str]] = [
    ("student1", "DEMO_STUDENT1_PASSWORD", "StudentPass123!", "student"),
    ("student2", "DEMO_STUDENT2_PASSWORD", "StudentPass123!", "student"),
    ("reviewer1", "DEMO_REVIEWER1_PASSWORD", "ReviewerPass123!", "reviewer"),
]


def _demo_users() -> list[tuple[str, str, str]]:
    return [
        (username, os.getenv(env_var, "").strip() or default_pw, role)
        for username, env_var, default_pw, role in _DEMO_ACCOUNTS
    ]


# Kept for backwards compatibility with code that imports DEMO_USERS.
DEMO_USERS: list[tuple[str, str, str]] = _demo_users()


def seed_demo_users() -> int:
    """Insert demo accounts if absent. Returns count of newly created users.

    On a production (public) deployment, an account is only seeded when its
    password was overridden via DEMO_*_PASSWORD: the default passwords are
    published in the README, so seeding them would let anyone sign in as a
    reviewer.
    """
    created = 0
    for username, password, role in _demo_users():
        if settings.is_production and password in PUBLIC_DEMO_PASSWORDS:
            logger.warning(
                "Skipping demo user '%s': its password is the public default. "
                "Set a custom DEMO_*_PASSWORD in .env to seed it in production.",
                username,
            )
            continue
        if create_user_if_missing(username=username, password=password, role=role):
            created += 1
            logger.info("Seeded demo user '%s' (role=%s)", username, role)
    return created


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    init_db()
    try:
        created = seed_demo_users()
        logger.info("Seed complete (%d new demo accounts created).", created)
    finally:
        close_pool()


if __name__ == "__main__":
    main()
