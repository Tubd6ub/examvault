"""FastAPI HTTP routes backed by Jinja2 templates and app.services."""

from __future__ import annotations

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from app.config import settings
from app.services import auth_service, exam_service, health_service
from app.services.exceptions import (
    AuthenticationRequiredError,
    NotFoundError,
    PermissionDeniedError,
    StorageError,
    ValidationError,
)
from app.web.deps import (
    add_flash,
    base_context,
    get_current_user,
    login_redirect,
    safe_next_url,
    templates,
)

router = APIRouter()


def _render_error(
    request: Request,
    status_code: int,
    title: str,
    message: str,
) -> HTMLResponse:
    user = get_current_user(request)
    return templates.TemplateResponse(
        request=request,
        name="error.html",
        context=base_context(
            request,
            user,
            status_code=status_code,
            error_title=title,
            error_message=message,
        ),
        status_code=status_code,
    )


# ---------------------------------------------------------------------------
# Health Check (JSON)
# ---------------------------------------------------------------------------
@router.get("/health")
def health() -> JSONResponse:
    ok, payload = health_service.check_health()
    return JSONResponse(content=payload, status_code=200 if ok else 503)


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------
@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str | None = Query(default=None)) -> Response:
    user = get_current_user(request)
    if user:
        return RedirectResponse(url=safe_next_url(next, "/"), status_code=303)
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context=base_context(
            request,
            None,
            next_url=safe_next_url(next, "/"),
            error=None,
            show_demo_hint=settings.seed_demo_users,
        ),
    )


@router.post("/login", response_class=HTMLResponse)
def login_submit(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    next_url: str = Form(default="/"),
) -> Response:
    user = auth_service.authenticate_user(username, password)
    if not user:
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context=base_context(
                request,
                None,
                next_url=safe_next_url(next_url, "/"),
                username_value=username,
                error="Invalid username or password.",
                show_demo_hint=settings.seed_demo_users,
            ),
            status_code=401,
        )

    request.session.clear()
    request.session["user_id"] = user["id"]
    add_flash(request, "success", f"Signed in as {user['username']} ({user['role']}).")
    return RedirectResponse(url=safe_next_url(next_url, "/"), status_code=303)


@router.post("/logout")
def logout(request: Request) -> RedirectResponse:
    request.session.clear()
    add_flash(request, "info", "You have been signed out.")
    return RedirectResponse(url="/", status_code=303)


# ---------------------------------------------------------------------------
# Workflow 2: Verified Archive (GET /)
# ---------------------------------------------------------------------------
@router.get("/", response_class=HTMLResponse)
def verified_archive(
    request: Request,
    course_code: str | None = Query(default=None),
    semester: str | None = Query(default=None),
    exam_type: str | None = Query(default=None),
    q: str | None = Query(default=None),
) -> HTMLResponse:
    user = get_current_user(request)
    exams = exam_service.search_exams(
        course_code=course_code,
        semester=semester,
        exam_type=exam_type,
        query=q,
        status="Verified",
    )
    filters = exam_service.get_archive_filter_options()
    return templates.TemplateResponse(
        request=request,
        name="archive.html",
        context=base_context(
            request,
            user,
            exams=exams,
            courses=filters["courses"],
            semesters=filters["semesters"],
            exam_types=filters["exam_types"],
            selected_course=(course_code or "").strip().upper(),
            selected_semester=(semester or "").strip(),
            selected_exam_type=(exam_type or "").strip(),
            search_query=(q or "").strip(),
        ),
    )


# ---------------------------------------------------------------------------
# Workflow 1: Submit Exam (GET /submit, GET/POST /exams/submit)
# ---------------------------------------------------------------------------
@router.get("/submit", response_class=HTMLResponse)
@router.get("/exams/submit", response_class=HTMLResponse)
def submit_exam_page(request: Request) -> Response:
    user = get_current_user(request)
    if not user:
        return login_redirect(request)

    return templates.TemplateResponse(
        request=request,
        name="submit.html",
        context=base_context(
            request,
            user,
            known_courses=exam_service.get_all_known_courses(),
            suggested_types=exam_service.SUGGESTED_EXAM_TYPES,
            form_data={},
            error=None,
        ),
    )


@router.post("/exams/submit", response_class=HTMLResponse)
async def submit_exam_action(
    request: Request,
    course_code: str = Form(...),
    semester: str = Form(...),
    exam_type: str = Form(...),
    display_name: str = Form(default=""),
    file: UploadFile = File(...),
) -> Response:
    user = get_current_user(request)
    if not user:
        return _render_error(
            request,
            401,
            "Sign in required",
            "Please sign in before uploading an exam PDF.",
        )

    content = await file.read(settings.max_upload_bytes + 1)
    form_data = {
        "course_code": course_code,
        "semester": semester,
        "exam_type": exam_type,
        "display_name": display_name,
    }

    try:
        exam = exam_service.submit_exam(
            actor=user,
            course_code=course_code,
            semester=semester,
            exam_type=exam_type,
            display_name=display_name,
            filename=file.filename,
            content_bytes=content,
        )
    except (ValidationError, StorageError) as exc:
        status_code = 400 if isinstance(exc, ValidationError) else 502
        return templates.TemplateResponse(
            request=request,
            name="submit.html",
            context=base_context(
                request,
                user,
                known_courses=exam_service.get_all_known_courses(),
                suggested_types=exam_service.SUGGESTED_EXAM_TYPES,
                form_data=form_data,
                error=str(exc),
            ),
            status_code=status_code,
        )

    add_flash(
        request,
        "success",
        f"Submitted {exam['display_name']} (#{exam['id']}) for review.",
    )
    return RedirectResponse(url="/my-submissions", status_code=303)


# ---------------------------------------------------------------------------
# Workflow 2: My Submissions (GET /my-submissions)
# ---------------------------------------------------------------------------
@router.get("/my-submissions", response_class=HTMLResponse)
def my_submissions(request: Request) -> Response:
    user = get_current_user(request)
    if not user:
        return login_redirect(request)

    submissions = exam_service.list_user_submissions(user["id"])
    return templates.TemplateResponse(
        request=request,
        name="my_submissions.html",
        context=base_context(
            request,
            user,
            submissions=submissions,
        ),
    )


# ---------------------------------------------------------------------------
# Workflow 1: Reviewer Queue & Metadata Reconciliation (GET /review, POST /review/{id})
# ---------------------------------------------------------------------------
@router.get("/review", response_class=HTMLResponse)
def review_queue(
    request: Request,
    status: str | None = Query(default=None),
) -> Response:
    user = get_current_user(request)
    if not user:
        return login_redirect(request)

    try:
        queue = exam_service.list_review_queue(actor=user, status_filter=status)
    except PermissionDeniedError as exc:
        return _render_error(request, 403, "Forbidden", str(exc))

    return templates.TemplateResponse(
        request=request,
        name="review.html",
        context=base_context(
            request,
            user,
            exams=queue["exams"],
            counts=queue["counts"],
            selected_status=queue["selected_status"],
            suggested_types=exam_service.SUGGESTED_EXAM_TYPES,
        ),
    )


@router.post("/review/{exam_id}")
def review_exam_action(
    request: Request,
    exam_id: int,
    course_code: str = Form(...),
    semester: str = Form(...),
    exam_type: str = Form(...),
    display_name: str = Form(...),
    status: str = Form(...),
    reviewer_note: str = Form(default=""),
) -> Response:
    user = get_current_user(request)
    if not user:
        return _render_error(
            request,
            401,
            "Sign in required",
            "Please sign in with a reviewer account.",
        )

    try:
        updated = exam_service.review_exam(
            actor=user,
            exam_id=exam_id,
            status=status,
            course_code=course_code,
            semester=semester,
            exam_type=exam_type,
            display_name=display_name,
            reviewer_note=reviewer_note,
        )
    except PermissionDeniedError as exc:
        return _render_error(request, 403, "Forbidden", str(exc))
    except NotFoundError as exc:
        return _render_error(request, 404, "Not found", str(exc))
    except ValidationError as exc:
        add_flash(request, "error", str(exc))
        return RedirectResponse(url="/review", status_code=303)

    add_flash(
        request,
        "success",
        f"Updated exam #{updated['id']} ({updated['display_name']}) to {updated['status']}.",
    )
    return RedirectResponse(url="/review", status_code=303)


# ---------------------------------------------------------------------------
# Workflow 1: Solution Revision & S3 Versioning
# ---------------------------------------------------------------------------
@router.post("/exams/{exam_id}/revise")
async def revise_exam_action(
    request: Request,
    exam_id: int,
    file: UploadFile = File(...),
    reviewer_note: str = Form(default=""),
) -> Response:
    user = get_current_user(request)
    if not user:
        return _render_error(
            request,
            401,
            "Sign in required",
            "Please sign in with a reviewer account.",
        )

    content = await file.read(settings.max_upload_bytes + 1)

    try:
        exam, version_id = exam_service.revise_exam_pdf(
            actor=user,
            exam_id=exam_id,
            filename=file.filename,
            content_bytes=content,
            reviewer_note=reviewer_note,
        )
    except PermissionDeniedError as exc:
        return _render_error(request, 403, "Forbidden", str(exc))
    except NotFoundError as exc:
        return _render_error(request, 404, "Not found", str(exc))
    except (ValidationError, StorageError) as exc:
        add_flash(request, "error", str(exc))
        return RedirectResponse(url=f"/exams/{exam_id}/versions", status_code=303)

    add_flash(
        request,
        "success",
        f"Uploaded new PDF revision for {exam['display_name']} (S3 VersionId: {version_id}).",
    )
    return RedirectResponse(url=f"/exams/{exam_id}/versions", status_code=303)


@router.get("/exams/{exam_id}/versions", response_class=HTMLResponse)
def exam_versions_page(request: Request, exam_id: int) -> Response:
    user = get_current_user(request)
    if not user:
        return login_redirect(request)

    try:
        exam, versions = exam_service.list_exam_versions(actor=user, exam_id=exam_id)
    except PermissionDeniedError as exc:
        return _render_error(request, 403, "Forbidden", str(exc))
    except NotFoundError as exc:
        return _render_error(request, 404, "Not found", str(exc))
    except StorageError as exc:
        return _render_error(request, 502, "Storage error", str(exc))

    return templates.TemplateResponse(
        request=request,
        name="versions.html",
        context=base_context(
            request,
            user,
            exam=exam,
            versions=versions,
        ),
    )


# ---------------------------------------------------------------------------
# Workflow 2: Controlled Presigned Download / Inline Preview
# ---------------------------------------------------------------------------
@router.get("/exams/{exam_id}/download")
def download_exam(
    request: Request,
    exam_id: int,
    version_id: str | None = Query(default=None),
    inline: bool = Query(default=False),
) -> Response:
    user = get_current_user(request)
    if not user:
        return login_redirect(request)

    try:
        _exam, presigned_url = exam_service.generate_exam_download_url(
            actor=user,
            exam_id=exam_id,
            version_id=version_id,
            inline=inline,
        )
    except AuthenticationRequiredError:
        return login_redirect(request)
    except PermissionDeniedError as exc:
        return _render_error(request, 403, "Forbidden", str(exc))
    except NotFoundError as exc:
        return _render_error(request, 404, "Not found", str(exc))
    except StorageError as exc:
        return _render_error(request, 502, "Storage error", str(exc))

    return RedirectResponse(url=presigned_url, status_code=302)
