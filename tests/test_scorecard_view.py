"""Tests for Test Series scorecard results endpoint and template handler."""
import json
import os
import sys
from pathlib import Path

import django
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "web_config.settings")
django.setup()

from django.test import Client  # noqa: E402
from test_series.models import MCQQuestion, TestSession as CandidateTestSession  # noqa: E402
from test_series.services import test_session_service  # noqa: E402


def test_test_series_page_wires_view_result_to_show_results_scorecard():
    client = Client()
    resp = client.get("/test-series/")
    assert resp.status_code == 200
    html = resp.content.decode("utf-8")
    assert "showResultsScorecard(data.evaluation)" in html
    assert "window.renderResults = function(data)" in html


def test_session_results_endpoint_returns_evaluation_with_marking_fields(tmp_path, monkeypatch):
    sessions_file = tmp_path / "sessions.json"
    sessions_file.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(test_session_service, "SESSIONS_FILE", sessions_file)
    monkeypatch.setattr(test_session_service, "_active_sessions", {})

    q1 = MCQQuestion(
        question_id="q1",
        question="Sample Polity question",
        options={"A": "Opt A", "B": "Opt B", "C": "Opt C", "D": "Opt D"},
        correct_answer="A",
        explanation="Opt A is correct.",
        topic="Parliament",
        difficulty="Medium",
    )
    sess = CandidateTestSession(
        session_id="mock_upsc_test123",
        user_id="cand_test",
        exam="UPSC",
        subject="MOCK_UPSC",
        difficulty="Standard PYQ Balance (120m)",
        total_questions=200,
        questions=[q1],
        user_answers={0: "B"},
        status="active",
        is_mock_test=True,
        duration_minutes=120,
    )
    test_session_service._active_sessions["mock_upsc_test123"] = sess

    client = Client()
    resp = client.get("/api/test-series/session/mock_upsc_test123/results/")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "success"
    ev = data["evaluation"]
    assert ev["upsc_marks"] == -0.66
    assert ev["max_marks"] == 400.0
    assert ev["marks_per_correct"] == 2.0
    assert ev["negative_penalty"] == 0.66
    assert len(ev["review"]) == 1
