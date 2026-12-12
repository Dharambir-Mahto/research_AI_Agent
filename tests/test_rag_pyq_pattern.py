"""Tests for dynamic PYQ pattern recognition, prompt conditioning, and LLM response parsing."""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import django
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "web_config.settings")
django.setup()

from test_series.services.pyq_analysis_service import (  # noqa: E402
    classify_pyq_question,
    extract_pyq_patterns_for_subject,
    select_target_pattern_for_question,
    split_pyq_chunk_into_questions,
)
from test_series.services.mcq_generation_service import (  # noqa: E402
    _extract_response_text,
    _parse_json_from_llm_text,
    build_generation_prompt,
    generate_upsc_mcq,
)
from test_series.services.retrieval_service import retrieve_context_for_subject  # noqa: E402


def test_dynamic_pyq_pattern_recognition_across_subjects():
    polity = extract_pyq_patterns_for_subject("Indian_Polity")
    assert polity["has_pyq_data"] is True
    assert "Statement_Based_Multi" in polity["detected_patterns"]
    assert "Negative_Statement" in polity["detected_patterns"]
    assert len(polity["sample_pyq_excerpts"][0]["text"]) > 350

    history = extract_pyq_patterns_for_subject("History")
    assert history["has_pyq_data"] is True
    assert "Chronological_Sequence" in history["detected_patterns"]
    assert "Conceptual_Direct" in history["detected_patterns"]

    art = extract_pyq_patterns_for_subject("Art_and_Culture")
    assert art["has_pyq_data"] is True
    assert "Pair_Matching" in art["detected_patterns"]
    assert "Conceptual_Direct" in art["detected_patterns"]

    scitech = extract_pyq_patterns_for_subject("Science_and_Technology")
    assert scitech["has_pyq_data"] is True
    assert "Statement_Based_2" in scitech["detected_patterns"]


def test_split_and_classify_pyq_question_blocks():
    sample = (
        "Question 1 (2024)\n"
        "Q: Consider the following pairs:\n"
        "1. Sattriya - Assam\n2. Kuchipudi - Andhra Pradesh\n"
        "How many of the pairs given above are correctly matched?\n"
        "(A) Only one pair (B) Only two pairs (C) All three pairs (D) None\n"
        "Question 2 (2024)\n"
        "Q: Which of the following statements is NOT correct?\n"
        "(A) A (B) B (C) C (D) D"
    )
    blocks = split_pyq_chunk_into_questions(sample)
    assert len(blocks) == 2
    assert classify_pyq_question(blocks[0])["pattern_type"] == "Pair_Matching"
    assert classify_pyq_question(blocks[1])["pattern_type"] == "Negative_Statement"


def test_prompt_conditions_on_learned_pyq_pattern():
    pyq_guide = extract_pyq_patterns_for_subject("Art_and_Culture")
    ctx = retrieve_context_for_subject("Art_and_Culture", topic="Classical Dances", top_k=2)

    # Find the q_index that targets Pair_Matching
    pair_idx = pyq_guide["detected_patterns"].index("Pair_Matching")
    target = select_target_pattern_for_question(pyq_guide, q_index=pair_idx)
    assert target["type"] == "Pair_Matching"

    prompt = build_generation_prompt(
        subject="Art_and_Culture",
        topic="Classical Dances",
        difficulty="Medium",
        context_chunks=ctx,
        pyq_guide=pyq_guide,
        previous_questions=[],
        q_index=pair_idx,
        target_pattern=target,
    )
    assert "TARGET PATTERN TO REPLICATE FOR THIS QUESTION: Pair_Matching" in prompt
    assert "Only one pair" in prompt
    assert "Kuchipudi" in prompt


def test_llm_list_content_block_parsing():
    # Simulates LangChain ChatGoogleGenerativeAI list-of-blocks response.content
    payload = {
        "question": "Consider the following pairs regarding Indian Classical Dances:\n1. Sattriya - Assam\n2. Kathakali - Kerala\n3. Kuchipudi - Odisha\nHow many of the pairs given above are correctly matched?",
        "options": {
            "A": "Only one pair",
            "B": "Only two pairs",
            "C": "All three pairs",
            "D": "None",
        },
        "correct_answer": "B",
        "explanation": "Sattriya belongs to Assam and Kathakali belongs to Kerala, while Kuchipudi belongs to Andhra Pradesh.",
        "topic": "Classical Dances",
        "difficulty": "Medium",
        "pyq_pattern_used": "Pair_Matching",
    }
    resp = SimpleNamespace(content=[{"type": "text", "text": f"```json\n{json.dumps(payload)}\n```"}])
    extracted = _extract_response_text(resp)
    parsed = _parse_json_from_llm_text(extracted)
    assert parsed is not None
    assert parsed["pyq_pattern_used"] == "Pair_Matching"
    assert parsed["correct_answer"] == "B"


async def test_generate_upsc_mcq_uses_live_llm_list_response(monkeypatch):
    import main_agent

    class FakeLLM:
        async def ainvoke(self, prompt):
            assert "TARGET PATTERN TO REPLICATE" in prompt
            return SimpleNamespace(
                content=[
                    {
                        "type": "text",
                        "text": json.dumps({
                            "question": (
                                "With reference to the Attorney-General for India, consider the following statements:\n"
                                "1. He is appointed by the President.\n"
                                "2. He has the right to vote in Parliament.\n"
                                "Which of the statements given above is/are correct?"
                            ),
                            "options": {
                                "A": "1 only",
                                "B": "2 only",
                                "C": "Both 1 and 2",
                                "D": "Neither 1 nor 2",
                            },
                            "correct_answer": "A",
                            "explanation": "Under Article 76 and 88, the Attorney-General is appointed by the President and may speak in Parliament without the right to vote.",
                            "topic": "Constitutional Framework",
                            "difficulty": "Medium",
                            "pyq_pattern_used": "Statement_Based_Multi",
                        }),
                    }
                ]
            )

    monkeypatch.setattr(main_agent, "llm", FakeLLM())
    mcq = await generate_upsc_mcq("Indian_Polity", topic="Constitutional Framework", difficulty="Medium", q_index=0)
    assert "Attorney-General" in mcq.question
    assert mcq.correct_answer == "A"
    assert mcq.pyq_pattern_used == "Statement_Based_Multi"


async def test_missing_pyq_does_not_fallback_to_default_upsc_patterns():
    from test_series.services.mcq_generation_service import MissingPYQDataError

    guide = extract_pyq_patterns_for_subject("SSC_General_Awareness")
    assert guide["has_pyq_data"] is False
    assert guide["detected_patterns"] == []
    assert guide["supported_patterns"] == []
    assert guide["pattern_templates"] == []
    assert guide["pyq_missing_warning"]
    assert select_target_pattern_for_question(guide, q_index=0) is None

    with pytest.raises(MissingPYQDataError):
        await generate_upsc_mcq("SSC_General_Awareness", difficulty="Medium", q_index=0)


def test_missing_pyq_api_endpoints_return_400(tmp_path, monkeypatch):
    from django.test import Client
    from test_series import admin_config
    from test_series.services import test_session_service

    cfg_file = tmp_path / "admin_config.json"
    cfg_file.write_text(json.dumps(admin_config.DEFAULT_CONFIG), encoding="utf-8")
    monkeypatch.setattr(admin_config, "CONFIG_FILE", cfg_file)
    sessions_file = tmp_path / "sessions.json"
    sessions_file.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(test_session_service, "SESSIONS_FILE", sessions_file)
    monkeypatch.setattr(test_session_service, "_active_sessions", {})

    client = Client()
    resp = client.post(
        "/api/test-series/upsc/SSC_General_Awareness/start/",
        data=json.dumps({"difficulty": "Medium", "total_questions": 3}),
        content_type="application/json",
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == "PYQ_NOT_INGESTED"

    mock_resp = client.post(
        "/api/test-series/mock/start/",
        data=json.dumps({"exam": "SSC"}),
        content_type="application/json",
    )
    assert mock_resp.status_code == 400
    assert mock_resp.json()["code"] == "PYQ_NOT_INGESTED"


def test_admin_course_add_and_enable_return_pyq_alerts(tmp_path, monkeypatch):
    from django.test import Client
    from test_series import admin_config

    cfg_file = tmp_path / "admin_config.json"
    cfg_file.write_text(json.dumps(admin_config.DEFAULT_CONFIG), encoding="utf-8")
    monkeypatch.setattr(admin_config, "CONFIG_FILE", cfg_file)

    client = Client()
    login_resp = client.post(
        "/test-series/admin/login/",
        {"username": "admin_1112", "password": "1112"},
    )
    assert login_resp.status_code == 302

    # Dashboard HTML contains PYQ alert banner
    dash_resp = client.get("/test-series/admin/courses/")
    assert dash_resp.status_code == 200
    assert 'id="coursesPyqAlertBanner"' in dash_resp.content.decode("utf-8")

    # Adding a new course triggers an immediate PYQ alert
    add_resp = client.post(
        "/api/test-series/admin/courses/add/",
        data=json.dumps({
            "name": "GATE Computer Science",
            "short_name": "GATE CS",
            "enabled": False,
        }),
        content_type="application/json",
    )
    assert add_resp.status_code == 200
    add_data = add_resp.json()
    assert add_data["status"] == "success"
    assert add_data["has_pyq_ingested"] is False
    assert "PYQ" in add_data["pyq_alert"]

    # Listing courses reflects missing PYQ status for the new course and SSC
    courses_resp = client.get("/api/test-series/admin/courses/")
    assert courses_resp.status_code == 200
    by_id = {c["id"]: c for c in courses_resp.json()["courses"]}
    assert by_id["GATE_CS"]["has_pyq_ingested"] is False
    assert by_id["GATE_CS"]["requires_course_pyq_upload"] is True
    assert by_id["SSC"]["has_pyq_ingested"] is False
    assert len(by_id["SSC"]["missing_pyq_subjects"]) > 0

    # Enabling a course with no PYQs returns pyq_warnings
    upd_resp = client.post(
        "/api/test-series/admin/courses/update/",
        data=json.dumps({
            "courses_config": {
                "SSC": {"enabled": True, "enabled_subjects": ["SSC_General_Awareness"]},
            }
        }),
        content_type="application/json",
    )
    assert upd_resp.status_code == 200
    upd_data = upd_resp.json()
    assert len(upd_data["pyq_warnings"]) >= 1
    assert "SSC" in upd_data["pyq_warnings"][0]


async def test_multi_subject_tests_use_per_subject_pattern_counter(tmp_path, monkeypatch):
    from test_series.models import MCQQuestion
    from test_series.services import test_session_service, weekly_contest_service
    from test_series import admin_config

    cfg_file = tmp_path / "admin_config.json"
    cfg_data = json.loads(json.dumps(admin_config.DEFAULT_CONFIG))
    cfg_data["courses_config"]["UPSC"] = {
        "enabled": True,
        "enabled_subjects": ["Indian_Polity", "Art_and_Culture"],
    }
    cfg_file.write_text(json.dumps(cfg_data), encoding="utf-8")
    monkeypatch.setattr(admin_config, "CONFIG_FILE", cfg_file)

    sessions_file = tmp_path / "sessions.json"
    sessions_file.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(test_session_service, "SESSIONS_FILE", sessions_file)
    monkeypatch.setattr(test_session_service, "_active_sessions", {})

    mock_calls = []

    async def fake_gen(subject, topic=None, difficulty="Medium", previous_questions=None, q_index=0):
        mock_calls.append((subject, q_index))
        return MCQQuestion(
            question_id=f"q_{len(mock_calls)}",
            question=f"Sample question for {subject} #{q_index}",
            options={"A": "1", "B": "2", "C": "3", "D": "4"},
            correct_answer="A",
            explanation="Explanation text.",
            topic=topic or subject,
            difficulty=difficulty,
            source_references=[],
            pyq_pattern_used=f"pattern_{q_index}",
        )

    monkeypatch.setattr(test_session_service, "generate_upsc_mcq", fake_gen)
    monkeypatch.setattr(weekly_contest_service, "generate_upsc_mcq", fake_gen)

    # 1. Mock test: generate 6 questions across 2 subjects -> each subject should get 0, 1, 2...
    start_res = await test_session_service.start_mock_test_session(
        user_id="cand_test",
        exam_id="UPSC",
        duration_minutes=120,
        total_questions=6,
    )
    sid = start_res["session_id"]
    await test_session_service.get_or_generate_question(sid, 5)

    per_subject_indices = {}
    for subj, idx in mock_calls:
        per_subject_indices.setdefault(subj, []).append(idx)
    assert set(per_subject_indices.keys()) == {"Indian_Polity", "Art_and_Culture"}
    for subj, indices in per_subject_indices.items():
        assert indices == list(range(len(indices))), f"{subj} indices were {indices}"

    # 2. Weekly contest: 4 questions across 2 subjects -> each subject gets [0, 1]
    mock_calls.clear()
    await weekly_contest_service._generate_contest_questions(
        exam="UPSC",
        subject="ALL",
        difficulty="Medium",
        total_questions=4,
    )
    contest_indices = {}
    for subj, idx in mock_calls:
        contest_indices.setdefault(subj, []).append(idx)
    assert contest_indices["Indian_Polity"] == [0, 1]
    assert contest_indices["Art_and_Culture"] == [0, 1]
