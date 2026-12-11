#!/usr/bin/env python3
"""Pure-Python synthetic PDF generator (zero external dependencies).

Creates 3 valid PDF 1.4 documents under sample_pdfs/ for local testing and
AWS verification:
  - sample_pdfs/cse363_quiz1_exam.pdf
  - sample_pdfs/cse363_quiz1_solution_v1.pdf
  - sample_pdfs/cse363_quiz1_solution_v2.pdf
"""

from __future__ import annotations

from pathlib import Path


def _escape_pdf_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_pdf_bytes(title: str, lines: list[str]) -> bytes:
    """Assemble a minimal, standards-compliant single-page PDF 1.4 document."""
    commands = [
        "BT",
        "/F1 18 Tf",
        "54 740 Td",
        f"({_escape_pdf_text(title)}) Tj",
        "/F1 11 Tf",
        "0 -28 Td",
        "16 TL",
    ]
    for line in lines:
        commands.append(f"({_escape_pdf_text(line)}) Tj T*")
    commands.append("ET")
    stream_bytes = ("\n".join(commands) + "\n").encode("latin-1")

    objects: list[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n"
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\n"
            b"endobj\n"
        ),
        (
            b"4 0 obj\n"
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\n"
            b"endobj\n"
        ),
        (
            f"5 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"endstream\nendobj\n"
        ),
    ]

    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]

    for obj in objects:
        offsets.append(len(output))
        output.extend(obj)

    xref_offset = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))

    trailer = (
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n"
    )
    output.extend(trailer.encode("ascii"))
    return bytes(output)


def generate_sample_pdfs(output_dir: Path | None = None) -> list[Path]:
    """Generate the 3 synthetic test PDFs in sample_pdfs/."""
    repo_root = Path(__file__).resolve().parent.parent
    target_dir = output_dir or (repo_root / "sample_pdfs")
    target_dir.mkdir(parents=True, exist_ok=True)

    documents: dict[str, tuple[str, list[str]]] = {
        "cse363_quiz1_exam.pdf": (
            "CSE363 Cloud Computing - Quiz 1 (Synthetic Sample)",
            [
                "Semester: Fall 2026 | ExamVault Synthetic Test Artifact",
                "",
                "Question 1 (10 pts):",
                "Explain why relational database data belongs on Amazon EBS while",
                "immutable PDF exam files belong in a private versioned Amazon S3 bucket.",
                "",
                "Question 2 (10 pts):",
                "Why should PostgreSQL (TCP 5432) never be exposed in the EC2 Security Group",
                "or Docker Compose host port mappings?",
                "",
                "Question 3 (10 pts):",
                "How do short-lived S3 Presigned URLs protect private objects?",
            ],
        ),
        "cse363_quiz1_solution_v1.pdf": (
            "CSE363 Cloud Computing - Quiz 1 Solution (Version 1 Draft)",
            [
                "Semester: Fall 2026 | Revision: v1 (Initial Student Submission)",
                "",
                "Solution 1:",
                "EBS provides low-latency POSIX block storage required by PostgreSQL WAL",
                "and data files. S3 provides durable object storage with built-in versioning.",
                "",
                "Solution 2:",
                "Keep PostgreSQL bound exclusively to the internal Docker bridge network",
                "so only the API container can connect over examvault_net.",
                "",
                "Note: Draft solution v1 awaiting reviewer verification.",
            ],
        ),
        "cse363_quiz1_solution_v2.pdf": (
            "CSE363 Cloud Computing - Quiz 1/2 Solution (Version 2 Verified)",
            [
                "Semester: Fall 2026 | Revision: v2 (Reviewer Corrected & Verified)",
                "",
                "Solution 1 (Expanded):",
                "EBS gp3 mounted at /mnt/ebs/pgdata survives container recreation and 4-hour",
                "AWS Academy Learner Lab EC2 stops, and supports point-in-time EBS Snapshots.",
                "Private Amazon S3 with Block Public Access and Versioning preserves every",
                "revision uploaded under the immutable exams/{id}/document.pdf object key.",
                "",
                "Solution 2 (Defense in Depth):",
                "PostgreSQL port 5432 is omitted from both compose.yaml host ports and the",
                "EC2 Security Group inbound rules.",
                "",
                "Solution 3 (Presigned URLs):",
                "The backend verifies RBAC permissions and signs a 120-second SigV4 URL",
                "with ResponseContentDisposition so downloads use the clean display name.",
            ],
        ),
    }

    written: list[Path] = []
    for filename, (title, lines) in documents.items():
        path = target_dir / filename
        pdf_bytes = build_pdf_bytes(title, lines)
        path.write_bytes(pdf_bytes)
        written.append(path)
        print(f"Generated {path} ({len(pdf_bytes)} bytes)")

    return written


if __name__ == "__main__":
    generate_sample_pdfs()
