"""Password hashing, filename sanitization, and PDF upload validation."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from pathlib import Path

from app.services.exceptions import ValidationError

PBKDF2_ALGORITHM = "sha256"
PBKDF2_ITERATIONS = 260_000
PBKDF2_PREFIX = "pbkdf2_sha256"

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_UNSAFE_FILENAME_RE = re.compile(r'["\\/:\*\?<>\|]+')
_MULTISPACE_RE = re.compile(r"\s+")


def hash_password(password: str) -> str:
    """Hash a password with PBKDF2-HMAC-SHA256 and a 16-byte random salt."""
    if not password:
        raise ValueError("Password must not be empty.")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        PBKDF2_ALGORITHM,
        password.encode("utf-8"),
        salt,
        PBKDF2_ITERATIONS,
    )
    return f"{PBKDF2_PREFIX}${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against a stored PBKDF2-HMAC-SHA256 hash."""
    try:
        prefix, iter_str, salt_hex, digest_hex = stored_hash.split("$", 3)
        if prefix != PBKDF2_PREFIX:
            return False
        iterations = int(iter_str)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except (ValueError, TypeError):
        return False

    actual = hashlib.pbkdf2_hmac(
        PBKDF2_ALGORITHM,
        password.encode("utf-8"),
        salt,
        iterations,
    )
    return hmac.compare_digest(actual, expected)


def sanitize_display_name(
    raw_name: str | None,
    fallback_filename: str = "document.pdf",
) -> str:
    """Produce a clean, header-safe PDF display filename."""
    candidate = (raw_name or "").strip()
    if not candidate:
        candidate = Path(fallback_filename or "document.pdf").name

    candidate = _CONTROL_CHARS_RE.sub("", candidate)
    candidate = _UNSAFE_FILENAME_RE.sub("_", candidate)
    candidate = _MULTISPACE_RE.sub(" ", candidate).strip(" .")

    if not candidate:
        candidate = "document.pdf"
    if not candidate.lower().endswith(".pdf"):
        candidate = f"{candidate}.pdf"

    if len(candidate) > 255:
        stem = candidate[:-4][:251].rstrip(" .")
        candidate = f"{stem or 'document'}.pdf"

    return candidate


def validate_pdf_upload(
    filename: str | None,
    content: bytes,
    max_bytes: int,
) -> None:
    """Enforce .pdf extension, %PDF- magic header, and size limit."""
    clean_name = (filename or "").strip()
    if not clean_name or not clean_name.lower().endswith(".pdf"):
        raise ValidationError("Only .pdf files are accepted.")

    if not content:
        raise ValidationError("Uploaded PDF file is empty.")

    if len(content) > max_bytes:
        max_mb = max_bytes // (1024 * 1024)
        raise ValidationError(f"File exceeds the maximum allowed size of {max_mb} MB.")

    if not content.startswith(b"%PDF-"):
        raise ValidationError(
            "Invalid PDF file: missing %PDF- header signature."
        )
