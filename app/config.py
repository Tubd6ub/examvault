"""Centralized environment configuration for ExamVault."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _optional_env(name: str) -> str | None:
    raw = os.getenv(name, "").strip()
    return raw if raw else None


def _bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    # Unset or empty (e.g. `${VAR:-}` in Compose) means "use the default".
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    app_env: str
    session_secret: str
    seed_demo_users: bool

    postgres_host: str
    postgres_port: int
    postgres_db: str
    postgres_user: str
    postgres_password: str
    database_url: str | None

    aws_region: str
    s3_bucket_name: str
    aws_endpoint_url: str | None
    aws_public_endpoint_url: str | None
    presigned_url_expires_seconds: int
    max_upload_mb: int
    session_cookie_secure: bool = False

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def dsn(self) -> str:
        if self.database_url:
            return self.database_url
        return (
            f"postgresql://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def storage_mode(self) -> str:
        return "floci" if self.aws_endpoint_url else "aws-s3"

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"


# Publicly known placeholder values (they appear in this repository). They are
# fine for local development but must never protect a public deployment.
DEFAULT_SESSION_SECRET = "dev-only-change-in-production"
INSECURE_SESSION_SECRETS = {
    DEFAULT_SESSION_SECRET,
    "replace-with-a-strong-random-session-secret",
}
INSECURE_DB_PASSWORDS = {
    "examvault_dev_change_me",
    "replace-with-strong-db-password",
}
MIN_SESSION_SECRET_LENGTH = 32


def validate_production_settings(cfg: Settings) -> None:
    """Refuse to start a production deployment that still uses public defaults.

    Anyone who knows SESSION_SECRET can forge a signed session cookie and act as
    any user (including a reviewer), so a placeholder secret on a public EC2
    instance is a full authentication bypass.
    """
    if not cfg.is_production:
        return

    problems: list[str] = []
    if (
        cfg.session_secret in INSECURE_SESSION_SECRETS
        or len(cfg.session_secret) < MIN_SESSION_SECRET_LENGTH
    ):
        problems.append(
            "SESSION_SECRET is a placeholder or shorter than "
            f"{MIN_SESSION_SECRET_LENGTH} characters. Generate one with: "
            'python3 -c "import secrets; print(secrets.token_urlsafe(48))"'
        )
    if not cfg.database_url and cfg.postgres_password in INSECURE_DB_PASSWORDS:
        problems.append("POSTGRES_PASSWORD is still a placeholder value.")

    if problems:
        raise RuntimeError(
            "Refusing to start with APP_ENV=production: "
            + " ".join(problems)
            + " Set these in .env (see .env.example)."
        )


def load_settings() -> Settings:
    app_env = os.getenv("APP_ENV", "development").strip()
    return Settings(
        app_env=app_env,
        session_secret=os.getenv("SESSION_SECRET", DEFAULT_SESSION_SECRET),
        seed_demo_users=_bool_env(
            "SEED_DEMO_USERS",
            default=app_env.lower() != "production",
        ),
        postgres_host=os.getenv("POSTGRES_HOST", "db").strip(),
        postgres_port=int(os.getenv("POSTGRES_PORT", "5432")),
        postgres_db=os.getenv("POSTGRES_DB", "examvault").strip(),
        postgres_user=os.getenv("POSTGRES_USER", "examvault").strip(),
        postgres_password=os.getenv("POSTGRES_PASSWORD", "examvault_dev_change_me"),
        database_url=_optional_env("DATABASE_URL"),
        aws_region=os.getenv("AWS_REGION", "us-east-1").strip(),
        s3_bucket_name=os.getenv("S3_BUCKET_NAME", "examvault-local-bucket").strip(),
        aws_endpoint_url=_optional_env("AWS_ENDPOINT_URL"),
        aws_public_endpoint_url=_optional_env("AWS_PUBLIC_ENDPOINT_URL"),
        presigned_url_expires_seconds=int(
            os.getenv("PRESIGNED_URL_EXPIRES_SECONDS", "120")
        ),
        max_upload_mb=int(os.getenv("MAX_UPLOAD_MB", "5")),
        session_cookie_secure=_bool_env("SESSION_COOKIE_SECURE", default=False),
    )


settings = load_settings()
