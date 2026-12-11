"""Core exam archive business logic (decoupled from Jinja2/HTTP routes).

Designed so future integrations (such as an optional MCP server exposing
`search_exams`, `check_solution_status`, and `request_solution_review`) can
call these service functions directly without rewriting core application logic.
"""

from __future__ import annotations

from typing import Any

from app.config import settings
from app.db import get_connection
from app.s3_client import S3StorageClient, s3_client
from app.security import sanitize_display_name, validate_pdf_upload
from app.services.exceptions import (
    AuthenticationRequiredError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)

VALID_STATUSES = {"Pending", "Verified", "Rejected"}
SUGGESTED_EXAM_TYPES = [
    "Quiz 1",
    "Quiz 2",
    "Midterm",
    "Final",
    "Solution Key",
    "Practice Exam",
]

_EXAM_SELECT_SQL = """
SELECT
    e.id,
    e.course_code,
    e.semester,
    e.exam_type,
    e.display_name,
    e.status,
    e.reviewer_note,
    e.s3_key,
    e.submitted_by,
    e.reviewed_by,
    e.created_at,
    e.updated_at,
    u_sub.username AS submitted_by_username,
    u_rev.username AS reviewed_by_username
FROM exams e
JOIN users u_sub ON u_sub.id = e.submitted_by
LEFT JOIN users u_rev ON u_rev.id = e.reviewed_by
"""


def _normalize_course_code(raw: str | None) -> str:
    code = (raw or "").strip().upper()
    if not code:
        raise ValidationError("Course code is required (for example, CSE363).")
    if len(code) > 32:
        raise ValidationError("Course code must be 32 characters or fewer.")
    return code


def _normalize_short_text(raw: str | None, field_label: str, max_len: int) -> str:
    value = (raw or "").strip()
    if not value:
        raise ValidationError(f"{field_label} is required.")
    if len(value) > max_len:
        raise ValidationError(f"{field_label} must be {max_len} characters or fewer.")
    return value


def _ensure_authenticated(actor: dict[str, Any] | None) -> dict[str, Any]:
    if not actor:
        raise AuthenticationRequiredError("Sign in is required to perform this action.")
    return actor


def _ensure_reviewer(actor: dict[str, Any] | None) -> dict[str, Any]:
    user = _ensure_authenticated(actor)
    if user.get("role") != "reviewer":
        raise PermissionDeniedError("Reviewer permissions are required for this action.")
    return user


def _ensure_can_read_exam(actor: dict[str, Any] | None, exam: dict[str, Any]) -> None:
    user = _ensure_authenticated(actor)
    if user.get("role") == "reviewer":
        return
    if exam["status"] == "Verified" or exam["submitted_by"] == user["id"]:
        return
    raise PermissionDeniedError(
        "Students may only access Verified exams or their own submissions."
    )


def search_exams(
    course_code: str | None = None,
    semester: str | None = None,
    exam_type: str | None = None,
    query: str | None = None,
    status: str = "Verified",
) -> list[dict[str, Any]]:
    """Search exams (defaulting to Verified archive entries)."""
    clauses = ["e.status = %s"]
    params: list[Any] = [status]

    if course_code and course_code.strip():
        clauses.append("e.course_code = %s")
        params.append(course_code.strip().upper())

    if semester and semester.strip():
        clauses.append("e.semester = %s")
        params.append(semester.strip())

    if exam_type and exam_type.strip():
        clauses.append("e.exam_type = %s")
        params.append(exam_type.strip())

    if query and query.strip():
        like_term = f"%{query.strip()}%"
        clauses.append(
            "(e.course_code ILIKE %s OR e.semester ILIKE %s "
            "OR e.exam_type ILIKE %s OR e.display_name ILIKE %s)"
        )
        params.extend([like_term, like_term, like_term, like_term])

    where_sql = " AND ".join(clauses)
    sql = f"{_EXAM_SELECT_SQL} WHERE {where_sql} ORDER BY e.updated_at DESC, e.id DESC"

    with get_connection() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def check_solution_status(
    exam_id: int | None = None,
    course_code: str | None = None,
    semester: str | None = None,
    exam_type: str | None = None,
    actor: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Return status metadata for one exam or matching course/semester/type entries.

    Bonus-ready service helper for future status queries and MCP tooling.
    """
    if exam_id is not None:
        exam = get_exam_by_id(exam_id)
        if actor is not None:
            _ensure_can_read_exam(actor, exam)
        elif exam["status"] != "Verified":
            raise PermissionDeniedError("Only Verified exams are visible anonymously.")
        return [exam]

    clauses: list[str] = []
    params: list[Any] = []

    if actor is None:
        clauses.append("e.status = 'Verified'")
    elif actor.get("role") != "reviewer":
        clauses.append("(e.status = 'Verified' OR e.submitted_by = %s)")
        params.append(actor["id"])

    if course_code and course_code.strip():
        clauses.append("e.course_code = %s")
        params.append(course_code.strip().upper())
    if semester and semester.strip():
        clauses.append("e.semester = %s")
        params.append(semester.strip())
    if exam_type and exam_type.strip():
        clauses.append("e.exam_type = %s")
        params.append(exam_type.strip())

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"{_EXAM_SELECT_SQL} {where_sql} ORDER BY e.updated_at DESC, e.id DESC"

    with get_connection() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def get_archive_filter_options() -> dict[str, list[str]]:
    """Return distinct course codes, semesters, and exam types for Verified exams."""
    with get_connection() as conn:
        courses = [
            row["course_code"]
            for row in conn.execute(
                """
                SELECT DISTINCT course_code
                FROM exams
                WHERE status = 'Verified'
                ORDER BY course_code ASC
                """
            ).fetchall()
        ]
        semesters = [
            row["semester"]
            for row in conn.execute(
                """
                SELECT DISTINCT semester
                FROM exams
                WHERE status = 'Verified'
                ORDER BY semester DESC
                """
            ).fetchall()
        ]
        exam_types = [
            row["exam_type"]
            for row in conn.execute(
                """
                SELECT DISTINCT exam_type
                FROM exams
                WHERE status = 'Verified'
                ORDER BY exam_type ASC
                """
            ).fetchall()
        ]

    return {
        "courses": courses,
        "semesters": semesters,
        "exam_types": exam_types,
    }


def get_all_known_courses() -> list[str]:
    """Return distinct course codes across all exams to assist submission forms."""
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT DISTINCT course_code FROM exams ORDER BY course_code ASC"
        ).fetchall()
    return [row["course_code"] for row in rows]


def get_exam_by_id(exam_id: int) -> dict[str, Any]:
    """Fetch a single exam record with submitter and reviewer usernames."""
    with get_connection() as conn:
        row = conn.execute(
            f"{_EXAM_SELECT_SQL} WHERE e.id = %s",
            (exam_id,),
        ).fetchone()
    if not row:
        raise NotFoundError(f"Exam #{exam_id} was not found.")
    return dict(row)


def list_user_submissions(user_id: int) -> list[dict[str, Any]]:
    """Return all exams submitted by the specified user across all statuses."""
    sql = f"{_EXAM_SELECT_SQL} WHERE e.submitted_by = %s ORDER BY e.created_at DESC, e.id DESC"
    with get_connection() as conn:
        rows = conn.execute(sql, (user_id,)).fetchall()
    return [dict(r) for r in rows]


def list_review_queue(
    actor: dict[str, Any] | None,
    status_filter: str | None = None,
) -> dict[str, Any]:
    """Return exams for the reviewer queue along with per-status counts."""
    _ensure_reviewer(actor)

    selected_status = (status_filter or "").strip()
    if selected_status and selected_status not in VALID_STATUSES:
        selected_status = ""

    with get_connection() as conn:
        count_rows = conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM exams GROUP BY status"
        ).fetchall()
        counts = {"Pending": 0, "Verified": 0, "Rejected": 0}
        for row in count_rows:
            if row["status"] in counts:
                counts[row["status"]] = int(row["cnt"])
        counts["All"] = sum(counts.values())

        if selected_status:
            rows = conn.execute(
                f"{_EXAM_SELECT_SQL} WHERE e.status = %s "
                "ORDER BY e.updated_at DESC, e.id DESC",
                (selected_status,),
            ).fetchall()
        else:
            rows = conn.execute(
                f"{_EXAM_SELECT_SQL} "
                "ORDER BY CASE e.status "
                "WHEN 'Pending' THEN 0 WHEN 'Verified' THEN 1 ELSE 2 END, "
                "e.updated_at DESC, e.id DESC"
            ).fetchall()

    return {
        "exams": [dict(r) for r in rows],
        "counts": counts,
        "selected_status": selected_status,
    }


def submit_exam(
    actor: dict[str, Any] | None,
    course_code: str,
    semester: str,
    exam_type: str,
    display_name: str,
    filename: str | None,
    content_bytes: bytes,
    storage: S3StorageClient = s3_client,
) -> dict[str, Any]:
    """Validate and create a Pending exam row, uploading the PDF privately to S3.

    If the S3 upload fails, the enclosing PostgreSQL transaction rolls back so no
    orphaned database row is committed.
    """
    user = _ensure_authenticated(actor)

    norm_course = _normalize_course_code(course_code)
    norm_semester = _normalize_short_text(semester, "Semester", 32)
    norm_exam_type = _normalize_short_text(exam_type, "Exam type", 64)
    validate_pdf_upload(filename, content_bytes, settings.max_upload_bytes)
    safe_display = sanitize_display_name(
        display_name,
        fallback_filename=filename or "document.pdf",
    )

    with get_connection() as conn:
        with conn.transaction():
            seq_row = conn.execute(
                "SELECT nextval(pg_get_serial_sequence('exams', 'id')) AS id"
            ).fetchone()
            exam_id = int(seq_row["id"])
            immutable_s3_key = f"exams/{exam_id}/document.pdf"

            inserted = conn.execute(
                """
                INSERT INTO exams (
                    id,
                    course_code,
                    semester,
                    exam_type,
                    display_name,
                    status,
                    s3_key,
                    submitted_by
                )
                VALUES (%s, %s, %s, %s, %s, 'Pending', %s, %s)
                RETURNING id
                """,
                (
                    exam_id,
                    norm_course,
                    norm_semester,
                    norm_exam_type,
                    safe_display,
                    immutable_s3_key,
                    user["id"],
                ),
            ).fetchone()

            # Upload inside the uncommitted transaction: any S3 failure rolls back DB.
            storage.upload_pdf(immutable_s3_key, content_bytes)

    return get_exam_by_id(int(inserted["id"]))


def review_exam(
    actor: dict[str, Any] | None,
    exam_id: int,
    status: str,
    course_code: str,
    semester: str,
    exam_type: str,
    display_name: str,
    reviewer_note: str | None = None,
) -> dict[str, Any]:
    """Update exam metadata and review status in PostgreSQL without altering s3_key."""
    reviewer = _ensure_reviewer(actor)
    existing = get_exam_by_id(exam_id)

    clean_status = (status or "").strip()
    if clean_status not in VALID_STATUSES:
        raise ValidationError("Status must be Pending, Verified, or Rejected.")

    norm_course = _normalize_course_code(course_code)
    norm_semester = _normalize_short_text(semester, "Semester", 32)
    norm_exam_type = _normalize_short_text(exam_type, "Exam type", 64)
    safe_display = sanitize_display_name(
        display_name,
        fallback_filename=existing["display_name"],
    )
    clean_note = (reviewer_note or "").strip() or None

    with get_connection() as conn:
        with conn.transaction():
            conn.execute(
                """
                UPDATE exams
                SET course_code = %s,
                    semester = %s,
                    exam_type = %s,
                    display_name = %s,
                    status = %s,
                    reviewer_note = %s,
                    reviewed_by = %s,
                    updated_at = NOW()
                WHERE id = %s
                """,
                (
                    norm_course,
                    norm_semester,
                    norm_exam_type,
                    safe_display,
                    clean_status,
                    clean_note,
                    reviewer["id"],
                    exam_id,
                ),
            )

    return get_exam_by_id(exam_id)


def revise_exam_pdf(
    actor: dict[str, Any] | None,
    exam_id: int,
    filename: str | None,
    content_bytes: bytes,
    reviewer_note: str | None = None,
    storage: S3StorageClient = s3_client,
) -> tuple[dict[str, Any], str]:
    """Upload a revised PDF to the exact same immutable s3_key to trigger S3 Versioning."""
    reviewer = _ensure_reviewer(actor)
    exam = get_exam_by_id(exam_id)

    validate_pdf_upload(filename, content_bytes, settings.max_upload_bytes)

    version_id = storage.upload_pdf(exam["s3_key"], content_bytes)

    clean_note = (reviewer_note or "").strip()
    with get_connection() as conn:
        with conn.transaction():
            if clean_note:
                conn.execute(
                    """
                    UPDATE exams
                    SET reviewer_note = %s,
                        reviewed_by = %s,
                        updated_at = NOW()
                    WHERE id = %s
                    """,
                    (clean_note, reviewer["id"], exam_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE exams
                    SET reviewed_by = %s,
                        updated_at = NOW()
                    WHERE id = %s
                    """,
                    (reviewer["id"], exam_id),
                )

    return get_exam_by_id(exam_id), version_id


def list_exam_versions(
    actor: dict[str, Any] | None,
    exam_id: int,
    storage: S3StorageClient = s3_client,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return the exam metadata and all S3 object versions for its immutable s3_key."""
    exam = get_exam_by_id(exam_id)
    _ensure_can_read_exam(actor, exam)
    versions = storage.list_versions(exam["s3_key"])
    return exam, versions


def generate_exam_download_url(
    actor: dict[str, Any] | None,
    exam_id: int,
    version_id: str | None = None,
    inline: bool = False,
    storage: S3StorageClient = s3_client,
) -> tuple[dict[str, Any], str]:
    """Verify access permissions and return a short-lived S3 presigned URL."""
    exam = get_exam_by_id(exam_id)
    _ensure_can_read_exam(actor, exam)
    url = storage.generate_presigned_download_url(
        s3_key=exam["s3_key"],
        display_name=exam["display_name"],
        version_id=version_id,
        inline=inline,
    )
    return exam, url
