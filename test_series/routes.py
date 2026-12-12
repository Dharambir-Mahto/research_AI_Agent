"""
Django API Routes for UPSC Subject-Wise AI Test Series.
"""
import json
import asyncio
import os
import secrets
import urllib.parse
import urllib.request
from django.shortcuts import render, redirect
from django.http import JsonResponse, HttpResponseBadRequest, Http404, FileResponse
from django.views.decorators.csrf import csrf_exempt

from test_series.models import UPSC_SUBJECTS, EXAM_SERIES_REGISTRY
from test_series.candidate_auth import (
    get_authenticated_candidate,
    set_candidate_cookie,
    clear_candidate_cookie,
    signup_candidate,
    login_candidate,
    send_email_otp,
    verify_email_otp,
    gmail_auth_candidate,
    list_candidate_pdfs,
    save_candidate_pdf,
    resolve_candidate_pdf_path,
    delete_candidate_pdf,
    list_all_candidates,
    delete_candidate_by_id,
)
from test_series.admin_config import (
    load_admin_config,
    save_admin_config,
    verify_admin_credentials,
    get_all_subjects_merged,
    get_all_courses_merged,
)
from test_series.services.vector_store_service import get_subject_stats, clear_subject_chunks
from test_series.services.mcq_generation_service import MissingPYQDataError
from test_series.services.pdf_ingestion_service import (
    load_manifest,
    ingest_subject_documents,
    ingest_all_upsc_subjects,
    UPSC_ROOT
)
from test_series.services.test_session_service import (
    start_test_session,
    start_mock_test_session,
    get_or_generate_question,
    record_user_answer,
    submit_test_session,
    get_test_results,
    get_session,
    get_all_sessions_summary,
    delete_sessions_for_user,
)
from test_series.services.weekly_contest_service import (
    create_weekly_contest,
    list_all_contests_admin,
    list_contests_for_candidate,
    perform_admin_contest_action,
    dismiss_contest_for_candidate,
    start_contest_for_candidate,
    submit_contest_for_candidate,
    get_contest_leaderboard,
    resolve_contest_banner_path,
    remove_candidate_from_contests,
)
from test_series.services.advertisement_service import (
    create_advertisement,
    list_advertisements,
    perform_ad_action,
    resolve_ad_banner_path,
)

ADMIN_COOKIE_NAME = "upsc_admin_auth"


def is_admin_authenticated(request) -> bool:
    """Check if request contains valid signed admin cookie."""
    try:
        val = request.get_signed_cookie(ADMIN_COOKIE_NAME)
        return val == "admin_1112"
    except Exception:
        return False


def admin_login_view(request):
    """
    GET: Render admin login page.
    POST: Authenticate with username 'admin_1112' and password '1112'.
    """
    if is_admin_authenticated(request):
        return redirect("/test-series/admin/")

    error_message = None
    if request.method == "POST":
        u = request.POST.get("username", "").strip()
        p = request.POST.get("password", "").strip()
        if verify_admin_credentials(u, p):
            next_url = request.GET.get("next") or "/test-series/admin/"
            resp = redirect(next_url)
            resp.set_signed_cookie(ADMIN_COOKIE_NAME, "admin_1112", max_age=86400 * 7, httponly=True)
            return resp
        else:
            error_message = "Invalid credentials. Please enter username 'admin_1112' and password '1112'."

    return render(request, "research_ui/admin_login.html", {"error": error_message})


def admin_logout_view(request):
    """Log out admin by clearing signed cookie."""
    resp = redirect("/test-series/admin/login/")
    resp.delete_cookie(ADMIN_COOKIE_NAME)
    return resp


VALID_ADMIN_SECTIONS = {"overview", "courses", "mcq-config", "pdf-ingestion", "analytics", "weekly-tests", "advertisements", "users"}


def admin_dashboard_view(request, section="overview"):
    """
    GET /test-series/admin/ or /test-series/admin/<section>/
    Renders Admin Panel with Left-Side Drawer and individual pages for Courses/Subjects,
    MCQ Configuration, PDF Ingestion, and Candidate Analytics.
    Protected: Requires admin login.
    """
    if not is_admin_authenticated(request):
        return redirect(f"/test-series/admin/login/?next={request.path}")

    active_section = section if section in VALID_ADMIN_SECTIONS else "overview"

    cfg = load_admin_config()
    stats = get_subject_stats()
    manifest = load_manifest()
    sessions = get_all_sessions_summary()
    all_subjects = get_all_subjects_merged()
    limits = cfg.get("subject_mcq_limits") or {}
    default_max = int(cfg.get("max_questions_per_test", 50))
    for sid, sinfo in all_subjects.items():
        sinfo["max_mcqs"] = int((limits.get(sid) or {}).get("max_questions", default_max))
    all_courses = get_all_courses_merged()

    enabled_courses_count = sum(1 for c in all_courses.values() if c.get("enabled"))
    enabled_subjects_total = sum(len(c.get("enabled_subjects", [])) for c in all_courses.values() if c.get("enabled"))
    registered_users_count = len(list_all_candidates())

    context = {
        "active_section": active_section,
        "config": cfg,
        "subjects": all_subjects,
        "courses": all_courses,
        "enabled_courses_count": enabled_courses_count,
        "enabled_subjects_total": enabled_subjects_total,
        "registered_users_count": registered_users_count,
        "stats": stats,
        "manifest": manifest,
        "sessions": sessions,
    }
    return render(request, "research_ui/admin_dashboard.html", context)


def get_config_api(request):
    """GET /api/test-series/config/ - returns public test configuration for candidates & admin."""
    cfg = load_admin_config()
    return JsonResponse({
        "status": "success",
        "config": cfg,
        "default_question_count": cfg.get("default_question_count", 10),
        "available_question_counts": cfg.get("available_question_counts", [5, 10, 15, 20, 25, 30, 50]),
        "max_questions_per_test": cfg.get("max_questions_per_test", 50),
        "upsc_marks_per_correct": cfg.get("upsc_marks_per_correct", 2.0),
        "upsc_negative_penalty": cfg.get("upsc_negative_penalty", 0.66),
        "passing_percentage": cfg.get("passing_percentage", 60.0),
        "subject_mcq_limits": cfg.get("subject_mcq_limits", {}),
        "questions_per_section": cfg.get("questions_per_section", {})
    })


@csrf_exempt
def update_config_api(request):
    """
    POST /api/test-series/admin/config/update/
    Protected API to update MCQ counts, limits, and section allocations.
    """
    if not is_admin_authenticated(request):
        return JsonResponse({"status": "error", "message": "Unauthorized. Admin login required."}, status=401)

    if request.method != "POST":
        return HttpResponseBadRequest("POST required")

    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        return HttpResponseBadRequest("Invalid JSON")

    updated = save_admin_config(body)
    return JsonResponse({"status": "success", "message": "Configuration updated successfully", "config": updated})


@csrf_exempt
def upload_pdf_api(request):
    """
    POST /api/test-series/admin/upload-pdf/
    Multipart form-data: subject, category ('study_material' or 'previous_year_questions'), file
    Saves PDF file directly to target subject folder and optionally auto-ingests.
    """
    if not is_admin_authenticated(request):
        return JsonResponse({"status": "error", "message": "Unauthorized. Admin login required."}, status=401)

    if request.method != "POST":
        return HttpResponseBadRequest("POST required")

    subject = request.POST.get("subject")
    category = request.POST.get("category", "study_material")
    uploaded_file = request.FILES.get("file")

    all_subjects = get_all_subjects_merged()
    if not subject or subject not in all_subjects:
        return JsonResponse({"status": "error", "message": f"Invalid subject: '{subject}'"}, status=400)

    if category not in ["study_material", "previous_year_questions"]:
        return JsonResponse({"status": "error", "message": "Invalid category. Must be 'study_material' or 'previous_year_questions'"}, status=400)

    if not uploaded_file or not uploaded_file.name.lower().endswith(".pdf"):
        return JsonResponse({"status": "error", "message": "Only PDF files are supported"}, status=400)

    target_dir = UPSC_ROOT / subject / category
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / uploaded_file.name

    try:
        with open(target_path, "wb+") as dest:
            for chunk in uploaded_file.chunks():
                dest.write(chunk)
    except Exception as e:
        return JsonResponse({"status": "error", "message": f"File save failed: {e}"}, status=500)

    auto_ingest = request.POST.get("auto_ingest", "false").lower() == "true"
    course_id = (request.POST.get("course_id") or "").strip()
    ingest_result = None
    if auto_ingest:
        ingest_result = ingest_subject_documents(subject, delete_after_ingest=False)
        if category == "previous_year_questions" and isinstance(ingest_result, dict) and ingest_result.get("status") != "error":
            _clear_course_pyq_upload_flag(course_id=course_id, subject_id=subject)

    return JsonResponse({
        "status": "success",
        "filename": uploaded_file.name,
        "subject": subject,
        "category": category,
        "saved_path": str(target_path.relative_to(UPSC_ROOT.parent)),
        "auto_ingested": auto_ingest,
        "ingest_result": ingest_result
    })


@csrf_exempt
def clear_subject_api(request):
    """
    POST /api/test-series/admin/clear-subject/
    Payload: {"subject": "<subject_id>"}
    Clears vector store chunks for a subject.
    """
    if not is_admin_authenticated(request):
        return JsonResponse({"status": "error", "message": "Unauthorized. Admin login required."}, status=401)

    if request.method != "POST":
        return HttpResponseBadRequest("POST required")

    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        body = {}

    subject = body.get("subject")
    all_subjects = get_all_subjects_merged()
    if not subject or subject not in all_subjects:
        return JsonResponse({"status": "error", "message": "Invalid subject"}, status=400)

    clear_subject_chunks(subject)
    return JsonResponse({"status": "success", "message": f"Cleared vector index for {subject}"})


def get_admin_sessions_api(request):
    """GET /api/test-series/admin/sessions/ - returns all candidate test sessions."""
    if not is_admin_authenticated(request):
        return JsonResponse({"status": "error", "message": "Unauthorized. Admin login required."}, status=401)
    sessions = get_all_sessions_summary()
    return JsonResponse({"status": "success", "sessions": sessions})


def admin_list_users_api(request):
    """GET /api/test-series/admin/users/ - returns all registered candidate users with activity counts."""
    if not is_admin_authenticated(request):
        return JsonResponse({"status": "error", "message": "Unauthorized. Admin login required."}, status=401)

    users = list_all_candidates()
    sessions = get_all_sessions_summary()
    session_counts = {}
    for sess in sessions:
        uid = sess.get("user_id")
        if uid:
            session_counts[uid] = session_counts.get(uid, 0) + 1

    for u in users:
        u["sessions_count"] = session_counts.get(u["candidate_id"], 0)

    return JsonResponse({"status": "success", "users": users, "total": len(users)})


@csrf_exempt
def admin_delete_user_api(request):
    """
    POST /api/test-series/admin/users/delete/
    Deletes a registered candidate user and cleans up their sessions, PDFs, and contest records.
    """
    if not is_admin_authenticated(request):
        return JsonResponse({"status": "error", "message": "Unauthorized. Admin login required."}, status=401)

    if request.method not in ("POST", "DELETE"):
        return HttpResponseBadRequest("POST required")

    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        return HttpResponseBadRequest("Invalid JSON")

    candidate_id = (body.get("candidate_id") or request.GET.get("candidate_id") or "").strip()
    if not candidate_id:
        return JsonResponse({"status": "error", "message": "candidate_id is required."}, status=400)

    res = delete_candidate_by_id(candidate_id)
    if res.get("status") != "success":
        return JsonResponse(res, status=404)

    removed_sessions = delete_sessions_for_user(candidate_id)
    removed_contest_entries = remove_candidate_from_contests(candidate_id)

    return JsonResponse({
        "status": "success",
        "candidate_id": candidate_id,
        "deleted_user": res["deleted_candidate"],
        "removed_pdfs": res.get("removed_pdfs", 0),
        "removed_sessions": removed_sessions,
        "removed_contest_entries": removed_contest_entries,
    })



def _clear_course_pyq_upload_flag(course_id: str = "", subject_id: str = "") -> None:
    """Clear requires_course_pyq_upload on custom courses once a PYQ PDF is ingested."""
    cfg = load_admin_config()
    custom_courses = cfg.get("custom_courses") or {}
    if not custom_courses:
        return
    changed = False
    for cid, cinfo in custom_courses.items():
        if not isinstance(cinfo, dict) or not cinfo.get("requires_course_pyq_upload"):
            continue
        if course_id and course_id != "all" and cid == course_id:
            cinfo["requires_course_pyq_upload"] = False
            changed = True
        elif not course_id or course_id == "all":
            # Only clear if this subject has PYQs in vector store now
            stats = get_subject_stats().get("subjects", {})
            if subject_id and stats.get(subject_id, {}).get("pyq_chunks", 0) > 0:
                cinfo["requires_course_pyq_upload"] = False
                changed = True
    if changed:
        save_admin_config({"custom_courses": custom_courses})


def _build_course_pyq_status(cinfo: dict, all_subjects: dict, stats: dict) -> dict:
    """Compute PYQ ingestion status & missing PYQ subjects for a course."""
    subj_ids = list((cinfo.get("subjects") or {}).keys())
    pyq_chunks_total = sum(stats.get(sid, {}).get("pyq_chunks", 0) for sid in subj_ids)
    missing_pyq_subjects = [
        {
            "id": sid,
            "display_name": (all_subjects.get(sid) or {}).get("display_name", sid),
        }
        for sid in subj_ids
        if stats.get(sid, {}).get("pyq_chunks", 0) == 0
    ]
    requires_upload = bool(cinfo.get("requires_course_pyq_upload"))
    has_pyq_ingested = (pyq_chunks_total > 0) and not requires_upload
    all_subjects_have_pyq = (len(missing_pyq_subjects) == 0) and not requires_upload
    return {
        "pyq_chunks_total": pyq_chunks_total,
        "missing_pyq_subjects": missing_pyq_subjects,
        "requires_course_pyq_upload": requires_upload,
        "has_pyq_ingested": has_pyq_ingested,
        "all_subjects_have_pyq": all_subjects_have_pyq,
    }


def admin_get_courses_api(request):
    """
    GET /api/test-series/admin/courses/
    Returns all courses, all subjects, and their current visibility/enabled state for Admin Panel.
    """
    if not is_admin_authenticated(request):
        return JsonResponse({"status": "error", "message": "Unauthorized. Admin login required."}, status=401)

    all_courses = get_all_courses_merged()
    all_subjects = get_all_subjects_merged()
    stats = get_subject_stats().get("subjects", {})

    courses_list = []
    for cid, cinfo in all_courses.items():
        pyq_status = _build_course_pyq_status(cinfo, all_subjects, stats)
        courses_list.append({
            "id": cinfo["id"],
            "short_name": cinfo["short_name"],
            "name": cinfo["name"],
            "full_name": cinfo["full_name"],
            "tagline": cinfo["tagline"],
            "icon": cinfo["icon"],
            "marking_scheme": cinfo["marking_scheme"],
            "marks_per_correct": cinfo["marks_per_correct"],
            "negative_penalty": cinfo["negative_penalty"],
            "enabled": cinfo.get("enabled", False),
            "enabled_subjects": cinfo.get("enabled_subjects", []),
            "subject_ids": list(cinfo.get("subjects", {}).keys()),
            "is_custom": cinfo.get("is_custom", False),
            **pyq_status,
        })

    subjects_list = []
    for sid, sinfo in all_subjects.items():
        st = stats.get(sid, {})
        pyq_chunks = st.get("pyq_chunks", 0)
        subjects_list.append({
            "id": sid,
            "display_name": sinfo["display_name"],
            "icon": sinfo.get("icon", "📘"),
            "color": sinfo.get("color", "indigo"),
            "description": sinfo.get("description", ""),
            "topics": sinfo.get("topics", []),
            "total_chunks": st.get("total_chunks", 0),
            "pyq_chunks": pyq_chunks,
            "has_pyq": pyq_chunks > 0,
        })

    return JsonResponse({
        "status": "success",
        "courses": courses_list,
        "subjects": subjects_list,
    })


@csrf_exempt
def admin_update_courses_api(request):
    """
    POST /api/test-series/admin/courses/update/
    Payload: {"courses_config": {"UPSC": {"enabled": true, "enabled_subjects": ["Indian_Polity"]}, ...}}
    """
    if not is_admin_authenticated(request):
        return JsonResponse({"status": "error", "message": "Unauthorized. Admin login required."}, status=401)

    if request.method != "POST":
        return HttpResponseBadRequest("POST required")

    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        return HttpResponseBadRequest("Invalid JSON")

    new_courses_cfg = body.get("courses_config")
    if not isinstance(new_courses_cfg, dict):
        return JsonResponse({"status": "error", "message": "courses_config object required"}, status=400)

    cfg = load_admin_config()
    existing = cfg.get("courses_config") or {}
    for cid, state in new_courses_cfg.items():
        if isinstance(state, dict):
            existing[cid] = {
                "enabled": bool(state.get("enabled", False)),
                "enabled_subjects": list(state.get("enabled_subjects", [])),
            }

    updated = save_admin_config({"courses_config": existing})

    all_courses = get_all_courses_merged()
    all_subjects = get_all_subjects_merged()
    stats = get_subject_stats().get("subjects", {})
    pyq_warnings = []
    for cid, cinfo in all_courses.items():
        if not cinfo.get("enabled"):
            continue
        pyq_status = _build_course_pyq_status(cinfo, all_subjects, stats)
        if not pyq_status["has_pyq_ingested"]:
            pyq_warnings.append(
                f"Course '{cinfo['name']}' is enabled but has no PYQs ingested yet. Please upload & ingest PYQ PDFs."
            )
        else:
            enabled_missing = [
                (all_subjects.get(sid) or {}).get("display_name", sid)
                for sid in (cinfo.get("enabled_subjects") or [])
                if stats.get(sid, {}).get("pyq_chunks", 0) == 0
            ]
            if enabled_missing:
                pyq_warnings.append(
                    f"Course '{cinfo['name']}' has enabled subjects without PYQs ingested: {', '.join(enabled_missing)}."
                )

    return JsonResponse({
        "status": "success",
        "message": "Course & subject visibility saved successfully!",
        "courses_config": updated.get("courses_config", {}),
        "pyq_warnings": pyq_warnings,
    })


@csrf_exempt
def admin_add_course_api(request):
    """
    POST /api/test-series/admin/courses/add/
    Creates a new custom course/exam series.
    """
    if not is_admin_authenticated(request):
        return JsonResponse({"status": "error", "message": "Unauthorized. Admin login required."}, status=401)

    if request.method != "POST":
        return HttpResponseBadRequest("POST required")

    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        return HttpResponseBadRequest("Invalid JSON")

    name = (body.get("name") or "").strip()
    short_name = (body.get("short_name") or name).strip()
    if not name:
        return JsonResponse({"status": "error", "message": "Course name is required"}, status=400)

    cid = (body.get("id") or short_name).strip().replace(" ", "_")
    cid = "".join(c for c in cid if c.isalnum() or c == "_") or f"Course_{len(get_all_courses_merged()) + 1}"

    marks = float(body.get("marks_per_correct", 2.0))
    penalty = float(body.get("negative_penalty", 0.66))
    icon = (body.get("icon") or "🎓").strip()
    tagline = (body.get("tagline") or f"{short_name} Test Series").strip()
    full_name = (body.get("full_name") or name).strip()
    enable_immediately = bool(body.get("enabled", False))

    cfg = load_admin_config()
    custom_courses = cfg.get("custom_courses") or {}
    custom_courses[cid] = {
        "id": cid,
        "short_name": short_name,
        "name": name,
        "full_name": full_name,
        "tagline": tagline,
        "icon": icon,
        "marking_scheme": f"{short_name} Marking (+{marks:.2f} / -{penalty:.2f})",
        "marks_per_correct": marks,
        "negative_penalty": penalty,
        "requires_course_pyq_upload": True,
    }

    courses_cfg = cfg.get("courses_config") or {}
    if cid not in courses_cfg:
        courses_cfg[cid] = {"enabled": enable_immediately, "enabled_subjects": []}

    deleted_courses = [c for c in (cfg.get("deleted_courses") or []) if c != cid]

    save_admin_config({
        "custom_courses": custom_courses,
        "courses_config": courses_cfg,
        "deleted_courses": deleted_courses,
    })
    pyq_alert = (
        f"PYQs not ingested for '{name}'. Please upload and ingest Previous Year Question (PYQ) PDFs "
        "in PDF Ingestion & RAG before enabling or running tests for this course."
    )
    return JsonResponse({
        "status": "success",
        "course_id": cid,
        "course": custom_courses[cid],
        "has_pyq_ingested": False,
        "pyq_alert": pyq_alert,
    })


@csrf_exempt
def admin_delete_course_api(request):
    """
    POST /api/test-series/admin/courses/delete/
    Deletes a built-in or custom course from Admin Panel and Candidate Portal.
    """
    if not is_admin_authenticated(request):
        return JsonResponse({"status": "error", "message": "Unauthorized. Admin login required."}, status=401)

    if request.method != "POST":
        return HttpResponseBadRequest("POST required")

    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        return HttpResponseBadRequest("Invalid JSON")

    cid = (body.get("course_id") or "").strip()
    if not cid:
        return JsonResponse({"status": "error", "message": "course_id is required"}, status=400)

    cfg = load_admin_config()
    custom_courses = cfg.get("custom_courses") or {}
    courses_cfg = cfg.get("courses_config") or {}
    deleted_courses = list(cfg.get("deleted_courses") or [])

    if cid not in custom_courses and cid not in EXAM_SERIES_REGISTRY:
        return JsonResponse({"status": "error", "message": "Course not found"}, status=404)

    custom_courses.pop(cid, None)
    courses_cfg.pop(cid, None)
    if cid in EXAM_SERIES_REGISTRY and cid not in deleted_courses:
        deleted_courses.append(cid)

    save_admin_config({
        "custom_courses": custom_courses,
        "courses_config": courses_cfg,
        "deleted_courses": deleted_courses,
    })
    return JsonResponse({"status": "success", "course_id": cid})


@csrf_exempt
def admin_add_subject_api(request):
    """
    POST /api/test-series/admin/subjects/add/
    Creates a new custom subject and optionally enables it for a course.
    """
    if not is_admin_authenticated(request):
        return JsonResponse({"status": "error", "message": "Unauthorized. Admin login required."}, status=401)

    if request.method != "POST":
        return HttpResponseBadRequest("POST required")

    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        return HttpResponseBadRequest("Invalid JSON")

    display_name = (body.get("display_name") or "").strip()
    if not display_name:
        return JsonResponse({"status": "error", "message": "Subject display_name is required"}, status=400)

    sid = (body.get("id") or display_name).strip().replace(" ", "_")
    sid = "".join(c for c in sid if c.isalnum() or c == "_") or f"Subject_{len(get_all_subjects_merged()) + 1}"

    topics_raw = body.get("topics") or []
    if isinstance(topics_raw, str):
        topics = [t.strip() for t in topics_raw.split(",") if t.strip()]
    else:
        topics = list(topics_raw)
    if not topics:
        topics = [display_name]

    cfg = load_admin_config()
    custom_subjects = cfg.get("custom_subjects") or {}
    course_id = body.get("course_id")
    custom_subjects[sid] = {
        "id": sid,
        "display_name": display_name,
        "icon": (body.get("icon") or "📘").strip(),
        "color": (body.get("color") or "indigo").strip(),
        "description": (body.get("description") or f"Practice MCQs and concepts for {display_name}.").strip(),
        "topics": topics,
        **({"course_id": course_id} if course_id else {}),
    }

    # Optionally enable for a specific course
    courses_cfg = cfg.get("courses_config") or {}
    if course_id and course_id in courses_cfg:
        enabled_list = list(courses_cfg[course_id].get("enabled_subjects", []))
        if sid not in enabled_list:
            enabled_list.append(sid)
        courses_cfg[course_id]["enabled_subjects"] = enabled_list

    save_admin_config({"custom_subjects": custom_subjects, "courses_config": courses_cfg})
    stats = get_subject_stats().get("subjects", {})
    has_pyq = stats.get(sid, {}).get("pyq_chunks", 0) > 0
    pyq_alert = (
        None
        if has_pyq
        else f"PYQs not ingested for subject '{display_name}'. Please upload & ingest a PYQ PDF before starting tests."
    )
    return JsonResponse({
        "status": "success",
        "subject_id": sid,
        "subject": custom_subjects[sid],
        "has_pyq": has_pyq,
        "pyq_alert": pyq_alert,
    })


@csrf_exempt
def admin_delete_subject_api(request):
    """
    POST /api/test-series/admin/subjects/delete/
    Deletes a built-in or custom subject from Admin Panel and Candidate Portal.
    """
    if not is_admin_authenticated(request):
        return JsonResponse({"status": "error", "message": "Unauthorized. Admin login required."}, status=401)

    if request.method != "POST":
        return HttpResponseBadRequest("POST required")

    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        return HttpResponseBadRequest("Invalid JSON")

    sid = (body.get("subject_id") or "").strip()
    if not sid:
        return JsonResponse({"status": "error", "message": "subject_id is required"}, status=400)

    all_subjects = get_all_subjects_merged()
    if sid not in all_subjects:
        return JsonResponse({"status": "error", "message": "Subject not found"}, status=404)

    cfg = load_admin_config()
    custom_subjects = cfg.get("custom_subjects") or {}
    courses_cfg = cfg.get("courses_config") or {}
    deleted_subjects = list(cfg.get("deleted_subjects") or [])

    custom_subjects.pop(sid, None)
    is_builtin = any(sid in (cinfo.get("subjects") or {}) for cinfo in EXAM_SERIES_REGISTRY.values()) or sid in UPSC_SUBJECTS
    if is_builtin and sid not in deleted_subjects:
        deleted_subjects.append(sid)

    for c_state in courses_cfg.values():
        enabled = list(c_state.get("enabled_subjects") or [])
        if sid in enabled:
            c_state["enabled_subjects"] = [x for x in enabled if x != sid]

    save_admin_config({
        "custom_subjects": custom_subjects,
        "courses_config": courses_cfg,
        "deleted_subjects": deleted_subjects,
    })
    return JsonResponse({"status": "success", "subject_id": sid})


def get_exams_api(request):
    """
    GET /api/test-series/exams/
    Returns ONLY admin-enabled courses/exam series for the Candidate Portal.
    If ?all=true is passed (for admin), returns all courses.
    """
    include_all = request.GET.get("all", "false").lower() == "true" and is_admin_authenticated(request)
    all_courses = get_all_courses_merged()

    exams_data = []
    for eid, einfo in all_courses.items():
        if not include_all and not einfo.get("enabled", False):
            continue
        enabled_subj_ids = einfo.get("enabled_subjects", [])
        exams_data.append({
            "id": einfo["id"],
            "short_name": einfo["short_name"],
            "name": einfo["name"],
            "full_name": einfo["full_name"],
            "tagline": einfo["tagline"],
            "icon": einfo["icon"],
            "marking_scheme": einfo["marking_scheme"],
            "marks_per_correct": einfo["marks_per_correct"],
            "negative_penalty": einfo["negative_penalty"],
            "enabled": einfo.get("enabled", False),
            "subject_count": len(enabled_subj_ids) if not include_all else len(einfo.get("subjects", {}))
        })
    return JsonResponse({
        "status": "success",
        "exams": exams_data
    })


def get_subjects_api(request):
    """
    GET /api/test-series/upsc/subjects/?exam=UPSC
    Returns ONLY subjects enabled by Admin for the selected course.
    """
    exam_id = request.GET.get("exam", "")
    include_all = request.GET.get("all", "false").lower() == "true" and is_admin_authenticated(request)
    all_courses = get_all_courses_merged()

    if not exam_id or exam_id not in all_courses:
        # Pick first enabled course if exam_id not provided or invalid
        enabled_courses = [c for c in all_courses.values() if c.get("enabled")]
        if not enabled_courses:
            return JsonResponse({
                "status": "success",
                "exam": "",
                "exam_id": "",
                "exam_full_name": "",
                "tagline": "",
                "marking_scheme": "",
                "subjects": []
            })
        exam_info = enabled_courses[0]
    else:
        exam_info = all_courses[exam_id]

    if not include_all and not exam_info.get("enabled", False):
        return JsonResponse({
            "status": "success",
            "exam": exam_info["short_name"],
            "exam_id": exam_info["id"],
            "exam_full_name": exam_info["full_name"],
            "tagline": exam_info["tagline"],
            "marking_scheme": exam_info["marking_scheme"],
            "subjects": []
        })

    exam_subjects = exam_info.get("subjects", {})
    allowed_subject_ids = set(exam_info.get("enabled_subjects", []))

    stats = get_subject_stats().get("subjects", {})
    manifest = load_manifest().get("ingested_subjects", {})

    subjects_list = []
    for sid, sinfo in exam_subjects.items():
        if not include_all and sid not in allowed_subject_ids:
            continue
        sub_stat = stats.get(sid, {})
        man_stat = manifest.get(sid, {})
        
        is_indexed = (sub_stat.get("total_chunks", 0) > 0) or man_stat.get("verified", False)
        
        subjects_list.append({
            "id": sid,
            "display_name": sinfo["display_name"],
            "icon": sinfo.get("icon", "📘"),
            "color": sinfo.get("color", "indigo"),
            "description": sinfo.get("description", ""),
            "topics": sinfo.get("topics", []),
            "is_indexed": is_indexed,
            "total_chunks": sub_stat.get("total_chunks", man_stat.get("total_chunks", 0)),
            "study_material_chunks": sub_stat.get("study_material_chunks", 0),
            "pyq_chunks": sub_stat.get("pyq_chunks", 0),
            "documents_indexed": sub_stat.get("document_count", man_stat.get("processed_files_count", 0)),
            "last_ingested": man_stat.get("ingested_at")
        })

    return JsonResponse({
        "status": "success",
        "exam": exam_info["short_name"],
        "exam_id": exam_info["id"],
        "exam_full_name": exam_info["full_name"],
        "tagline": exam_info["tagline"],
        "marking_scheme": exam_info["marking_scheme"],
        "subjects": subjects_list
    })


def get_subject_detail_api(request, subject):
    """
    GET /api/test-series/upsc/<subject>/
    Returns single subject details, study materials, topics, and ingestion status.
    """
    all_subjects = get_all_subjects_merged()
    if subject not in all_subjects:
        return JsonResponse({"status": "error", "message": f"Subject '{subject}' not found"}, status=404)

    sinfo = all_subjects[subject]
    stats = get_subject_stats().get("subjects", {}).get(subject, {})
    manifest = load_manifest().get("ingested_subjects", {}).get(subject, {})

    return JsonResponse({
        "status": "success",
        "subject": {
            "id": subject,
            "display_name": sinfo["display_name"],
            "icon": sinfo.get("icon", "📘"),
            "color": sinfo.get("color", "indigo"),
            "description": sinfo.get("description", ""),
            "topics": sinfo.get("topics", []),
            "total_chunks": stats.get("total_chunks", manifest.get("total_chunks", 0)),
            "documents": stats.get("documents", []),
            "verified": manifest.get("verified", True)
        }
    })


@csrf_exempt
def start_test_api(request, subject):
    """
    POST /api/test-series/upsc/<subject>/start/
    Payload: {"user_id": ..., "difficulty": "Medium", "total_questions": 5, "topic": ...}
    Starts a new session and dynamically returns Question #1 (without correct answer).
    """
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")

    all_subjects = get_all_subjects_merged()
    if subject not in all_subjects:
        return JsonResponse({"status": "error", "message": f"Invalid subject '{subject}'"}, status=400)

    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        body = {}

    cand = get_authenticated_candidate(request)
    user_id = cand["candidate_id"] if cand else body.get("user_id", "candidate_1")
    difficulty = body.get("difficulty", "Medium")
    total_q = int(body.get("total_questions", 5))
    topic = body.get("topic")
    exam = body.get("exam", "UPSC")

    try:
        result = asyncio.run(start_test_session(
            user_id=user_id,
            subject=subject,
            difficulty=difficulty,
            total_questions=total_q,
            topic=topic,
            exam=exam
        ))
        return JsonResponse(result)
    except MissingPYQDataError as e:
        return JsonResponse({"status": "error", "code": "PYQ_NOT_INGESTED", "message": str(e)}, status=400)
    except Exception as e:
        return JsonResponse({"status": "error", "message": str(e)}, status=500)


@csrf_exempt
def start_mock_test_api(request):
    """
    POST /api/test-series/mock/start/
    Payload: {"exam": "UPSC", "duration_minutes": 120, "total_questions": 200}
    Starts a full-course 200-MCQ mock test across all subjects of the selected course,
    with Easy/Medium/Hard mix determined by duration_minutes and PYQ-pattern questions.
    """
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")

    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        body = {}

    cand = get_authenticated_candidate(request)
    user_id = cand["candidate_id"] if cand else body.get("user_id", "candidate_1")
    exam_id = body.get("exam_id") or body.get("exam") or "UPSC"
    duration_minutes = 120
    total_questions = 200

    try:
        result = asyncio.run(start_mock_test_session(
            user_id=user_id,
            exam_id=exam_id,
            duration_minutes=duration_minutes,
            total_questions=total_questions,
        ))
        return JsonResponse(result)
    except MissingPYQDataError as e:
        return JsonResponse({"status": "error", "code": "PYQ_NOT_INGESTED", "message": str(e)}, status=400)
    except Exception as e:
        return JsonResponse({"status": "error", "message": str(e)}, status=500)


def get_question_api(request, session_id, q_index):
    """
    GET /api/test-series/session/<session_id>/question/<q_index>/
    Returns question at index q_index (sanitized, no answers!). Dynamically generates if needed.
    """
    try:
        q_idx = int(q_index)
        result = asyncio.run(get_or_generate_question(session_id, q_idx))
        status_code = 200 if result.get("status") == "success" else 400
        return JsonResponse(result, status=status_code)
    except Exception as e:
        return JsonResponse({"status": "error", "message": str(e)}, status=500)


@csrf_exempt
def next_question_api(request, session_id):
    """
    POST /api/test-series/session/<session_id>/next-question/
    Payload: {"current_index": 0} -> loads or generates question at current_index + 1
    """
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")

    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        body = {}

    current_idx = int(body.get("current_index", 0))
    target_idx = current_idx + 1

    try:
        result = asyncio.run(get_or_generate_question(session_id, target_idx))
        status_code = 200 if result.get("status") == "success" else 400
        return JsonResponse(result, status=status_code)
    except Exception as e:
        return JsonResponse({"status": "error", "message": str(e)}, status=500)


@csrf_exempt
def record_answer_api(request, session_id):
    """
    POST /api/test-series/session/<session_id>/answer/
    Payload: {"question_index": 0, "selected_option": "B"}
    Saves user's choice before submission.
    """
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")

    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        return HttpResponseBadRequest("Invalid JSON")

    q_idx = body.get("question_index")
    opt = body.get("selected_option")

    if q_idx is None:
        return JsonResponse({"status": "error", "message": "question_index is required"}, status=400)

    result = record_user_answer(session_id, int(q_idx), opt)
    status_code = 200 if result.get("status") == "success" else 400
    return JsonResponse(result, status=status_code)


@csrf_exempt
def submit_test_api(request, session_id):
    """
    POST /api/test-series/session/<session_id>/submit/
    Payload: {"time_taken_seconds": 340}
    Evaluates test, calculates score, and returns full question-by-question review!
    """
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")

    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        body = {}

    time_taken = body.get("time_taken_seconds")
    result = submit_test_session(session_id, time_taken_seconds=time_taken)
    status_code = 200 if result.get("status") == "success" else 400
    return JsonResponse(result, status=status_code)


def get_results_api(request, session_id):
    """
    GET /api/test-series/session/<session_id>/results/
    Returns full test scorecard and question review.
    """
    result = get_test_results(session_id)
    status_code = 200 if result.get("status") == "success" else 400
    return JsonResponse(result, status=status_code)


def get_ingest_status_api(request):
    """
    GET /api/test-series/ingest/status/
    Returns vector store statistics, total chunks, and manifest details.
    """
    manifest = load_manifest()
    stats = get_subject_stats()
    return JsonResponse({
        "status": "success",
        "manifest": manifest,
        "vector_store": stats
    })


@csrf_exempt
def trigger_ingest_api(request):
    """
    POST /api/test-series/ingest/run/
    Payload: {"subject": "all" | "<subject_id>", "delete_after_ingest": true | false}
    Executes ingestion pipeline with verification and optional source PDF deletion.
    """
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")

    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        body = {}

    target = body.get("subject", "all")
    delete_after = bool(body.get("delete_after_ingest", False))

    try:
        if target == "all":
            result = ingest_all_upsc_subjects(delete_after_ingest=delete_after)
            if isinstance(result, dict) and result.get("status") != "error":
                _clear_course_pyq_upload_flag(course_id=body.get("course_id", ""))
        else:
            result = ingest_subject_documents(target, delete_after_ingest=delete_after)
            if isinstance(result, dict) and result.get("status") != "error":
                _clear_course_pyq_upload_flag(course_id=body.get("course_id", ""), subject_id=target)
        return JsonResponse(result)
    except Exception as e:
        return JsonResponse({"status": "error", "message": str(e)}, status=500)


# =========================================================
# CANDIDATE AUTH & PERSONAL SPACE ENDPOINTS
# =========================================================
def candidate_me_api(request):
    """GET /api/candidate/me/ - Return currently signed-in candidate or authenticated=False."""
    cand = get_authenticated_candidate(request)
    if not cand:
        return JsonResponse({"status": "success", "authenticated": False, "candidate": None})
    return JsonResponse({"status": "success", "authenticated": True, "candidate": cand})


@csrf_exempt
def candidate_signup_api(request):
    """POST /api/candidate/signup/ - First-time candidate registration."""
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")
    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        return HttpResponseBadRequest("Invalid JSON")

    result = signup_candidate(
        name=body.get("name", ""),
        email=body.get("email", ""),
        password=body.get("password", ""),
    )
    if result["status"] != "success":
        return JsonResponse(result, status=400)

    resp = JsonResponse(result)
    set_candidate_cookie(resp, result["candidate"]["candidate_id"])
    return resp


@csrf_exempt
def candidate_login_api(request):
    """POST /api/candidate/login/ - Returning candidate sign in."""
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")
    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        return HttpResponseBadRequest("Invalid JSON")

    result = login_candidate(
        email=body.get("email", ""),
        password=body.get("password", ""),
    )
    if result["status"] != "success":
        return JsonResponse(result, status=401)

    resp = JsonResponse(result)
    set_candidate_cookie(resp, result["candidate"]["candidate_id"])
    return resp


@csrf_exempt
def candidate_send_otp_api(request):
    """POST /api/candidate/otp/send/ - Send 6-digit OTP to candidate email."""
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")
    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        return HttpResponseBadRequest("Invalid JSON")

    result = send_email_otp(
        email=body.get("email", ""),
        name=body.get("name", ""),
        password=body.get("password", ""),
        mode=body.get("mode", "signup"),
    )
    status_code = 200 if result["status"] == "success" else 400
    return JsonResponse(result, status=status_code)


@csrf_exempt
def candidate_verify_otp_api(request):
    """POST /api/candidate/otp/verify/ - Verify 6-digit OTP and sign in candidate."""
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")
    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        return HttpResponseBadRequest("Invalid JSON")

    result = verify_email_otp(
        email=body.get("email", ""),
        otp=body.get("otp", ""),
        mode=body.get("mode", "signup"),
    )
    if result["status"] != "success":
        return JsonResponse(result, status=400)

    resp = JsonResponse(result)
    set_candidate_cookie(resp, result["candidate"]["candidate_id"])
    return resp


@csrf_exempt
def candidate_gmail_auth_api(request):
    """POST /api/candidate/gmail-auth/ - Sign up with Gmail or Sign in with Gmail."""
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")
    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        return HttpResponseBadRequest("Invalid JSON")

    mode = body.get("mode", "signin")
    result = gmail_auth_candidate(
        email=body.get("email", ""),
        name=body.get("name"),
        mode=mode,
    )
    if result["status"] != "success":
        return JsonResponse(result, status=400)

    resp = JsonResponse(result)
    set_candidate_cookie(resp, result["candidate"]["candidate_id"])
    return resp


OAUTH_STATE_COOKIE = "vedora_google_oauth_state"


def _get_google_oauth_config(request):
    try:
        from dotenv import load_dotenv
        load_dotenv(override=True)
    except Exception:
        pass
    client_id = os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip()
    client_secret = os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "").strip()
    redirect_uri = os.getenv("GOOGLE_OAUTH_REDIRECT_URI", "").strip()
    if not redirect_uri:
        redirect_uri = request.build_absolute_uri("/api/candidate/google-oauth/callback/")
    return client_id, client_secret, redirect_uri


def candidate_google_oauth_start_api(request):
    """
    GET /api/candidate/google-oauth/start/?mode=signup&next=/test-series/
    Redirects candidate to Google's OAuth 2.0 Sign-In / Sign-Up consent screen.
    """
    next_url = request.GET.get("next", "/")
    if not next_url.startswith("/"):
        next_url = "/"

    client_id, client_secret, redirect_uri = _get_google_oauth_config(request)
    if not (client_id and client_secret):
        msg = (
            "Google OAuth is not configured yet. Add GOOGLE_OAUTH_CLIENT_ID and "
            f"GOOGLE_OAUTH_CLIENT_SECRET in .env (Authorized redirect URI: {redirect_uri})."
        )
        sep = "&" if "?" in next_url else "?"
        return redirect(f"{next_url}{sep}oauth_error={urllib.parse.quote(msg)}")

    nonce = secrets.token_urlsafe(24)
    state_payload = json.dumps({"nonce": nonce, "next": next_url})
    params = urllib.parse.urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "access_type": "online",
        "prompt": "select_account",
        "state": nonce,
    })
    auth_url = f"https://accounts.google.com/o/oauth2/v2/auth?{params}"
    resp = redirect(auth_url)
    resp.set_signed_cookie(OAUTH_STATE_COOKIE, state_payload, max_age=600, httponly=True, samesite="Lax")
    return resp


def candidate_google_oauth_callback_api(request):
    """
    GET /api/candidate/google-oauth/callback/
    Exchanges Google authorization code for user profile, signs in/up candidate, and redirects back.
    """
    fallback_next = "/"
    try:
        raw_state = request.get_signed_cookie(OAUTH_STATE_COOKIE)
        state_data = json.loads(raw_state)
        expected_nonce = state_data.get("nonce", "")
        next_url = state_data.get("next", "/")
        if not next_url.startswith("/"):
            next_url = "/"
    except Exception:
        expected_nonce = ""
        next_url = fallback_next

    def _error_redirect(msg: str):
        sep = "&" if "?" in next_url else "?"
        resp = redirect(f"{next_url}{sep}oauth_error={urllib.parse.quote(msg)}")
        resp.delete_cookie(OAUTH_STATE_COOKIE)
        return resp

    if request.GET.get("error"):
        return _error_redirect(f"Google sign-in cancelled or failed: {request.GET.get('error')}")

    code = request.GET.get("code", "")
    state = request.GET.get("state", "")
    if not code or not expected_nonce or state != expected_nonce:
        return _error_redirect("Invalid or expired Google OAuth session. Please try again.")

    client_id, client_secret, redirect_uri = _get_google_oauth_config(request)
    if not (client_id and client_secret):
        return _error_redirect("Google OAuth credentials are missing in .env.")

    try:
        token_data = urllib.parse.urlencode({
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        }).encode("utf-8")
        token_req = urllib.request.Request(
            "https://oauth2.googleapis.com/token",
            data=token_data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with urllib.request.urlopen(token_req, timeout=15) as token_resp:
            tokens = json.loads(token_resp.read().decode("utf-8"))

        access_token = tokens.get("access_token")
        if not access_token:
            return _error_redirect("Failed to obtain access token from Google.")

        info_req = urllib.request.Request(
            "https://www.googleapis.com/oauth2/v3/userinfo",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        with urllib.request.urlopen(info_req, timeout=15) as info_resp:
            profile = json.loads(info_resp.read().decode("utf-8"))

        email = (profile.get("email") or "").strip().lower()
        name = (profile.get("name") or "").strip()
        if not email:
            return _error_redirect("Google did not return an email address.")

        auth_res = gmail_auth_candidate(email=email, name=name, mode="oauth")
        if auth_res.get("status") != "success":
            return _error_redirect(auth_res.get("message", "Google account sign-in failed."))

        resp = redirect(next_url)
        resp.delete_cookie(OAUTH_STATE_COOKIE)
        set_candidate_cookie(resp, auth_res["candidate"]["candidate_id"])
        return resp
    except Exception as e:
        return _error_redirect(f"Google OAuth error: {e}")


@csrf_exempt
def candidate_logout_api(request):
    """POST /api/candidate/logout/ - Sign out current candidate."""
    resp = JsonResponse({"status": "success", "message": "Signed out"})
    clear_candidate_cookie(resp)
    return resp


def candidate_my_sessions_api(request):
    """GET /api/candidate/my-sessions/ - Return only this candidate's test sessions."""
    cand = get_authenticated_candidate(request)
    if not cand:
        return JsonResponse({"status": "error", "message": "Please sign in first."}, status=401)
    sessions = get_all_sessions_summary(user_id=cand["candidate_id"])
    return JsonResponse({"status": "success", "sessions": sessions})


def candidate_pdfs_list_api(request):
    """GET /api/candidate/pdfs/ - List PDFs inside this candidate's own personal space."""
    cand = get_authenticated_candidate(request)
    if not cand:
        return JsonResponse({"status": "error", "message": "Please sign in first."}, status=401)
    files = list_candidate_pdfs(cand["candidate_id"])
    return JsonResponse({"status": "success", "files": files})


@csrf_exempt
def candidate_pdfs_upload_api(request):
    """POST /api/candidate/pdfs/upload/ - Upload PDFs into this candidate's private folder."""
    cand = get_authenticated_candidate(request)
    if not cand:
        return JsonResponse({"status": "error", "message": "Please sign in first."}, status=401)
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")

    files = request.FILES.getlist("file") or request.FILES.getlist("files")
    if not files:
        return JsonResponse({"status": "error", "message": "Please select a PDF file to upload."}, status=400)

    saved = []
    for f in files:
        res = save_candidate_pdf(cand["candidate_id"], f)
        if res["status"] != "success":
            return JsonResponse(res, status=400)
        saved.append(res["file"])

    return JsonResponse({"status": "success", "uploaded": saved})


def candidate_pdfs_download_api(request, filename):
    """GET /api/candidate/pdfs/download/<filename>/ - Download a PDF from the candidate's own space."""
    cand = get_authenticated_candidate(request)
    if not cand:
        return JsonResponse({"status": "error", "message": "Unauthorized"}, status=401)
    path = resolve_candidate_pdf_path(cand["candidate_id"], filename)
    if not path:
        raise Http404("File not found")
    return FileResponse(open(path, "rb"), as_attachment=True, filename=path.name)


def candidate_pdfs_preview_api(request, filename):
    """GET /api/candidate/pdfs/preview/<filename>/ - Preview a PDF inline from the candidate's own space."""
    cand = get_authenticated_candidate(request)
    if not cand:
        return JsonResponse({"status": "error", "message": "Unauthorized"}, status=401)
    path = resolve_candidate_pdf_path(cand["candidate_id"], filename)
    if not path:
        raise Http404("File not found")
    return FileResponse(open(path, "rb"), content_type="application/pdf")


@csrf_exempt
def candidate_pdfs_delete_api(request):
    """POST /api/candidate/pdfs/delete/ - Delete a PDF from the candidate's own space."""
    cand = get_authenticated_candidate(request)
    if not cand:
        return JsonResponse({"status": "error", "message": "Unauthorized"}, status=401)
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")
    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        body = {}
    filename = body.get("filename", "")
    if not filename or not delete_candidate_pdf(cand["candidate_id"], filename):
        return JsonResponse({"status": "error", "message": "File not found"}, status=404)
    return JsonResponse({"status": "success", "message": "Deleted"})


# =========================================================
# WEEKLY ONLINE TEST / CONTEST ROUTES (ADMIN & CANDIDATE)
# =========================================================

def admin_weekly_contests_list_api(request):
    """GET /api/test-series/admin/weekly-contests/ - List all weekly contests for admin."""
    if not is_admin_authenticated(request):
        return JsonResponse({"status": "error", "message": "Admin authentication required"}, status=401)
    contests = list_all_contests_admin()
    return JsonResponse({"status": "success", "contests": contests})


@csrf_exempt
async def admin_weekly_contests_create_api(request):
    """POST /api/test-series/admin/weekly-contests/create/ - Create & optionally start/schedule a weekly contest."""
    if not is_admin_authenticated(request):
        return JsonResponse({"status": "error", "message": "Admin authentication required"}, status=401)
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")

    banner_file = request.FILES.get("banner_image") if request.FILES else None
    content_type = request.content_type or ""
    if "multipart/form-data" in content_type or request.POST:
        body = request.POST
        def _as_bool(v):
            return str(v).lower() in ("1", "true", "yes", "on")
        start_now = _as_bool(body.get("start_now", False))
        auto_start_weekly = _as_bool(body.get("auto_start_weekly", False))
    else:
        try:
            body = json.loads(request.body.decode("utf-8")) if request.body else {}
        except Exception:
            body = {}
        start_now = bool(body.get("start_now", False))
        auto_start_weekly = bool(body.get("auto_start_weekly", False))

    try:
        contest = await create_weekly_contest(
            title=body.get("title", "Weekly Online Test"),
            subject=body.get("subject", "ALL"),
            exam=body.get("exam", "UPSC"),
            difficulty=body.get("difficulty", "Medium"),
            total_questions=int(body.get("total_questions", 10)),
            duration_minutes=int(body.get("duration_minutes", 20)),
            marks_per_correct=float(body["marks_per_correct"]) if body.get("marks_per_correct") not in (None, "") else None,
            negative_penalty=float(body["negative_penalty"]) if body.get("negative_penalty") not in (None, "") else None,
            passing_percentage=float(body["passing_percentage"]) if body.get("passing_percentage") not in (None, "") else None,
            start_now=start_now,
            scheduled_start_at=body.get("scheduled_start_at") or None,
            scheduled_end_at=body.get("scheduled_end_at") or None,
            auto_start_weekly=auto_start_weekly,
            weekly_day=int(body.get("weekly_day", 6)),
            weekly_time=body.get("weekly_time", "10:00"),
            weekly_duration_hours=int(body.get("weekly_duration_hours", 24)),
            description=body.get("description", ""),
            banner_image_file=banner_file,
        )
        return JsonResponse({"status": "success", "contest": contest})
    except MissingPYQDataError as e:
        return JsonResponse({"status": "error", "code": "PYQ_NOT_INGESTED", "message": str(e)}, status=400)
    except Exception as e:
        return JsonResponse({"status": "error", "message": str(e)}, status=500)


@csrf_exempt
def admin_weekly_contest_action_api(request, contest_id):
    """POST /api/test-series/admin/weekly-contests/<contest_id>/action/ - Start, end, reopen, delete, or update schedule."""
    if not is_admin_authenticated(request):
        return JsonResponse({"status": "error", "message": "Admin authentication required"}, status=401)
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")
    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        body = {}

    action = (body.get("action") or "").strip()
    if not action:
        return JsonResponse({"status": "error", "message": "Action is required."}, status=400)

    res = perform_admin_contest_action(contest_id, action, payload=body)
    status_code = 200 if res.get("status") == "success" else 404
    return JsonResponse(res, status=status_code)


def admin_weekly_contest_leaderboard_api(request, contest_id):
    """GET /api/test-series/admin/weekly-contests/<contest_id>/leaderboard/ - View full contest leaderboard."""
    if not is_admin_authenticated(request):
        return JsonResponse({"status": "error", "message": "Admin authentication required"}, status=401)
    res = get_contest_leaderboard(contest_id)
    status_code = 200 if res.get("status") == "success" else 404
    return JsonResponse(res, status=status_code)


def candidate_weekly_contests_api(request):
    """GET /api/test-series/weekly-contests/?exam=<course_id> - List weekly contests for the selected course."""
    cand = get_authenticated_candidate(request)
    cid = cand["candidate_id"] if cand else None
    exam = (request.GET.get("exam") or request.GET.get("course") or "").strip() or None
    contests = list_contests_for_candidate(candidate_id=cid, exam=exam)
    return JsonResponse({
        "status": "success",
        "authenticated": bool(cand),
        "contests": contests,
    })


@csrf_exempt
def candidate_weekly_contest_dismiss_api(request, contest_id):
    """POST /api/test-series/weekly-contests/<contest_id>/dismiss/ - Candidate opts out / closes contest."""
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")
    cand = get_authenticated_candidate(request)
    if cand:
        res = dismiss_contest_for_candidate(contest_id, cand["candidate_id"])
        return JsonResponse(res)
    return JsonResponse({"status": "success", "contest_id": contest_id})


@csrf_exempt
def candidate_weekly_contest_start_api(request, contest_id):
    """POST /api/test-series/weekly-contests/<contest_id>/start/ - Registered candidate starts weekly test."""
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")
    cand = get_authenticated_candidate(request)
    if not cand:
        return JsonResponse({"status": "error", "message": "Please sign in as a registered candidate to take the Weekly Test.", "auth_required": True}, status=401)
    res = start_contest_for_candidate(contest_id, cand)
    return JsonResponse(res)


@csrf_exempt
def candidate_weekly_contest_submit_api(request, contest_id):
    """POST /api/test-series/weekly-contests/<contest_id>/submit/ - Candidate submits answers & gets leaderboard."""
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")
    cand = get_authenticated_candidate(request)
    if not cand:
        return JsonResponse({"status": "error", "message": "Please sign in first.", "auth_required": True}, status=401)
    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        body = {}

    answers = body.get("answers") or {}
    time_taken_seconds = int(body.get("time_taken_seconds") or 0)
    res = submit_contest_for_candidate(contest_id, cand, answers=answers, time_taken_seconds=time_taken_seconds)
    return JsonResponse(res)


def candidate_weekly_contest_leaderboard_api(request, contest_id):
    """GET /api/test-series/weekly-contests/<contest_id>/leaderboard/ - Get contest leaderboard."""
    cand = get_authenticated_candidate(request)
    cid = cand["candidate_id"] if cand else None
    res = get_contest_leaderboard(contest_id, candidate_id=cid)
    status_code = 200 if res.get("status") == "success" else 404
    return JsonResponse(res, status=status_code)


def _serve_image_bytes_response(path):
    """Serve any image format reliably across WSGI/ASGI with accurate MIME detection."""
    import mimetypes
    from django.http import HttpResponse

    ext_mime = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".jfif": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
        ".svg": "image/svg+xml",
        ".bmp": "image/bmp",
        ".ico": "image/x-icon",
        ".avif": "image/avif",
        ".tif": "image/tiff",
        ".tiff": "image/tiff",
        ".apng": "image/apng",
        ".heic": "image/heic",
        ".heif": "image/heif",
    }
    data = path.read_bytes()
    ctype = ext_mime.get(path.suffix.lower())
    if not ctype:
        ctype, _ = mimetypes.guess_type(str(path))
    if not ctype:
        if data.startswith(b"\x89PNG"):
            ctype = "image/png"
        elif data.startswith(b"\xff\xd8\xff"):
            ctype = "image/jpeg"
        elif data.startswith(b"GIF8"):
            ctype = "image/gif"
        elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            ctype = "image/webp"
        elif b"<svg" in data[:256].lower():
            ctype = "image/svg+xml"
        else:
            ctype = "application/octet-stream"

    resp = HttpResponse(data, content_type=ctype)
    resp["Content-Disposition"] = f'inline; filename="{path.name}"'
    resp["Cache-Control"] = "no-cache"
    return resp


def weekly_contest_image_api(request, contest_id):
    """GET /api/test-series/weekly-contests/<contest_id>/image/ - Serve contest banner image (all formats)."""
    path = resolve_contest_banner_path(contest_id)
    if not path:
        raise Http404("Banner image not found")
    return _serve_image_bytes_response(path)


# =========================================================
# ADVERTISEMENTS & BANNERS ROUTES (ADMIN & CANDIDATE)
# =========================================================

def admin_advertisements_list_api(request):
    """GET /api/test-series/admin/advertisements/ - List all advertisements for admin."""
    if not is_admin_authenticated(request):
        return JsonResponse({"status": "error", "message": "Admin authentication required"}, status=401)
    return JsonResponse({"status": "success", "advertisements": list_advertisements(active_only=False)})


@csrf_exempt
def admin_advertisements_create_api(request):
    """POST /api/test-series/admin/advertisements/create/ - Create an institute/college advertisement banner."""
    if not is_admin_authenticated(request):
        return JsonResponse({"status": "error", "message": "Admin authentication required"}, status=401)
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")

    banner_file = request.FILES.get("banner_image") if request.FILES else None
    content_type = request.content_type or ""
    if "multipart/form-data" in content_type or request.POST:
        body = request.POST
        active = str(body.get("active", "true")).lower() in ("1", "true", "yes", "on")
    else:
        try:
            body = json.loads(request.body.decode("utf-8")) if request.body else {}
        except Exception:
            body = {}
        active = bool(body.get("active", True))

    ad = create_advertisement(
        title=body.get("title", ""),
        institute_name=body.get("institute_name", ""),
        category=body.get("category", ""),
        description=body.get("description", ""),
        target_url=body.get("target_url", ""),
        active=active,
        start_at=body.get("start_at") or None,
        end_at=body.get("end_at") or None,
        banner_image_file=banner_file,
    )
    return JsonResponse({"status": "success", "advertisement": ad})


@csrf_exempt
def admin_advertisement_action_api(request, ad_id):
    """POST /api/test-series/admin/advertisements/<ad_id>/action/ - Toggle active or delete advertisement."""
    if not is_admin_authenticated(request):
        return JsonResponse({"status": "error", "message": "Admin authentication required"}, status=401)
    if request.method != "POST":
        return HttpResponseBadRequest("POST required")
    try:
        body = json.loads(request.body.decode("utf-8")) if request.body else {}
    except Exception:
        body = {}
    action = (body.get("action") or "").strip()
    res = perform_ad_action(ad_id, action)
    return JsonResponse(res, status=200 if res.get("status") == "success" else 404)


def candidate_advertisements_api(request):
    """GET /api/test-series/advertisements/ - List active advertisements for candidate portal."""
    return JsonResponse({"status": "success", "advertisements": list_advertisements(active_only=True)})


def advertisement_image_api(request, ad_id):
    """GET /api/test-series/advertisements/<ad_id>/image/ - Serve advertisement banner image."""
    path = resolve_ad_banner_path(ad_id)
    if not path:
        raise Http404("Advertisement image not found")
    return _serve_image_bytes_response(path)
