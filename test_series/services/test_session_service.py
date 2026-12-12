"""
Test Session Management Service.
Handles session state, answer tracking, secure answer hiding, and dynamic question streaming.
"""
import json
import uuid
import random
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, Optional

from test_series.models import TestSession, MCQQuestion, UPSC_SUBJECTS
from test_series.admin_config import get_all_subjects_merged, get_all_courses_merged
from test_series.services.mcq_generation_service import generate_upsc_mcq, MissingPYQDataError
from test_series.services.evaluation_service import evaluate_test_session
from test_series.services.vector_store_service import get_subject_stats

SESSIONS_FILE = Path(__file__).resolve().parent.parent / "sessions.json"

# In-memory sessions cache for instant response
_active_sessions: Dict[str, TestSession] = {}


def _save_sessions_to_disk():
    """Persist active sessions to disk."""
    try:
        data = {}
        for sid, sess in _active_sessions.items():
            # Include questions with correct answers on disk
            data[sid] = {
                "session_id": sess.session_id,
                "user_id": sess.user_id,
                "exam": sess.exam,
                "subject": sess.subject,
                "difficulty": sess.difficulty,
                "total_questions": sess.total_questions,
                "topic": sess.topic,
                "topic_order": getattr(sess, "topic_order", []),
                "is_mock_test": getattr(sess, "is_mock_test", False),
                "duration_minutes": getattr(sess, "duration_minutes", None),
                "mock_plan": getattr(sess, "mock_plan", []),
                "user_answers": sess.user_answers,
                "status": sess.status,
                "created_at": sess.created_at,
                "submitted_at": sess.submitted_at,
                "time_taken_seconds": sess.time_taken_seconds,
                "evaluation": sess.evaluation,
                "questions": [q.to_dict(include_answer=True) for q in sess.questions]
            }
        with open(SESSIONS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception as e:
        pass


def _load_sessions_from_disk():
    """Load persistent sessions from disk."""
    global _active_sessions
    if not SESSIONS_FILE.exists():
        return
    try:
        with open(SESSIONS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        for sid, d in data.items():
            q_objs = []
            for q_data in d.get("questions", []):
                q_objs.append(MCQQuestion(
                    question_id=q_data["question_id"],
                    question=q_data["question"],
                    options=q_data["options"],
                    correct_answer=q_data.get("correct_answer", "A"),
                    explanation=q_data.get("explanation", ""),
                    topic=q_data.get("topic", ""),
                    difficulty=q_data.get("difficulty", "Medium"),
                    source_references=q_data.get("source_references", []),
                    pyq_pattern_used=q_data.get("pyq_pattern_used", "UPSC Statement Based"),
                    subject=q_data.get("subject"),
                    subject_name=q_data.get("subject_name"),
                ))
            sess = TestSession(
                session_id=d["session_id"],
                user_id=d.get("user_id", "default"),
                exam=d.get("exam", "UPSC"),
                subject=d["subject"],
                difficulty=d.get("difficulty", "Medium"),
                total_questions=d.get("total_questions", 5),
                topic=d.get("topic"),
                topic_order=d.get("topic_order", []),
                questions=q_objs,
                user_answers={int(k): v for k, v in d.get("user_answers", {}).items()},
                status=d.get("status", "active"),
                created_at=d.get("created_at"),
                submitted_at=d.get("submitted_at"),
                time_taken_seconds=d.get("time_taken_seconds"),
                evaluation=d.get("evaluation"),
                is_mock_test=bool(d.get("is_mock_test", False)),
                duration_minutes=d.get("duration_minutes"),
                mock_plan=d.get("mock_plan", []),
            )
            _active_sessions[sid] = sess
    except Exception:
        pass

# Initialize from disk
_load_sessions_from_disk()


async def start_test_session(
    user_id: str,
    subject: str,
    difficulty: str = "Medium",
    total_questions: int = 5,
    topic: Optional[str] = None,
    exam: str = "UPSC"
) -> Dict[str, Any]:
    """
    Start a new test session and dynamically generate the first randomized question.
    """
    exam_clean = (exam or "UPSC").replace(" ", "_")
    session_id = f"{exam_clean.lower()}_{uuid.uuid4().hex[:10]}"

    # Setup randomized topic ordering per test session
    subj_info = get_all_subjects_merged().get(subject, {})
    all_subj_topics = list(subj_info.get("topics", [subject.replace("_", " ")]))
    random.shuffle(all_subj_topics)
    topic_order = [topic] if topic else all_subj_topics
    first_topic = topic_order[0]
    
    session = TestSession(
        session_id=session_id,
        user_id=user_id,
        exam=exam or "UPSC",
        subject=subject,
        difficulty=difficulty,
        total_questions=total_questions,
        topic=topic,
        topic_order=topic_order,
        questions=[],
        user_answers={},
        status="active"
    )

    # Dynamically generate Question #1 via RAG pipeline
    q1 = await generate_upsc_mcq(
        subject=subject,
        topic=first_topic,
        difficulty=difficulty,
        previous_questions=[],
        q_index=0
    )
    session.questions.append(q1)

    _active_sessions[session_id] = session
    _save_sessions_to_disk()

    # SECURE RESPONSE: Return question without correct answer or explanation
    return {
        "status": "success",
        "session_id": session_id,
        "exam": session.exam,
        "subject": subject,
        "subject_name": get_all_subjects_merged().get(subject, {}).get("display_name", subject),
        "total_questions": total_questions,
        "current_index": 0,
        "question": q1.to_dict(include_answer=False),
        "user_answer": None
    }


def compute_mock_difficulty_mix(duration_minutes: int, total_questions: int = 200) -> Dict[str, Any]:
    """
    Compute Easy / Medium / Hard question counts based on the chosen time duration.
    - Shorter time (<= 90 min): faster-solving mix (50% Easy, 35% Medium, 15% Hard)
    - Standard time (91 - 150 min): balanced PYQ mix (25% Easy, 50% Medium, 25% Hard)
    - Extended time (> 150 min): deeper analytical mix (15% Easy, 35% Medium, 50% Hard)
    """
    dur = max(30, int(duration_minutes or 120))
    if dur <= 90:
        pcts = {"Easy": 50, "Medium": 35, "Hard": 15}
        profile = "Speed Mode"
    elif dur <= 150:
        pcts = {"Easy": 25, "Medium": 50, "Hard": 25}
        profile = "Standard PYQ Balance"
    else:
        pcts = {"Easy": 15, "Medium": 35, "Hard": 50}
        profile = "Deep Analytical Mode"

    easy_n = round(total_questions * pcts["Easy"] / 100)
    medium_n = round(total_questions * pcts["Medium"] / 100)
    hard_n = max(0, total_questions - easy_n - medium_n)
    return {
        "profile": profile,
        "percentages": pcts,
        "counts": {"Easy": easy_n, "Medium": medium_n, "Hard": hard_n},
    }


async def start_mock_test_session(
    user_id: str,
    exam_id: str = "UPSC",
    duration_minutes: int = 120,
    total_questions: int = 200,
) -> Dict[str, Any]:
    """
    Start a full-course Mock Test (default 200 MCQs) drawing randomly across all
    subjects of the selected course, with Easy/Medium/Hard distribution governed
    by time duration and questions following PYQ patterns.
    """
    courses = get_all_courses_merged()
    course = courses.get(exam_id)
    if not course:
        for cid, cinfo in courses.items():
            if exam_id in (cid, cinfo.get("short_name"), cinfo.get("name")):
                course = cinfo
                exam_id = cid
                break
    if not course:
        course = next(iter(courses.values()), {})
        exam_id = course.get("id", "UPSC")

    if course.get("requires_course_pyq_upload"):
        short_label = course.get("short_name") or exam_id
        raise MissingPYQDataError(
            f"No PYQ PDFs are ingested for course '{short_label}'. "
            "Please upload and ingest Previous Year Question (PYQ) PDFs in Admin -> PDF Ingestion first."
        )

    course_subjects = course.get("subjects") or {}
    enabled_ids = [sid for sid in (course.get("enabled_subjects") or []) if sid in course_subjects]
    subject_ids = enabled_ids if enabled_ids else list(course_subjects.keys())
    if not subject_ids:
        subject_ids = list(UPSC_SUBJECTS.keys())

    # Only include subjects that actually have ingested PYQs; fail fast if none do
    stats_subjects = get_subject_stats().get("subjects", {})
    pyq_ready_subjects = [
        sid for sid in subject_ids
        if stats_subjects.get(sid, {}).get("pyq_chunks", 0) > 0
    ]
    if not pyq_ready_subjects:
        short_label = course.get("short_name") or exam_id
        raise MissingPYQDataError(
            f"No PYQ PDFs are ingested for course '{short_label}'. "
            "Please upload and ingest Previous Year Question (PYQ) PDFs in Admin -> PDF Ingestion first."
        )
    subject_ids = pyq_ready_subjects

    all_subjects_map = get_all_subjects_merged()
    mix_info = compute_mock_difficulty_mix(duration_minutes, total_questions)
    counts = mix_info["counts"]

    # Build randomized difficulty pool
    diff_pool = (
        ["Easy"] * counts["Easy"]
        + ["Medium"] * counts["Medium"]
        + ["Hard"] * counts["Hard"]
    )
    while len(diff_pool) < total_questions:
        diff_pool.append("Medium")
    diff_pool = diff_pool[:total_questions]
    random.shuffle(diff_pool)

    # Build balanced + randomized subject/topic plan across PYQ-ready subjects of the course
    subject_pool = []
    while len(subject_pool) < total_questions:
        shuffled_sids = list(subject_ids)
        random.shuffle(shuffled_sids)
        subject_pool.extend(shuffled_sids)
    subject_pool = subject_pool[:total_questions]
    random.shuffle(subject_pool)

    # Per-subject pattern counter ensures every subject rotates evenly across its own detected PYQ patterns
    subject_occurrence: Dict[str, int] = {}
    mock_plan = []
    for idx in range(total_questions):
        sid = subject_pool[idx]
        sinfo = course_subjects.get(sid) or all_subjects_map.get(sid) or {}
        topics = list(sinfo.get("topics") or [sid.replace("_", " ")])
        chosen_topic = random.choice(topics)
        subj_q_index = subject_occurrence.get(sid, 0)
        subject_occurrence[sid] = subj_q_index + 1
        mock_plan.append({
            "subject": sid,
            "subject_name": sinfo.get("display_name", sid.replace("_", " ")),
            "topic": chosen_topic,
            "difficulty": diff_pool[idx],
            "subject_q_index": subj_q_index,
        })

    short_name = course.get("short_name") or exam_id
    session_id = f"mock_{exam_id.lower().replace(' ', '_')}_{uuid.uuid4().hex[:10]}"

    session = TestSession(
        session_id=session_id,
        user_id=user_id,
        exam=short_name,
        subject=f"MOCK_{exam_id}",
        difficulty=f"{mix_info['profile']} ({duration_minutes}m)",
        total_questions=total_questions,
        topic=None,
        topic_order=[],
        questions=[],
        user_answers={},
        status="active",
        is_mock_test=True,
        duration_minutes=int(duration_minutes),
        mock_plan=mock_plan,
    )

    first_slot = mock_plan[0]
    q1 = await generate_upsc_mcq(
        subject=first_slot["subject"],
        topic=first_slot["topic"],
        difficulty=first_slot["difficulty"],
        previous_questions=[],
        q_index=first_slot.get("subject_q_index", 0),
    )
    q1.subject = first_slot["subject"]
    q1.subject_name = first_slot["subject_name"]
    session.questions.append(q1)

    _active_sessions[session_id] = session
    _save_sessions_to_disk()

    return {
        "status": "success",
        "session_id": session_id,
        "exam": session.exam,
        "subject": session.subject,
        "subject_name": f"{short_name} Full Course Mock Test",
        "is_mock_test": True,
        "duration_minutes": int(duration_minutes),
        "difficulty_mix": mix_info,
        "total_questions": total_questions,
        "current_index": 0,
        "question": q1.to_dict(include_answer=False),
        "user_answer": None,
    }


def get_session(session_id: str) -> Optional[TestSession]:
    """Retrieve an active or completed session."""
    return _active_sessions.get(session_id)


async def get_or_generate_question(session_id: str, q_index: int) -> Dict[str, Any]:
    """
    Get question at q_index. If it hasn't been generated yet, dynamically generate via RAG.
    CRITICAL: Strips correct_answer and explanation for ongoing tests!
    """
    session = get_session(session_id)
    if not session:
        return {"status": "error", "message": "Test session not found."}

    if q_index >= session.total_questions:
        return {"status": "error", "message": "Question index exceeds total questions."}

    # If question already generated, return sanitized
    if q_index < len(session.questions):
        q = session.questions[q_index]
        user_ans = session.user_answers.get(q_index)
        return {
            "status": "success",
            "session_id": session_id,
            "current_index": q_index,
            "total_questions": session.total_questions,
            "question": q.to_dict(include_answer=False),
            "user_answer": user_ans,
            "is_last_question": (q_index == session.total_questions - 1)
        }

    # Dynamically generate questions sequentially up to q_index
    while len(session.questions) <= q_index and len(session.questions) < session.total_questions:
        curr_idx = len(session.questions)
        prev_stems = [item.question for item in session.questions]
        if getattr(session, "is_mock_test", False) and getattr(session, "mock_plan", None) and curr_idx < len(session.mock_plan):
            slot = session.mock_plan[curr_idx]
            target_subject = slot["subject"]
            target_topic = slot["topic"]
            target_difficulty = slot["difficulty"]
            target_subject_name = slot.get("subject_name")
            pattern_q_idx = slot.get("subject_q_index", curr_idx)
        else:
            topics = session.topic_order if getattr(session, "topic_order", None) else [session.topic or session.subject.replace("_", " ")]
            target_subject = session.subject
            target_topic = session.topic if session.topic else topics[curr_idx % len(topics)]
            target_difficulty = session.difficulty
            target_subject_name = None
            pattern_q_idx = curr_idx

        new_q = await generate_upsc_mcq(
            subject=target_subject,
            topic=target_topic,
            difficulty=target_difficulty,
            previous_questions=prev_stems,
            q_index=pattern_q_idx
        )
        new_q.subject = target_subject
        if target_subject_name:
            new_q.subject_name = target_subject_name
        session.questions.append(new_q)

    _save_sessions_to_disk()

    q = session.questions[q_index]
    user_ans = session.user_answers.get(q_index)
    return {
        "status": "success",
        "session_id": session_id,
        "current_index": q_index,
        "total_questions": session.total_questions,
        "question": q.to_dict(include_answer=False),
        "user_answer": user_ans,
        "is_last_question": (q_index == session.total_questions - 1)
    }


def record_user_answer(session_id: str, q_index: int, selected_option: Optional[str]) -> Dict[str, Any]:
    """Save or update user's answer for question at q_index."""
    session = get_session(session_id)
    if not session:
        return {"status": "error", "message": "Session not found."}

    if session.status != "active":
        return {"status": "error", "message": "Cannot modify answers for a submitted test."}

    if selected_option:
        session.user_answers[int(q_index)] = selected_option.upper().strip()
    else:
        session.user_answers.pop(int(q_index), None)

    _save_sessions_to_disk()
    return {
        "status": "success",
        "question_index": q_index,
        "saved_answer": session.user_answers.get(int(q_index)),
        "attempted_count": len(session.user_answers)
    }


def submit_test_session(session_id: str, time_taken_seconds: Optional[int] = None) -> Dict[str, Any]:
    """
    Submit test, lock answers, calculate scores, and unlock full review.
    """
    session = get_session(session_id)
    if not session:
        return {"status": "error", "message": "Session not found."}

    session.status = "submitted"
    session.submitted_at = datetime.utcnow().isoformat()
    if time_taken_seconds:
        session.time_taken_seconds = time_taken_seconds

    # Run evaluation
    evaluation = evaluate_test_session(session)
    session.evaluation = evaluation
    _save_sessions_to_disk()

    return {
        "status": "success",
        "session_id": session_id,
        "subject": session.subject,
        "evaluation": evaluation
    }


def get_test_results(session_id: str) -> Dict[str, Any]:
    """Retrieve evaluated results and review for a submitted test."""
    session = get_session(session_id)
    if not session:
        return {"status": "error", "message": "Session not found."}

    if session.status != "submitted" or not session.evaluation:
        # Evaluate now if not already evaluated
        session.evaluation = evaluate_test_session(session)
        session.status = "submitted"
        _save_sessions_to_disk()

    return {
        "status": "success",
        "session_id": session_id,
        "subject": session.subject,
        "subject_name": (f"{session.exam} Full Course Mock Test" if getattr(session, "is_mock_test", False) else get_all_subjects_merged().get(session.subject, {}).get("display_name", session.subject)),
        "is_mock_test": getattr(session, "is_mock_test", False),
        "duration_minutes": getattr(session, "duration_minutes", None),
        "difficulty": session.difficulty,
        "created_at": session.created_at,
        "submitted_at": session.submitted_at,
        "time_taken_seconds": session.time_taken_seconds,
        "evaluation": session.evaluation
    }


def get_all_sessions_summary(user_id: Optional[str] = None) -> list:
    """Return a summary of test sessions (optionally filtered to a single candidate's user_id)."""
    _load_sessions_from_disk()
    all_subjects_map = get_all_subjects_merged()
    summary = []
    for sid, sess in _active_sessions.items():
        if user_id and sess.user_id != user_id:
            continue
        is_mock = bool(getattr(sess, "is_mock_test", False) or str(sess.subject).startswith("MOCK_"))
        subj_display = (
            f"{sess.exam} Full Course Mock Test"
            if is_mock
            else all_subjects_map.get(sess.subject, {}).get("display_name", sess.subject)
        )
        summary.append({
            "session_id": sid,
            "user_id": sess.user_id,
            "exam": sess.exam,
            "subject": sess.subject,
            "subject_name": subj_display,
            "is_mock_test": is_mock,
            "duration_minutes": getattr(sess, "duration_minutes", None),
            "difficulty": sess.difficulty,
            "total_questions": sess.total_questions,
            "attempted_count": len(sess.user_answers),
            "status": sess.status,
            "created_at": sess.created_at,
            "submitted_at": sess.submitted_at,
            "score_percentage": sess.evaluation.get("score_percentage") if sess.evaluation else None,
            "upsc_marks": sess.evaluation.get("upsc_marks") if sess.evaluation else None,
            "max_marks": sess.evaluation.get("max_marks") if sess.evaluation else None,
        })
    summary.sort(key=lambda x: x.get("created_at") or "", reverse=True)
    return summary


def delete_sessions_for_user(user_id: str) -> int:
    """Delete all test sessions belonging to a specific user_id."""
    if not user_id:
        return 0
    _load_sessions_from_disk()
    to_remove = [sid for sid, sess in _active_sessions.items() if sess.user_id == user_id]
    if not to_remove:
        return 0
    for sid in to_remove:
        _active_sessions.pop(sid, None)
    _save_sessions_to_disk()
    return len(to_remove)

