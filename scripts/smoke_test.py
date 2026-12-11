#!/usr/bin/env python3
"""Automated end-to-end smoke test for ExamVault (local Floci or AWS EC2).

Verifies:
  1. GET /health returns 200 OK with PostgreSQL connected.
  2. Student login works and RBAC blocks student access to reviewer routes (403).
  3. Invalid (non-PDF) upload is rejected cleanly (400).
  4. Student submits a valid synthetic PDF (status = Pending).
  5. Reviewer logs in, previews PDF inline, edits metadata (Quiz 1 -> Quiz 2,
     renamed display_name, reviewer_note), and sets status = Verified.
  6. Reviewer uploads a revised PDF to the exact same immutable s3_key,
     producing 2 distinct S3 object versions.
  7. Student searches Verified Archive, downloads latest version via presigned
     URL (200 OK, %PDF- bytes matching v2, Content-Disposition filename check),
     and downloads previous version via ?version_id=... (matching v1 bytes).
  8. Student is blocked (403) from calling POST /exams/{id}/revise.
"""

from __future__ import annotations

import argparse
import html as html_lib
import http.cookiejar
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from generate_dummy_pdfs import generate_sample_pdfs


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Capture 3xx responses directly so we can inspect Location headers."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


class HttpSession:
    """Minimal stdlib HTTP client with cookie jar and multipart upload support."""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.cookies = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cookies),
            NoRedirectHandler(),
        )

    def request(
        self,
        method: str,
        path: str,
        data: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        url = f"{self.base_url}{path}" if path.startswith("/") else path
        req = urllib.request.Request(url, data=data, method=method)
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with self.opener.open(req, timeout=20) as resp:
                hdrs = {k.lower(): v for k, v in resp.headers.items()}
                return resp.status, hdrs, resp.read()
        except urllib.error.HTTPError as err:
            hdrs = {k.lower(): v for k, v in err.headers.items()}
            return err.code, hdrs, err.read()

    def get(self, path: str) -> tuple[int, dict[str, str], bytes]:
        return self.request("GET", path)

    def post_form(
        self,
        path: str,
        fields: dict[str, str],
    ) -> tuple[int, dict[str, str], bytes]:
        encoded = urllib.parse.urlencode(fields).encode("utf-8")
        return self.request(
            "POST",
            path,
            data=encoded,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )

    def post_multipart(
        self,
        path: str,
        fields: dict[str, str],
        file_field: str,
        filename: str,
        file_bytes: bytes,
        content_type: str = "application/pdf",
    ) -> tuple[int, dict[str, str], bytes]:
        boundary = f"----ExamVaultBoundary{uuid.uuid4().hex}"
        chunks: list[bytes] = []

        for key, value in fields.items():
            chunks.append(f"--{boundary}\r\n".encode("ascii"))
            chunks.append(
                f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode("utf-8")
            )
            chunks.append(value.encode("utf-8"))
            chunks.append(b"\r\n")

        chunks.append(f"--{boundary}\r\n".encode("ascii"))
        chunks.append(
            (
                f'Content-Disposition: form-data; name="{file_field}"; '
                f'filename="{filename}"\r\n'
                f"Content-Type: {content_type}\r\n\r\n"
            ).encode("utf-8")
        )
        chunks.append(file_bytes)
        chunks.append(f"\r\n--{boundary}--\r\n".encode("ascii"))

        body = b"".join(chunks)
        return self.request(
            "POST",
            path,
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )


def fetch_raw_url(url: str) -> tuple[int, dict[str, str], bytes]:
    """Fetch a presigned S3/Floci URL directly (without app cookies)."""
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, hdrs, resp.read()
    except urllib.error.HTTPError as err:
        hdrs = {k.lower(): v for k, v in err.headers.items()}
        return err.code, hdrs, err.read()


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        print(f"FAIL: {message}", file=sys.stderr)
        sys.exit(1)
    print(f"PASS: {message}")


def run_smoke_test(
    base_url: str,
    student_password: str = "StudentPass123!",
    reviewer_password: str = "ReviewerPass123!",
) -> None:
    repo_root = Path(__file__).resolve().parent.parent
    sample_dir = repo_root / "sample_pdfs"
    v1_path = sample_dir / "cse363_quiz1_solution_v1.pdf"
    v2_path = sample_dir / "cse363_quiz1_solution_v2.pdf"
    if not v1_path.exists() or not v2_path.exists():
        generate_sample_pdfs(sample_dir)

    v1_bytes = v1_path.read_bytes()
    v2_bytes = v2_path.read_bytes()

    # 1. Health check
    anon = HttpSession(base_url)
    status, _hdrs, body = anon.get("/health")
    assert_true(status == 200, f"GET /health returned 200 (got {status})")
    health_json = json.loads(body.decode("utf-8"))
    assert_true(
        health_json.get("status") == "ok" and health_json.get("db") == "connected",
        f"/health payload healthy: {health_json}",
    )

    # 2. Student login
    student = HttpSession(base_url)
    status, hdrs, _body = student.post_form(
        "/login",
        {"username": "student1", "password": student_password, "next_url": "/"},
    )
    assert_true(status == 303, f"Student login succeeded with 303 redirect (got {status})")

    # 3. RBAC check: student blocked on GET /review
    status, _hdrs, _body = student.get("/review")
    assert_true(status == 403, f"RBAC blocked student on GET /review with 403 (got {status})")

    # 4. Invalid file upload rejection
    status, _hdrs, body = student.post_multipart(
        "/exams/submit",
        {
            "course_code": "CSE363",
            "semester": "Fall 2026",
            "exam_type": "Quiz 1",
            "display_name": "bad_file.pdf",
        },
        file_field="file",
        filename="bad_file.pdf",
        file_bytes=b"NOT_A_REAL_PDF_FILE",
    )
    assert_true(
        status == 400 and b"%PDF-" in body,
        f"Server rejected spoofed PDF bytes with HTTP 400 (got {status})",
    )

    # 5. Student submits valid synthetic PDF (Pending)
    unique_tag = uuid.uuid4().hex[:6].upper()
    initial_display = f"CSE363_Fall2026_Quiz1_{unique_tag}.pdf"
    status, hdrs, _body = student.post_multipart(
        "/exams/submit",
        {
            "course_code": "cse363",
            "semester": "Fall 2026",
            "exam_type": "Quiz 1",
            "display_name": initial_display,
        },
        file_field="file",
        filename=v1_path.name,
        file_bytes=v1_bytes,
    )
    assert_true(
        status == 303 and hdrs.get("location") == "/my-submissions",
        f"Student upload redirected to /my-submissions (got {status} -> {hdrs.get('location')})",
    )

    status, _hdrs, body = student.get("/my-submissions")
    html = body.decode("utf-8")
    assert_true(
        status == 200 and initial_display in html and "Pending" in html,
        "Submitted exam appears in /my-submissions with status Pending",
    )

    match = re.search(
        rf'data-exam-id="(\d+)".*?{re.escape(initial_display)}',
        html,
        flags=re.DOTALL,
    )
    assert_true(match is not None, "Extracted created exam_id from /my-submissions")
    exam_id = int(match.group(1))
    print(f"INFO: Testing with created exam_id={exam_id}")

    # RBAC check: student blocked on POST /review/{exam_id}
    status, _hdrs, _body = student.post_form(
        f"/review/{exam_id}",
        {
            "course_code": "CSE363",
            "semester": "Fall 2026",
            "exam_type": "Quiz 2",
            "display_name": "unauthorized.pdf",
            "status": "Verified",
            "reviewer_note": "Attempted escalation",
        },
    )
    assert_true(
        status == 403,
        f"RBAC blocked student on POST /review/{exam_id} with 403 (got {status})",
    )

    # 6. Reviewer login
    reviewer = HttpSession(base_url)
    status, _hdrs, _body = reviewer.post_form(
        "/login",
        {"username": "reviewer1", "password": reviewer_password, "next_url": "/review"},
    )
    assert_true(status == 303, f"Reviewer login succeeded with 303 (got {status})")

    status, _hdrs, body = reviewer.get("/review")
    assert_true(
        status == 200 and initial_display in body.decode("utf-8"),
        "Reviewer sees pending submission in /review queue",
    )

    # 7. Reviewer inline preview check
    status, hdrs, _body = reviewer.get(f"/exams/{exam_id}/download?inline=1")
    assert_true(status == 302 and "location" in hdrs, "Inline preview returned 302 presigned URL")
    p_status, p_hdrs, p_body = fetch_raw_url(hdrs["location"])
    assert_true(
        p_status == 200
        and p_body.startswith(b"%PDF-")
        and "inline" in p_hdrs.get("content-disposition", "").lower(),
        f"Presigned inline preview succeeded (HTTP {p_status}, {len(p_body)} bytes)",
    )

    # 8. Reviewer edits metadata (Quiz 1 -> Quiz 2, new display_name, note, Verified)
    verified_display = f"CSE363_Fall2026_Quiz2_{unique_tag}.pdf"
    review_note = f"Reclassified Quiz 1 -> Quiz 2 and verified ({unique_tag})."
    status, hdrs, _body = reviewer.post_form(
        f"/review/{exam_id}",
        {
            "course_code": "CSE363",
            "semester": "Fall 2026",
            "exam_type": "Quiz 2",
            "display_name": verified_display,
            "status": "Verified",
            "reviewer_note": review_note,
        },
    )
    assert_true(
        status == 303 and hdrs.get("location") == "/review",
        f"Reviewer reconciled metadata and verified exam #{exam_id}",
    )

    # 9. Reviewer uploads revised PDF to the exact same immutable s3_key
    status, hdrs, _body = reviewer.post_multipart(
        f"/exams/{exam_id}/revise",
        {"reviewer_note": f"{review_note} Uploaded corrected v2 PDF."},
        file_field="file",
        filename=v2_path.name,
        file_bytes=v2_bytes,
    )
    assert_true(
        status == 303 and hdrs.get("location") == f"/exams/{exam_id}/versions",
        f"Reviewer revised PDF on exam #{exam_id} -> redirected to versions page",
    )

    # 10. Verify 2 S3 versions exist in version history
    status, _hdrs, body = reviewer.get(f"/exams/{exam_id}/versions")
    versions_html = body.decode("utf-8")
    assert_true(status == 200, f"GET /exams/{exam_id}/versions returned 200")
    version_links = re.findall(
        rf'/exams/{exam_id}/download\?version_id=([^"&]+)',
        versions_html,
    )
    # Deduplicate while preserving order (latest first, previous second)
    unique_versions = list(dict.fromkeys(version_links))
    assert_true(
        len(unique_versions) >= 2,
        f"S3 Versioning recorded {len(unique_versions)} distinct versions: {unique_versions}",
    )
    latest_version_id, previous_version_id = unique_versions[0], unique_versions[1]

    # 11. Student RBAC check on POST /exams/{exam_id}/revise
    status, _hdrs, _body = student.post_multipart(
        f"/exams/{exam_id}/revise",
        {"reviewer_note": "Unauthorized student revise"},
        file_field="file",
        filename=v2_path.name,
        file_bytes=v2_bytes,
    )
    assert_true(
        status == 403,
        f"RBAC blocked student on POST /exams/{exam_id}/revise with 403 (got {status})",
    )

    # 12. Student searches Verified Archive for reconciled exam
    query_str = urllib.parse.urlencode(
        {"course_code": "CSE363", "exam_type": "Quiz 2"}
    )
    status, _hdrs, body = student.get(f"/?{query_str}")
    archive_html = html_lib.unescape(body.decode("utf-8"))
    assert_true(
        status == 200 and verified_display in archive_html and review_note in archive_html,
        "Verified Archive search returned reconciled Quiz 2 exam and reviewer note",
    )

    # 13. Student downloads latest version via presigned URL
    status, hdrs, _body = student.get(f"/exams/{exam_id}/download")
    assert_true(status == 302 and "location" in hdrs, "Download returned 302 presigned URL")
    dl_url = hdrs["location"]
    dl_status, dl_hdrs, dl_bytes = fetch_raw_url(dl_url)
    content_disp = dl_hdrs.get("content-disposition", "")
    assert_true(
        dl_status == 200 and dl_bytes.startswith(b"%PDF-") and dl_bytes == v2_bytes,
        f"Presigned latest download returned 200 OK with exact v2 PDF bytes ({len(dl_bytes)} B)",
    )
    assert_true(
        "attachment" in content_disp.lower() and verified_display in content_disp,
        f"Content-Disposition carries renamed filename ({content_disp})",
    )

    # 14. Student downloads previous S3 version via ?version_id=...
    status, hdrs, _body = student.get(
        f"/exams/{exam_id}/download?version_id={urllib.parse.quote(previous_version_id)}"
    )
    assert_true(status == 302 and "location" in hdrs, "Previous version download returned 302")
    prev_status, _prev_hdrs, prev_bytes = fetch_raw_url(hdrs["location"])
    assert_true(
        prev_status == 200 and prev_bytes == v1_bytes,
        f"Previous S3 version ({previous_version_id}) returned exact v1 PDF bytes ({len(prev_bytes)} B)",
    )

    print("\nALL EXAMVAULT SMOKE TESTS PASSED.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run ExamVault end-to-end smoke tests.")
    parser.add_argument(
        "--base-url",
        default="http://localhost:8000",
        help="Base URL of ExamVault (default: http://localhost:8000)",
    )
    parser.add_argument(
        "--student-password",
        default=os.getenv("DEMO_STUDENT1_PASSWORD") or "StudentPass123!",
        help="Password for student1 (default: $DEMO_STUDENT1_PASSWORD or the local demo password)",
    )
    parser.add_argument(
        "--reviewer-password",
        default=os.getenv("DEMO_REVIEWER1_PASSWORD") or "ReviewerPass123!",
        help="Password for reviewer1 (default: $DEMO_REVIEWER1_PASSWORD or the local demo password)",
    )
    args = parser.parse_args()
    run_smoke_test(args.base_url, args.student_password, args.reviewer_password)


if __name__ == "__main__":
    main()
