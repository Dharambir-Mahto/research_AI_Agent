"""
Weekly Online Test / Contest Service.
Manages creation, scheduling, weekly auto-start, candidate participation,
optional dismissal, evaluation, and leaderboard ranking.
"""
import asyncio
import json
import random
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from test_series.admin_config import get_all_courses_merged, get_all_subjects_merged, load_admin_config
from test_series.services.mcq_generation_service import generate_upsc_mcq, MissingPYQDataError
from test_series.services.vector_store_service import get_subject_stats

CONTESTS_FILE = Path(__file__).resolve().parent.parent / "weekly_contests.json"
CONTEST_IMAGES_DIR = Path(__file__).resolve().parent.parent.parent / "uploads" / "contests"

DIFFICULTY_QUESTION_SECONDS = {
    "Easy": 60,
    "Medium": 90,
    "Hard": 120,
}


def _question_time_limit(difficulty: str) -> int:
    return DIFFICULTY_QUESTION_SECONDS.get((difficulty or "Medium").strip().title(), 90)


def _now() -> datetime:
    """Return current local naive datetime for consistent scheduling comparisons."""
    return datetime.now()


def _parse_dt(val: Optional[str]) -> Optional[datetime]:
    if not val:
        return None
    try:
        # Strip trailing Z or timezone offset if present to compare with naive local _now()
        clean = val.strip()
        if clean.endswith("Z"):
            clean = clean[:-1]
        if "+" in clean and len(clean) > 19:
            clean = clean.split("+", 1)[0]
        return datetime.fromisoformat(clean)
    except Exception:
        return None


def _iso_week_key(dt: datetime) -> str:
    iso = dt.isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


def _load_contests() -> Dict[str, Dict[str, Any]]:
    if CONTESTS_FILE.exists():
        try:
            with open(CONTESTS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    return {}


def _save_contests(contests: Dict[str, Dict[str, Any]]) -> None:
    try:
        CONTESTS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(CONTESTS_FILE, "w", encoding="utf-8") as f:
            json.dump(contests, f, indent=2)
    except Exception as e:
        print("[WEEKLY CONTEST] Failed to save contests:", e)


async def _generate_contest_questions(
    exam: str,
    subject: str,
    difficulty: str,
    total_questions: int,
) -> List[Dict[str, Any]]:
    """Generate a fixed set of MCQs across all subjects of the selected course."""
    all_courses = get_all_courses_merged()
    all_subjects = get_all_subjects_merged()

    course_info = all_courses.get(exam) or {}
    if course_info.get("requires_course_pyq_upload"):
        course_label = course_info.get("short_name") or exam
        raise MissingPYQDataError(
            f"No PYQ PDFs are ingested for course '{course_label}'. "
            "Please upload and ingest Previous Year Question (PYQ) PDFs in Admin -> PDF Ingestion first."
        )
    course_subjects = list((course_info.get("subjects") or {}).keys())
    enabled_course_subjects = [
        sid for sid in (course_info.get("enabled_subjects") or []) if sid in all_subjects
    ]

    if subject and subject != "ALL" and subject in all_subjects:
        target_subjects = [subject]
    elif enabled_course_subjects:
        target_subjects = enabled_course_subjects
    elif course_subjects:
        target_subjects = course_subjects
    else:
        target_subjects = list(all_subjects.keys()) or ["Indian_Polity"]

    stats_subjects = get_subject_stats().get("subjects", {})
    pyq_ready_subjects = [
        sid for sid in target_subjects
        if stats_subjects.get(sid, {}).get("pyq_chunks", 0) > 0
    ]
    if not pyq_ready_subjects:
        course_label = course_info.get("short_name") or exam
        raise MissingPYQDataError(
            f"No PYQ PDFs are ingested for course '{course_label}'. "
            "Please upload and ingest Previous Year Question (PYQ) PDFs in Admin -> PDF Ingestion first."
        )
    target_subjects = pyq_ready_subjects

    random.shuffle(target_subjects)
    diff_cycle = ["Easy", "Medium", "Hard"]
    sem = asyncio.Semaphore(5)

    # Precompute per-subject pattern counter so each subject rotates evenly across its own detected PYQ patterns
    subject_occurrence: Dict[str, int] = {}
    generation_plan = []
    for i in range(max(1, int(total_questions))):
        subj = target_subjects[i % len(target_subjects)]
        subj_info = all_subjects.get(subj, {})
        topics = list(subj_info.get("topics") or [subj.replace("_", " ")])
        subj_q_index = subject_occurrence.get(subj, 0)
        subject_occurrence[subj] = subj_q_index + 1
        topic = topics[subj_q_index % len(topics)]
        q_diff = diff_cycle[i % len(diff_cycle)] if (difficulty == "Mixed") else (difficulty or "Medium")
        generation_plan.append((subj, topic, q_diff, subj_q_index))

    async def _gen_one(subj: str, topic: str, q_diff: str, subj_q_index: int) -> Dict[str, Any]:
        async with sem:
            mcq = await generate_upsc_mcq(
                subject=subj,
                topic=topic,
                difficulty=q_diff,
                previous_questions=[],
                q_index=subj_q_index,
            )
        q_dict = mcq.to_dict(include_answer=True)
        q_dict["subject"] = subj
        q_dict["difficulty"] = q_diff
        q_dict["time_limit_seconds"] = _question_time_limit(q_diff)
        return q_dict

    tasks = [_gen_one(subj, topic, q_diff, subj_q_index) for (subj, topic, q_diff, subj_q_index) in generation_plan]
    return await asyncio.gather(*tasks)


def sync_contest_schedules() -> Dict[str, Dict[str, Any]]:
    """
    Evaluate scheduled start/end times and weekly auto-start rules.
    Called lazily on contest reads/writes so schedules work reliably without external cron.
    """
    contests = _load_contests()
    now = _now()
    current_week = _iso_week_key(now)
    changed = False
    new_editions: List[Dict[str, Any]] = []

    for cid, c in list(contests.items()):
        status = c.get("status", "scheduled")

        # 1. Scheduled -> Live
        if status == "scheduled":
            sched_start = _parse_dt(c.get("scheduled_start_at"))
            if sched_start and now >= sched_start:
                c["status"] = "live"
                c["started_at"] = now.isoformat()
                if c.get("auto_start_weekly"):
                    c["last_auto_started_week"] = current_week
                changed = True

        # 2. Live -> Ended (if scheduled_end_at passed)
        if c.get("status") == "live":
            sched_end = _parse_dt(c.get("scheduled_end_at"))
            if sched_end and now >= sched_end:
                c["status"] = "ended"
                c["ended_at"] = now.isoformat()
                changed = True

        # 3. Weekly auto-start check for recurring contests
        if c.get("auto_start_weekly") and c.get("last_auto_started_week") != current_week:
            weekly_day = int(c.get("weekly_day", 6))  # default Sunday (6)
            weekly_time = c.get("weekly_time", "10:00")
            try:
                hh, mm = [int(x) for x in weekly_time.split(":", 1)]
            except Exception:
                hh, mm = 10, 0

            # Compute this week's target datetime for (weekly_day, weekly_time)
            days_diff = weekly_day - now.weekday()
            target_dt = (now + timedelta(days=days_diff)).replace(
                hour=hh, minute=mm, second=0, microsecond=0
            )

            # Trigger if we've reached this week's slot and this contest isn't already the active one for this week
            if now >= target_dt:
                if c.get("status") == "scheduled":
                    c["status"] = "live"
                    c["started_at"] = now.isoformat()
                    c["last_auto_started_week"] = current_week
                    duration_hours = int(c.get("weekly_duration_hours") or 24)
                    if not c.get("scheduled_end_at"):
                        c["scheduled_end_at"] = (now + timedelta(hours=duration_hours)).isoformat()
                    changed = True
                elif c.get("status") == "ended":
                    # Spawn a fresh weekly edition
                    c["last_auto_started_week"] = current_week
                    c["auto_start_weekly"] = False  # Hand off recurring flag to the new edition
                    week_num = int(c.get("week_number", 1)) + 1
                    base_title = c.get("base_title") or c.get("title", "Weekly Online Test")
                    duration_hours = int(c.get("weekly_duration_hours") or 24)
                    new_cid = f"wc_{uuid.uuid4().hex[:10]}"
                    # Reuse or shuffle question set immediately so sync stays fast & non-blocking
                    cloned_questions = [dict(q) for q in c.get("questions", [])]
                    random.shuffle(cloned_questions)
                    new_editions.append({
                        "contest_id": new_cid,
                        "base_title": base_title,
                        "title": f"{base_title} (Week #{week_num})",
                        "description": c.get("description", ""),
                        "exam": c.get("exam", "UPSC"),
                        "subject": c.get("subject", "ALL"),
                        "difficulty": c.get("difficulty", "Medium"),
                        "total_questions": c.get("total_questions", len(cloned_questions) or 10),
                        "duration_minutes": c.get("duration_minutes", 20),
                        "marks_per_correct": c.get("marks_per_correct", 2.0),
                        "negative_penalty": c.get("negative_penalty", 0.66),
                        "passing_percentage": c.get("passing_percentage", 60.0),
                        "status": "live",
                        "scheduled_start_at": target_dt.isoformat(),
                        "scheduled_end_at": (now + timedelta(hours=duration_hours)).isoformat(),
                        "started_at": now.isoformat(),
                        "ended_at": None,
                        "created_at": now.isoformat(),
                        "auto_start_weekly": True,
                        "weekly_day": weekly_day,
                        "weekly_time": weekly_time,
                        "weekly_duration_hours": duration_hours,
                        "last_auto_started_week": current_week,
                        "week_number": week_num,
                        "banner_image_url": c.get("banner_image_url"),
                        "banner_image_filename": c.get("banner_image_filename"),
                        "questions": cloned_questions,
                        "attempts": {},
                        "dismissed_by": [],
                    })
                    changed = True

    for ed in new_editions:
        contests[ed["contest_id"]] = ed

    if changed:
        _save_contests(contests)

    return contests


async def create_weekly_contest(
    title: str,
    subject: str = "ALL",
    exam: str = "UPSC",
    difficulty: str = "Medium",
    total_questions: int = 10,
    duration_minutes: int = 20,
    marks_per_correct: Optional[float] = None,
    negative_penalty: Optional[float] = None,
    passing_percentage: Optional[float] = None,
    start_now: bool = False,
    scheduled_start_at: Optional[str] = None,
    scheduled_end_at: Optional[str] = None,
    auto_start_weekly: bool = False,
    weekly_day: int = 6,
    weekly_time: str = "10:00",
    weekly_duration_hours: int = 24,
    description: str = "",
    banner_image_file: Any = None,
) -> Dict[str, Any]:
    """Create a new weekly online test contest and generate its shared question bank."""
    cfg = load_admin_config()
    m_correct = float(marks_per_correct if marks_per_correct is not None else cfg.get("upsc_marks_per_correct", 2.0))
    n_penalty = float(negative_penalty if negative_penalty is not None else cfg.get("upsc_negative_penalty", 0.66))
    p_pct = float(passing_percentage if passing_percentage is not None else cfg.get("passing_percentage", 60.0))

    q_count = max(1, min(int(total_questions), 50))
    dur_mins = max(1, int(duration_minutes))

    questions = await _generate_contest_questions(
        exam=exam or "UPSC",
        subject=subject,
        difficulty=difficulty,
        total_questions=q_count,
    )

    now = _now()
    contest_id = f"wc_{uuid.uuid4().hex[:10]}"
    clean_title = (title or "").strip() or "Weekly All-India Online Test"

    status = "live" if start_now else "scheduled"
    started_at = now.isoformat() if start_now else None

    if not start_now and scheduled_start_at:
        parsed_start = _parse_dt(scheduled_start_at)
        if parsed_start and parsed_start <= now:
            status = "live"
            started_at = now.isoformat()

    if auto_start_weekly and not scheduled_start_at and not start_now:
        # Compute next occurrence of (weekly_day, weekly_time)
        try:
            hh, mm = [int(x) for x in weekly_time.split(":", 1)]
        except Exception:
            hh, mm = 10, 0
        days_ahead = (int(weekly_day) - now.weekday()) % 7
        candidate_dt = (now + timedelta(days=days_ahead)).replace(hour=hh, minute=mm, second=0, microsecond=0)
        if candidate_dt <= now:
            candidate_dt += timedelta(days=7)
        scheduled_start_at = candidate_dt.isoformat()

    banner_image_url = None
    banner_image_filename = None
    if banner_image_file is not None:
        try:
            CONTEST_IMAGES_DIR.mkdir(parents=True, exist_ok=True)
            orig_name = Path(getattr(banner_image_file, "name", "banner.png")).name
            ext = Path(orig_name).suffix.lower() or ".png"
            allowed_exts = {
                ".png", ".jpg", ".jpeg", ".jfif", ".webp", ".gif",
                ".svg", ".bmp", ".ico", ".avif", ".tif", ".tiff", ".apng", ".heic", ".heif"
            }
            if ext not in allowed_exts:
                ext = ".png"
            fname = f"{contest_id}{ext}"
            dest = CONTEST_IMAGES_DIR / fname
            with open(dest, "wb") as f:
                if hasattr(banner_image_file, "chunks"):
                    for chunk in banner_image_file.chunks():
                        f.write(chunk)
                else:
                    f.write(banner_image_file.read())
            banner_image_filename = fname
            banner_image_url = f"/api/test-series/weekly-contests/{contest_id}/image/"
        except Exception as e:
            print("[WEEKLY CONTEST] Failed to save banner image:", e)

    contest = {
        "contest_id": contest_id,
        "base_title": clean_title,
        "title": clean_title,
        "description": (description or "").strip(),
        "banner_image_url": banner_image_url,
        "banner_image_filename": banner_image_filename,
        "exam": exam or "UPSC",
        "subject": subject or "ALL",
        "difficulty": difficulty or "Medium",
        "total_questions": len(questions),
        "duration_minutes": dur_mins,
        "marks_per_correct": m_correct,
        "negative_penalty": n_penalty,
        "passing_percentage": p_pct,
        "status": status,
        "scheduled_start_at": scheduled_start_at or None,
        "scheduled_end_at": scheduled_end_at or None,
        "started_at": started_at,
        "ended_at": None,
        "created_at": now.isoformat(),
        "auto_start_weekly": bool(auto_start_weekly),
        "weekly_day": int(weekly_day),
        "weekly_time": weekly_time or "10:00",
        "weekly_duration_hours": int(weekly_duration_hours or 24),
        "last_auto_started_week": _iso_week_key(now) if (status == "live" and auto_start_weekly) else None,
        "week_number": 1,
        "questions": questions,
        "attempts": {},
        "dismissed_by": [],
    }

    contests = _load_contests()
    contests[contest_id] = contest
    _save_contests(contests)
    return _contest_summary(contest)


def _contest_summary(c: Dict[str, Any], candidate_id: Optional[str] = None) -> Dict[str, Any]:
    attempts = c.get("attempts") or {}
    submitted_attempts = [a for a in attempts.values() if a.get("status") == "submitted"]
    dismissed_by = c.get("dismissed_by") or []

    my_attempt = attempts.get(candidate_id) if candidate_id else None
    my_rank = None
    if candidate_id and my_attempt and my_attempt.get("status") == "submitted":
        lb = build_leaderboard(c)
        for row in lb:
            if row["candidate_id"] == candidate_id:
                my_rank = row["rank"]
                break

    all_courses = get_all_courses_merged()
    exam_id = c.get("exam", "UPSC")
    course_info = all_courses.get(exam_id) or {}
    course_name = course_info.get("short_name") or course_info.get("name") or exam_id.replace("_", " ")

    return {
        "contest_id": c["contest_id"],
        "title": c.get("title", "Weekly Online Test"),
        "description": c.get("description", ""),
        "exam": exam_id,
        "course_name": course_name,
        "subject": c.get("subject", "ALL"),
        "difficulty": c.get("difficulty", "Medium"),
        "total_questions": c.get("total_questions", len(c.get("questions", []))),
        "duration_minutes": c.get("duration_minutes", 20),
        "marks_per_correct": c.get("marks_per_correct", 2.0),
        "negative_penalty": c.get("negative_penalty", 0.66),
        "passing_percentage": c.get("passing_percentage", 60.0),
        "status": c.get("status", "scheduled"),
        "scheduled_start_at": c.get("scheduled_start_at"),
        "scheduled_end_at": c.get("scheduled_end_at"),
        "started_at": c.get("started_at"),
        "ended_at": c.get("ended_at"),
        "created_at": c.get("created_at"),
        "auto_start_weekly": bool(c.get("auto_start_weekly", False)),
        "weekly_day": c.get("weekly_day", 6),
        "weekly_time": c.get("weekly_time", "10:00"),
        "weekly_duration_hours": c.get("weekly_duration_hours", 24),
        "week_number": c.get("week_number", 1),
        "banner_image_url": c.get("banner_image_url"),
        "participants_count": len(submitted_attempts),
        "is_dismissed": bool(candidate_id and candidate_id in dismissed_by),
        "my_status": my_attempt.get("status") if my_attempt else None,
        "my_marks": my_attempt.get("marks") if my_attempt else None,
        "my_max_marks": my_attempt.get("max_marks") if my_attempt else None,
        "my_percentage": my_attempt.get("percentage") if my_attempt else None,
        "my_rank": my_rank,
    }


def list_all_contests_admin() -> List[Dict[str, Any]]:
    contests = sync_contest_schedules()
    items = [_contest_summary(c) for c in contests.values()]
    items.sort(key=lambda x: x.get("created_at") or "", reverse=True)
    return items


def list_contests_for_candidate(candidate_id: Optional[str] = None, exam: Optional[str] = None) -> List[Dict[str, Any]]:
    contests = sync_contest_schedules()
    exam_norm = (exam or "").strip().lower().replace(" ", "_")
    filtered_contests = []
    for c in contests.values():
        if exam_norm:
            c_exam = (c.get("exam") or "UPSC").strip().lower().replace(" ", "_")
            c_course = (c.get("course_name") or "").strip().lower().replace(" ", "_")
            if exam_norm != c_exam and exam_norm != c_course:
                continue
        filtered_contests.append(c)

    items = [_contest_summary(c, candidate_id=candidate_id) for c in filtered_contests]
    # Sort: live first, then scheduled, then ended; newest within each group
    order = {"live": 0, "scheduled": 1, "ended": 2}
    items.sort(key=lambda x: (order.get(x.get("status", "ended"), 9), -(datetime.fromisoformat(x["created_at"]).timestamp() if x.get("created_at") else 0)))
    return items


def perform_admin_contest_action(contest_id: str, action: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    contests = sync_contest_schedules()
    c = contests.get(contest_id)
    if not c:
        return {"status": "error", "message": "Contest not found."}

    now = _now()
    payload = payload or {}

    if action == "start":
        c["status"] = "live"
        c["started_at"] = now.isoformat()
        c["ended_at"] = None
        if c.get("auto_start_weekly"):
            c["last_auto_started_week"] = _iso_week_key(now)
    elif action == "end":
        c["status"] = "ended"
        c["ended_at"] = now.isoformat()
    elif action == "reopen":
        c["status"] = "live"
        c["ended_at"] = None
        if not c.get("started_at"):
            c["started_at"] = now.isoformat()
    elif action == "toggle_auto_start":
        c["auto_start_weekly"] = not bool(c.get("auto_start_weekly", False))
        if "weekly_day" in payload:
            c["weekly_day"] = int(payload["weekly_day"])
        if "weekly_time" in payload:
            c["weekly_time"] = str(payload["weekly_time"])
    elif action == "update_schedule":
        if "scheduled_start_at" in payload:
            c["scheduled_start_at"] = payload["scheduled_start_at"] or None
        if "scheduled_end_at" in payload:
            c["scheduled_end_at"] = payload["scheduled_end_at"] or None
        if "auto_start_weekly" in payload:
            c["auto_start_weekly"] = bool(payload["auto_start_weekly"])
        if "weekly_day" in payload:
            c["weekly_day"] = int(payload["weekly_day"])
        if "weekly_time" in payload:
            c["weekly_time"] = str(payload["weekly_time"])
    elif action == "delete":
        del contests[contest_id]
        _save_contests(contests)
        return {"status": "success", "message": "Contest deleted."}
    else:
        return {"status": "error", "message": f"Unknown action: {action}"}

    _save_contests(contests)
    return {"status": "success", "contest": _contest_summary(c)}


def dismiss_contest_for_candidate(contest_id: str, candidate_id: str) -> Dict[str, Any]:
    contests = sync_contest_schedules()
    c = contests.get(contest_id)
    if not c:
        return {"status": "error", "message": "Contest not found."}
    dismissed = list(c.get("dismissed_by") or [])
    if candidate_id not in dismissed:
        dismissed.append(candidate_id)
        c["dismissed_by"] = dismissed
        _save_contests(contests)
    return {"status": "success", "contest_id": contest_id}


def start_contest_for_candidate(contest_id: str, candidate: Dict[str, Any]) -> Dict[str, Any]:
    contests = sync_contest_schedules()
    c = contests.get(contest_id)
    if not c:
        return {"status": "error", "message": "Contest not found."}

    if c.get("status") != "live":
        return {"status": "error", "message": f"This contest is currently {c.get('status')} and cannot be started."}

    cid = candidate["candidate_id"]
    attempts = c.setdefault("attempts", {})
    existing = attempts.get(cid)

    if existing and existing.get("status") == "submitted":
        return {
            "status": "already_submitted",
            "message": "You have already completed this weekly contest.",
            "contest": _contest_summary(c, candidate_id=cid),
            "leaderboard": build_leaderboard(c),
        }

    if not existing:
        attempts[cid] = {
            "candidate_id": cid,
            "candidate_name": candidate.get("name", "Candidate"),
            "candidate_email": candidate.get("email", ""),
            "status": "in_progress",
            "started_at": _now().isoformat(),
            "submitted_at": None,
            "time_taken_seconds": 0,
            "answers": {},
        }
        _save_contests(contests)

    # Return sanitized questions (no correct_answer / explanation) with per-question difficulty time limit
    safe_questions = []
    for idx, q in enumerate(c.get("questions", [])):
        q_diff = q.get("difficulty", c.get("difficulty", "Medium"))
        safe_questions.append({
            "index": idx,
            "question_id": q.get("question_id"),
            "question": q.get("question"),
            "options": q.get("options"),
            "topic": q.get("topic", ""),
            "difficulty": q_diff,
            "subject": q.get("subject", c.get("subject")),
            "time_limit_seconds": q.get("time_limit_seconds") or _question_time_limit(q_diff),
        })

    return {
        "status": "success",
        "contest": _contest_summary(c, candidate_id=cid),
        "questions": safe_questions,
        "saved_answers": attempts[cid].get("answers", {}),
    }


def submit_contest_for_candidate(
    contest_id: str,
    candidate: Dict[str, Any],
    answers: Dict[str, str],
    time_taken_seconds: int = 0,
) -> Dict[str, Any]:
    contests = sync_contest_schedules()
    c = contests.get(contest_id)
    if not c:
        return {"status": "error", "message": "Contest not found."}

    cid = candidate["candidate_id"]
    attempts = c.setdefault("attempts", {})
    existing = attempts.get(cid)
    if existing and existing.get("status") == "submitted":
        return {
            "status": "success",
            "already_submitted": True,
            "contest": _contest_summary(c, candidate_id=cid),
            "result": existing,
            "leaderboard": build_leaderboard(c),
            "review": _build_review(c, existing.get("answers", {})),
        }

    questions = c.get("questions", [])
    m_correct = float(c.get("marks_per_correct", 2.0))
    n_penalty = float(c.get("negative_penalty", 0.66))
    total_q = len(questions)
    max_marks = round(total_q * m_correct, 2)

    norm_answers = {str(k): str(v).strip().upper() for k, v in (answers or {}).items() if v}

    correct_count = 0
    incorrect_count = 0
    unattempted_count = 0

    for idx, q in enumerate(questions):
        user_ans = norm_answers.get(str(idx))
        corr_ans = str(q.get("correct_answer", "")).strip().upper()
        if not user_ans:
            unattempted_count += 1
        elif user_ans == corr_ans:
            correct_count += 1
        else:
            incorrect_count += 1

    marks = round((correct_count * m_correct) - (incorrect_count * n_penalty), 2)
    percentage = round((marks / max_marks) * 100, 2) if max_marks > 0 else 0.0
    accuracy = round((correct_count / total_q) * 100, 2) if total_q > 0 else 0.0

    started_at = existing.get("started_at") if existing else _now().isoformat()
    submitted_at = _now().isoformat()

    attempt_record = {
        "candidate_id": cid,
        "candidate_name": candidate.get("name", "Candidate"),
        "candidate_email": candidate.get("email", ""),
        "status": "submitted",
        "started_at": started_at,
        "submitted_at": submitted_at,
        "time_taken_seconds": max(0, int(time_taken_seconds or 0)),
        "answers": norm_answers,
        "correct_count": correct_count,
        "incorrect_count": incorrect_count,
        "unattempted_count": unattempted_count,
        "total_questions": total_q,
        "marks": marks,
        "max_marks": max_marks,
        "percentage": percentage,
        "accuracy": accuracy,
    }
    attempts[cid] = attempt_record
    _save_contests(contests)

    lb = build_leaderboard(c)
    my_rank = next((r["rank"] for r in lb if r["candidate_id"] == cid), None)

    return {
        "status": "success",
        "contest": _contest_summary(c, candidate_id=cid),
        "result": {**attempt_record, "rank": my_rank},
        "leaderboard": lb,
        "review": _build_review(c, norm_answers),
    }


def _build_review(c: Dict[str, Any], user_answers: Dict[str, str]) -> List[Dict[str, Any]]:
    review = []
    for idx, q in enumerate(c.get("questions", [])):
        u_ans = user_answers.get(str(idx))
        corr = str(q.get("correct_answer", "")).strip().upper()
        review.append({
            "index": idx,
            "question": q.get("question"),
            "options": q.get("options"),
            "user_answer": u_ans,
            "correct_answer": corr,
            "is_correct": u_ans == corr,
            "explanation": q.get("explanation", ""),
            "topic": q.get("topic", ""),
            "subject": q.get("subject", c.get("subject")),
        })
    return review


def build_leaderboard(c: Dict[str, Any]) -> List[Dict[str, Any]]:
    attempts = c.get("attempts") or {}
    submitted = [a for a in attempts.values() if a.get("status") == "submitted"]

    # Rank by marks DESC, percentage DESC, time_taken_seconds ASC, submitted_at ASC
    submitted.sort(
        key=lambda a: (
            -float(a.get("marks", 0.0)),
            -float(a.get("percentage", 0.0)),
            int(a.get("time_taken_seconds", 999999)),
            a.get("submitted_at") or "",
        )
    )

    leaderboard = []
    for idx, a in enumerate(submitted, start=1):
        leaderboard.append({
            "rank": idx,
            "candidate_id": a.get("candidate_id"),
            "candidate_name": a.get("candidate_name", "Candidate"),
            "marks": a.get("marks", 0.0),
            "max_marks": a.get("max_marks", 0.0),
            "percentage": a.get("percentage", 0.0),
            "accuracy": a.get("accuracy", 0.0),
            "correct_count": a.get("correct_count", 0),
            "incorrect_count": a.get("incorrect_count", 0),
            "unattempted_count": a.get("unattempted_count", 0),
            "total_questions": a.get("total_questions", 0),
            "time_taken_seconds": a.get("time_taken_seconds", 0),
            "submitted_at": a.get("submitted_at"),
        })
    return leaderboard


def resolve_contest_banner_path(contest_id: str) -> Optional[Path]:
    contests = _load_contests()
    c = contests.get(contest_id)
    if not c:
        return None
    fname = c.get("banner_image_filename")
    if not fname:
        return None
    path = CONTEST_IMAGES_DIR / Path(fname).name
    return path if path.is_file() else None


def get_contest_leaderboard(contest_id: str, candidate_id: Optional[str] = None) -> Dict[str, Any]:
    contests = sync_contest_schedules()
    c = contests.get(contest_id)
    if not c:
        return {"status": "error", "message": "Contest not found."}

    lb = build_leaderboard(c)
    my_attempt = (c.get("attempts") or {}).get(candidate_id) if candidate_id else None
    my_result = None
    review = None
    if my_attempt and my_attempt.get("status") == "submitted":
        my_rank = next((r["rank"] for r in lb if r["candidate_id"] == candidate_id), None)
        my_result = {**my_attempt, "rank": my_rank}
        review = _build_review(c, my_attempt.get("answers", {}))

    return {
        "status": "success",
        "contest": _contest_summary(c, candidate_id=candidate_id),
        "leaderboard": lb,
        "my_result": my_result,
        "review": review,
    }


def remove_candidate_from_contests(candidate_id: str) -> int:
    """Remove a deleted candidate's attempts and dismissal records across all weekly contests."""
    if not candidate_id:
        return 0
    contests = _load_contests()
    modified = 0
    for c in contests.values():
        changed = False
        attempts = c.get("attempts")
        if isinstance(attempts, dict) and candidate_id in attempts:
            del attempts[candidate_id]
            changed = True
        dismissed = c.get("dismissed_by")
        if isinstance(dismissed, list) and candidate_id in dismissed:
            c["dismissed_by"] = [cid for cid in dismissed if cid != candidate_id]
            changed = True
        if changed:
            modified += 1
    if modified:
        _save_contests(contests)
    return modified
