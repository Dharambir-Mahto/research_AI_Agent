"""
Admin Configuration for UPSC Test Series:
Manages global MCQ counts, section allocations, passing criteria, course/subject visibility, and credentials.
"""
import json
from pathlib import Path
from typing import Dict, Any, List
from test_series.models import UPSC_SUBJECTS, EXAM_SERIES_REGISTRY

CONFIG_FILE = Path(__file__).resolve().parent / "admin_config.json"

DEFAULT_COURSES_CONFIG = {
    "UPSC": {"enabled": False, "enabled_subjects": []},
    "State_PCS": {"enabled": False, "enabled_subjects": []},
    "SSC": {"enabled": False, "enabled_subjects": []},
    "Banking": {"enabled": False, "enabled_subjects": []},
}

DEFAULT_CONFIG = {
    "admin_username": "admin_1112",
    "admin_password": "1112",
    "default_question_count": 10,
    "available_question_counts": [5, 10, 15, 20, 25, 30, 50],
    "max_questions_per_test": 50,
    "upsc_marks_per_correct": 2.0,
    "upsc_negative_penalty": 0.66,
    "passing_percentage": 60.0,
    "time_per_question_seconds": 120,
    "allow_dynamic_rag_fallback": True,
    "courses_config": DEFAULT_COURSES_CONFIG,
    "deleted_courses": [],
    "deleted_subjects": [],
    "custom_courses": {},
    "custom_subjects": {},
    "subject_mcq_limits": {
        "Indian_Polity": {"max_questions": 50, "default_questions": 10},
        "History": {"max_questions": 50, "default_questions": 10},
        "Geography": {"max_questions": 50, "default_questions": 10},
        "Economy": {"max_questions": 50, "default_questions": 10},
        "Environment": {"max_questions": 50, "default_questions": 10},
        "Science_and_Technology": {"max_questions": 50, "default_questions": 10},
        "Art_and_Culture": {"max_questions": 50, "default_questions": 10},
        "Ethics": {"max_questions": 50, "default_questions": 10}
    }
}


def load_admin_config() -> Dict[str, Any]:
    """Load config from disk or return default."""
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                # Merge defaults for any missing keys
                cfg = dict(DEFAULT_CONFIG)
                cfg.update(data)
                if "courses_config" not in data:
                    cfg["courses_config"] = {
                        k: dict(v) for k, v in DEFAULT_COURSES_CONFIG.items()
                    }
                return cfg
        except Exception:
            pass
    return dict(DEFAULT_CONFIG)


def save_admin_config(new_config: Dict[str, Any]) -> Dict[str, Any]:
    """Save config to disk."""
    cfg = load_admin_config()
    cfg.update(new_config)
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception as e:
        print("[ADMIN CONFIG] Failed to save config:", e)
    return cfg


def get_all_subjects_merged() -> Dict[str, Any]:
    """Return all built-in course subjects merged with any admin-created custom subjects."""
    cfg = load_admin_config()
    deleted_subjects = set(cfg.get("deleted_subjects") or [])
    merged = {k: dict(v) for k, v in UPSC_SUBJECTS.items() if k not in deleted_subjects}
    for cinfo in EXAM_SERIES_REGISTRY.values():
        for sid, sinfo in (cinfo.get("subjects") or {}).items():
            if sid not in merged and sid not in deleted_subjects:
                merged[sid] = dict(sinfo)
    custom_subjects = cfg.get("custom_subjects") or {}
    for sid, sinfo in custom_subjects.items():
        if sid not in deleted_subjects:
            merged[sid] = dict(sinfo)
    return merged


def get_all_courses_merged() -> Dict[str, Any]:
    """Return built-in EXAM_SERIES_REGISTRY merged with custom courses and visibility config."""
    cfg = load_admin_config()
    courses_cfg = cfg.get("courses_config") or {}
    deleted_courses = set(cfg.get("deleted_courses") or [])
    deleted_subjects = set(cfg.get("deleted_subjects") or [])
    all_subjects = get_all_subjects_merged()
    custom_subjects = cfg.get("custom_subjects") or {}

    def _subjects_for_course(cid: str, base_subjects: Dict[str, Any]) -> Dict[str, Any]:
        subj_map = {k: dict(v) for k, v in base_subjects.items() if k not in deleted_subjects}
        for sid, sinfo in custom_subjects.items():
            if sid in deleted_subjects:
                continue
            target_cid = sinfo.get("course_id")
            if not target_cid or target_cid == cid:
                subj_map[sid] = dict(sinfo)
        return subj_map

    merged = {}
    for cid, cinfo in EXAM_SERIES_REGISTRY.items():
        if cid in deleted_courses:
            continue
        entry = dict(cinfo)
        entry["subjects"] = _subjects_for_course(cid, cinfo.get("subjects") or UPSC_SUBJECTS)
        c_state = courses_cfg.get(cid, {"enabled": False, "enabled_subjects": []})
        entry["enabled"] = bool(c_state.get("enabled", False))
        entry["enabled_subjects"] = list(c_state.get("enabled_subjects", []))
        entry["is_custom"] = False
        merged[cid] = entry

    custom_courses = cfg.get("custom_courses") or {}
    for cid, cinfo in custom_courses.items():
        entry = dict(cinfo)
        entry["subjects"] = _subjects_for_course(cid, cinfo.get("subjects") or all_subjects)
        c_state = courses_cfg.get(cid, {"enabled": False, "enabled_subjects": []})
        entry["enabled"] = bool(c_state.get("enabled", False))
        entry["enabled_subjects"] = list(c_state.get("enabled_subjects", []))
        entry["is_custom"] = True
        merged[cid] = entry

    return merged


def verify_admin_credentials(username: str, password: str) -> bool:
    """Verify admin login credentials (admin_1112 / 1112)."""
    cfg = load_admin_config()
    return (
        username.strip() == cfg.get("admin_username", "admin_1112") and
        password.strip() == cfg.get("admin_password", "1112")
    )
