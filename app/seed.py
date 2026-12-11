"""Idempotent demo user seed script (synthetic accounts only).

Run manually if needed:
    python -m app.seed
"""

from __future__ import annotations

import logging
import os

from app.db import close_pool, init_db
from app.services.auth_service import create_user_if_missing

logger = logging.getLogger(__name__)

DEMO_USERS: list[tuple[str, str, str]] = [
    (
        "student1",
        os.getenv("DEMO_STUDENT1_PASSWORD", "StudentPass123!"),
        "student",
    ),
    (
        "student2",
        os.getenv("DEMO_STUDENT2_PASSWORD", "StudentPass123!"),
        "student",
    ),
    (
        "reviewer1",
        os.getenv("DEMO_REVIEWER1_PASSWORD", "ReviewerPass123!"),
        "reviewer",
    ),
]


def seed_demo_users() -> int:
    """Insert demo accounts if absent. Returns count of newly created users."""
    created = 0
    for username, password, role in DEMO_USERS:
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
