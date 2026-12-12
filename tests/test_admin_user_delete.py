"""Tests for the Admin Portal Registered Users listing and user deletion feature."""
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
from test_series import candidate_auth  # noqa: E402
from test_series.models import TestSession as CandidateTestSession  # noqa: E402
from test_series.services import test_session_service, weekly_contest_service  # noqa: E402


@pytest.fixture
def isolated_user_env(tmp_path, monkeypatch):
    """Isolate candidate, OTP, upload, session, and weekly contest storage to tmp_path."""
    candidates_file = tmp_path / "candidates.json"
    otp_file = tmp_path / "otp_store.json"
    uploads_root = tmp_path / "uploads" / "candidates"
    sessions_file = tmp_path / "sessions.json"
    contests_file = tmp_path / "weekly_contests.json"

    candidates_file.write_text("{}", encoding="utf-8")
    otp_file.write_text("{}", encoding="utf-8")
    sessions_file.write_text("{}", encoding="utf-8")
    contests_file.write_text("{}", encoding="utf-8")

    monkeypatch.setattr(candidate_auth, "CANDIDATES_FILE", candidates_file)
    monkeypatch.setattr(candidate_auth, "OTP_STORE_FILE", otp_file)
    monkeypatch.setattr(candidate_auth, "CANDIDATE_UPLOADS_ROOT", uploads_root)
    monkeypatch.setattr(test_session_service, "SESSIONS_FILE", sessions_file)
    monkeypatch.setattr(test_session_service, "_active_sessions", {})
    monkeypatch.setattr(weekly_contest_service, "CONTESTS_FILE", contests_file)

    return {
        "candidates_file": candidates_file,
        "otp_file": otp_file,
        "uploads_root": uploads_root,
        "sessions_file": sessions_file,
        "contests_file": contests_file,
    }


def _login_admin(client: Client) -> None:
    resp = client.post(
        "/test-series/admin/login/",
        {"username": "admin_1112", "password": "1112"},
    )
    assert resp.status_code == 302


def test_admin_user_endpoints_require_auth(isolated_user_env):
    client = Client()

    list_resp = client.get("/api/test-series/admin/users/")
    assert list_resp.status_code == 401

    del_resp = client.post(
        "/api/test-series/admin/users/delete/",
        data=json.dumps({"candidate_id": "cand_missing"}),
        content_type="application/json",
    )
    assert del_resp.status_code == 401


def test_admin_users_section_renders_sidebar_and_modal(isolated_user_env):
    client = Client()
    _login_admin(client)

    resp = client.get("/test-series/admin/users/")
    assert resp.status_code == 200
    html = resp.content.decode("utf-8")
    assert 'id="navBtn-users"' in html
    assert 'id="sectionPage-users"' in html
    assert 'id="deleteUserModal"' in html
    assert "Registered Users" in html


def test_admin_list_and_delete_registered_user_cleans_all_data(isolated_user_env):
    # 1. Sign up two candidates via candidate API
    cand_client = Client()
    r1 = cand_client.post(
        "/api/candidate/signup/",
        data=json.dumps({
            "name": "Alice Aspirant",
            "email": "alice@example.com",
            "password": "secret123",
        }),
        content_type="application/json",
    )
    assert r1.status_code == 200
    alice_id = r1.json()["candidate"]["candidate_id"]

    r2 = Client().post(
        "/api/candidate/gmail-auth/",
        data=json.dumps({
            "name": "Bob Gmail",
            "email": "bob@gmail.com",
            "mode": "signup",
        }),
        content_type="application/json",
    )
    assert r2.status_code == 200
    bob_id = r2.json()["candidate"]["candidate_id"]

    # Seed personal PDF, OTP record, test session, and weekly contest attempt for Alice
    alice_dir = isolated_user_env["uploads_root"] / alice_id
    alice_dir.mkdir(parents=True, exist_ok=True)
    (alice_dir / "notes.pdf").write_bytes(b"%PDF-1.4 dummy")

    isolated_user_env["otp_file"].write_text(
        json.dumps({"alice@example.com": {"otp": "123456", "expires_at": 9999999999}}),
        encoding="utf-8",
    )

    test_session_service._active_sessions["sess_alice_1"] = CandidateTestSession(
        session_id="sess_alice_1",
        user_id=alice_id,
        exam="UPSC",
        subject="Indian_Polity",
        difficulty="Medium",
        total_questions=5,
        created_at="2026-12-10T10:00:00",
    )
    test_session_service._active_sessions["sess_bob_1"] = CandidateTestSession(
        session_id="sess_bob_1",
        user_id=bob_id,
        exam="UPSC",
        subject="Economy",
        difficulty="Easy",
        total_questions=5,
        created_at="2026-12-10T10:05:00",
    )
    test_session_service._save_sessions_to_disk()

    isolated_user_env["contests_file"].write_text(
        json.dumps({
            "wc_1": {
                "contest_id": "wc_1",
                "title": "Weekly Test",
                "attempts": {
                    alice_id: {"candidate_id": alice_id, "status": "submitted", "marks": 10},
                    bob_id: {"candidate_id": bob_id, "status": "submitted", "marks": 12},
                },
                "dismissed_by": [alice_id, bob_id],
            }
        }),
        encoding="utf-8",
    )

    # 2. Admin lists users
    admin_client = Client()
    _login_admin(admin_client)
    list_resp = admin_client.get("/api/test-series/admin/users/")
    assert list_resp.status_code == 200
    list_data = list_resp.json()
    assert list_data["status"] == "success"
    assert list_data["total"] == 2
    by_id = {u["candidate_id"]: u for u in list_data["users"]}
    assert by_id[alice_id]["pdf_count"] == 1
    assert by_id[alice_id]["sessions_count"] == 1
    assert by_id[bob_id]["auth_provider"] == "gmail"

    # 3. Admin deletes Alice
    del_resp = admin_client.post(
        "/api/test-series/admin/users/delete/",
        data=json.dumps({"candidate_id": alice_id}),
        content_type="application/json",
    )
    assert del_resp.status_code == 200
    del_data = del_resp.json()
    assert del_data["status"] == "success"
    assert del_data["candidate_id"] == alice_id
    assert del_data["removed_pdfs"] == 1
    assert del_data["removed_sessions"] == 1
    assert del_data["removed_contest_entries"] == 1

    # 4. Verify Alice is completely cleaned up while Bob remains intact
    remaining_candidates = json.loads(isolated_user_env["candidates_file"].read_text(encoding="utf-8"))
    assert alice_id not in remaining_candidates
    assert bob_id in remaining_candidates

    remaining_otps = json.loads(isolated_user_env["otp_file"].read_text(encoding="utf-8"))
    assert "alice@example.com" not in remaining_otps

    assert not alice_dir.exists()

    remaining_sessions = json.loads(isolated_user_env["sessions_file"].read_text(encoding="utf-8"))
    assert "sess_alice_1" not in remaining_sessions
    assert "sess_bob_1" in remaining_sessions

    contests = json.loads(isolated_user_env["contests_file"].read_text(encoding="utf-8"))
    assert alice_id not in contests["wc_1"]["attempts"]
    assert alice_id not in contests["wc_1"]["dismissed_by"]
    assert bob_id in contests["wc_1"]["attempts"]
    assert bob_id in contests["wc_1"]["dismissed_by"]

    # Alice's existing signed cookie is no longer authenticated
    me_resp = cand_client.get("/api/candidate/me/")
    assert me_resp.status_code == 200
    assert me_resp.json()["authenticated"] is False


def test_admin_delete_user_validation_and_not_found(isolated_user_env):
    admin_client = Client()
    _login_admin(admin_client)

    missing_id_resp = admin_client.post(
        "/api/test-series/admin/users/delete/",
        data=json.dumps({}),
        content_type="application/json",
    )
    assert missing_id_resp.status_code == 400

    not_found_resp = admin_client.post(
        "/api/test-series/admin/users/delete/",
        data=json.dumps({"candidate_id": "cand_does_not_exist"}),
        content_type="application/json",
    )
    assert not_found_resp.status_code == 404
