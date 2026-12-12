"""
Candidate Authentication & Personal Space Management.
Handles:
- First-time Candidate Sign Up & Returning Candidate Sign In (email + password)
- Gmail Sign Up & Gmail Sign In (with optional Google OAuth2 when configured)
- Isolated per-candidate PDF storage directory: uploads/candidates/<candidate_id>/
- Signed HTTP-only cookie session management
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import smtplib
import time
import uuid
from email.message import EmailMessage
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
CANDIDATES_FILE = Path(__file__).resolve().parent / "candidates.json"
OTP_STORE_FILE = Path(__file__).resolve().parent / "otp_store.json"
CANDIDATE_UPLOADS_ROOT = BASE_DIR / "uploads" / "candidates"
CANDIDATE_COOKIE_NAME = "vedora_candidate_auth"


def _load_candidates() -> Dict[str, Dict[str, Any]]:
    if CANDIDATES_FILE.exists():
        try:
            with open(CANDIDATES_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    return {}


def _save_candidates(data: Dict[str, Dict[str, Any]]) -> None:
    try:
        with open(CANDIDATES_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception as e:
        print("[CANDIDATE AUTH] Failed to save candidates:", e)


def _hash_password(password: str, salt: Optional[str] = None) -> str:
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"{salt}${dk.hex()}"


def _verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, expected_hex = stored_hash.split("$", 1)
        computed = _hash_password(password, salt).split("$", 1)[1]
        return hmac.compare_digest(computed, expected_hex)
    except Exception:
        return False


def _sanitize_candidate(cand: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "candidate_id": cand["candidate_id"],
        "name": cand.get("name", "Candidate"),
        "email": cand["email"],
        "auth_provider": cand.get("auth_provider", "email"),
        "created_at": cand.get("created_at"),
    }


def get_candidate_by_id(candidate_id: str) -> Optional[Dict[str, Any]]:
    if not candidate_id:
        return None
    candidates = _load_candidates()
    cand = candidates.get(candidate_id)
    return _sanitize_candidate(cand) if cand else None


def _find_candidate_by_email(email: str) -> Optional[Dict[str, Any]]:
    email_norm = (email or "").strip().lower()
    if not email_norm:
        return None
    candidates = _load_candidates()
    for cand in candidates.values():
        if cand.get("email", "").lower() == email_norm:
            return cand
    return None


def get_authenticated_candidate(request) -> Optional[Dict[str, Any]]:
    """Read signed candidate cookie and return sanitized candidate dict, or None."""
    try:
        cid = request.get_signed_cookie(CANDIDATE_COOKIE_NAME)
        if not cid:
            return None
        return get_candidate_by_id(cid)
    except Exception:
        return None


def set_candidate_cookie(response, candidate_id: str) -> None:
    response.set_signed_cookie(
        CANDIDATE_COOKIE_NAME,
        candidate_id,
        max_age=86400 * 14,
        httponly=True,
        samesite="Lax",
    )


def clear_candidate_cookie(response) -> None:
    response.delete_cookie(CANDIDATE_COOKIE_NAME)


def signup_candidate(name: str, email: str, password: str) -> Dict[str, Any]:
    name_clean = (name or "").strip()
    email_clean = (email or "").strip().lower()
    password_clean = (password or "").strip()

    if not name_clean:
        return {"status": "error", "message": "Please enter your full name."}
    if not email_clean or "@" not in email_clean or "." not in email_clean.split("@")[-1]:
        return {"status": "error", "message": "Please enter a valid email address."}
    if len(password_clean) < 4:
        return {"status": "error", "message": "Password must be at least 4 characters long."}

    if _find_candidate_by_email(email_clean):
        return {"status": "error", "message": "An account with this email already exists. Please Sign In instead."}

    cid = f"cand_{uuid.uuid4().hex[:12]}"
    candidates = _load_candidates()
    candidates[cid] = {
        "candidate_id": cid,
        "name": name_clean,
        "email": email_clean,
        "password_hash": _hash_password(password_clean),
        "auth_provider": "email",
        "created_at": datetime.utcnow().isoformat(),
    }
    _save_candidates(candidates)
    get_candidate_upload_dir(cid)

    return {"status": "success", "candidate": _sanitize_candidate(candidates[cid])}


def login_candidate(email: str, password: str) -> Dict[str, Any]:
    email_clean = (email or "").strip().lower()
    password_clean = (password or "").strip()

    if not email_clean or not password_clean:
        return {"status": "error", "message": "Please enter both email and password."}

    cand = _find_candidate_by_email(email_clean)
    if not cand:
        return {"status": "error", "message": "No account found with this email. Please Sign Up first."}

    if cand.get("auth_provider") == "gmail" and not cand.get("password_hash"):
        return {"status": "error", "message": "This account uses Gmail. Please click 'Sign in with Gmail'."}

    if not _verify_password(password_clean, cand.get("password_hash", "")):
        return {"status": "error", "message": "Incorrect password. Please try again."}

    get_candidate_upload_dir(cand["candidate_id"])
    return {"status": "success", "candidate": _sanitize_candidate(cand)}


def gmail_auth_candidate(email: str, name: Optional[str] = None, mode: str = "signin") -> Dict[str, Any]:
    """
    Handle Sign Up with Gmail or Sign In with Gmail.
    - mode == 'signup': registers a new Gmail-linked candidate (or informs if already registered).
    - mode == 'signin': logs in existing Gmail candidate (or creates if mode == 'oauth').
    """
    email_clean = (email or "").strip().lower()
    if not email_clean or not re.match(r"^[^@\s]+@(gmail\.com|googlemail\.com)$", email_clean):
        return {"status": "error", "message": "Please enter a valid @gmail.com address."}

    existing = _find_candidate_by_email(email_clean)

    if mode == "signup":
        if existing:
            return {"status": "error", "message": "This Gmail is already registered. Please use 'Sign in with Gmail'."}
        display_name = (name or "").strip() or email_clean.split("@")[0].replace(".", " ").title()
        cid = f"cand_{uuid.uuid4().hex[:12]}"
        candidates = _load_candidates()
        candidates[cid] = {
            "candidate_id": cid,
            "name": display_name,
            "email": email_clean,
            "password_hash": "",
            "auth_provider": "gmail",
            "created_at": datetime.utcnow().isoformat(),
        }
        _save_candidates(candidates)
        get_candidate_upload_dir(cid)
        return {"status": "success", "candidate": _sanitize_candidate(candidates[cid])}

    if mode == "oauth":
        if existing:
            get_candidate_upload_dir(existing["candidate_id"])
            return {"status": "success", "candidate": _sanitize_candidate(existing)}
        display_name = (name or "").strip() or email_clean.split("@")[0].replace(".", " ").title()
        cid = f"cand_{uuid.uuid4().hex[:12]}"
        candidates = _load_candidates()
        candidates[cid] = {
            "candidate_id": cid,
            "name": display_name,
            "email": email_clean,
            "password_hash": "",
            "auth_provider": "gmail",
            "created_at": datetime.utcnow().isoformat(),
        }
        _save_candidates(candidates)
        get_candidate_upload_dir(cid)
        return {"status": "success", "candidate": _sanitize_candidate(candidates[cid])}

    # mode == "signin"
    if not existing:
        return {"status": "error", "message": "This Gmail is not registered yet. Please click 'Sign up with Gmail' first."}

    get_candidate_upload_dir(existing["candidate_id"])
    return {"status": "success", "candidate": _sanitize_candidate(existing)}


# =========================================================
# EMAIL OTP SIGN UP & SIGN IN
# =========================================================
def _load_otp_store() -> Dict[str, Dict[str, Any]]:
    if OTP_STORE_FILE.exists():
        try:
            with open(OTP_STORE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    return {}


def _save_otp_store(data: Dict[str, Dict[str, Any]]) -> None:
    try:
        with open(OTP_STORE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception as e:
        print("[CANDIDATE OTP] Failed to save OTP store:", e)


def _send_otp_via_smtp(to_email: str, otp_code: str, name: str) -> tuple[bool, str]:
    try:
        from dotenv import load_dotenv
        load_dotenv(override=True)
    except Exception:
        pass
    smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com").strip() or "smtp.gmail.com"
    smtp_port = int(os.getenv("SMTP_PORT", "587") or "587")
    smtp_user = os.getenv("SMTP_USER", "").strip()
    smtp_pass = os.getenv("SMTP_PASSWORD", "").strip().replace(" ", "")
    if not (smtp_user and smtp_pass) or "your_gmail" in smtp_user or "your_16_char" in smtp_pass:
        return False, "Please set your real Gmail address in SMTP_USER and 16-character Gmail App Password in SMTP_PASSWORD inside .env."

    msg = EmailMessage()
    msg["Subject"] = "VEDORA Verification Code (OTP)"
    msg["From"] = smtp_user
    msg["To"] = to_email
    greeting = f"Hi {name}," if name else "Hi,"
    msg.set_content(
        f"{greeting}\n\n"
        f"Your VEDORA verification OTP is: {otp_code}\n\n"
        f"This code is valid for 10 minutes. Do not share it with anyone.\n"
    )

    try:
        if smtp_port == 465:
            with smtplib.SMTP_SSL(smtp_host, 465, timeout=15) as server:
                server.login(smtp_user, smtp_pass)
                server.send_message(msg)
        else:
            try:
                with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
                    server.ehlo()
                    server.starttls()
                    server.ehlo()
                    server.login(smtp_user, smtp_pass)
                    server.send_message(msg)
            except smtplib.SMTPServerDisconnected:
                # Fallback to SSL on port 465 if port 587 STARTTLS is blocked
                with smtplib.SMTP_SSL(smtp_host, 465, timeout=15) as server:
                    server.login(smtp_user, smtp_pass)
                    server.send_message(msg)
        return True, ""
    except Exception as e:
        print("[CANDIDATE OTP] SMTP send failed:", e)
        return False, f"Failed to send OTP email: {e}"


def send_email_otp(email: str, name: str = "", password: str = "", mode: str = "signup") -> Dict[str, Any]:
    email_clean = (email or "").strip().lower()
    name_clean = (name or "").strip()
    password_clean = (password or "").strip()

    if not email_clean or "@" not in email_clean or "." not in email_clean.split("@")[-1]:
        return {"status": "error", "message": "Please enter a valid email address."}

    existing = _find_candidate_by_email(email_clean)
    if mode == "signup":
        if not name_clean:
            return {"status": "error", "message": "Please enter your full name."}
        if len(password_clean) < 4:
            return {"status": "error", "message": "Password must be at least 4 characters long."}
        if existing:
            return {"status": "error", "message": "This email is already registered. Please Sign In instead."}
    else:
        if not existing:
            return {"status": "error", "message": "No account found with this email. Please Sign Up first."}

    otp_code = f"{secrets.randbelow(900000) + 100000}"
    smtp_sent, err_msg = _send_otp_via_smtp(email_clean, otp_code, name_clean)
    if not smtp_sent:
        return {"status": "error", "message": err_msg}

    store = _load_otp_store()
    store[email_clean] = {
        "otp": otp_code,
        "name": name_clean or (existing.get("name") if existing else ""),
        "password_hash": _hash_password(password_clean) if password_clean else "",
        "mode": mode,
        "expires_at": time.time() + 600,
    }
    _save_otp_store(store)

    return {
        "status": "success",
        "email": email_clean,
        "smtp_sent": True,
        "message": f"OTP has been sent to {email_clean}. Please check your Gmail inbox.",
    }


def verify_email_otp(email: str, otp: str, mode: str = "signup") -> Dict[str, Any]:
    email_clean = (email or "").strip().lower()
    otp_clean = (otp or "").strip()

    if not email_clean or not otp_clean:
        return {"status": "error", "message": "Please enter both email and OTP."}

    store = _load_otp_store()
    record = store.get(email_clean)
    if not record:
        return {"status": "error", "message": "No active OTP found for this email. Please request a new OTP."}

    if time.time() > record.get("expires_at", 0):
        del store[email_clean]
        _save_otp_store(store)
        return {"status": "error", "message": "OTP has expired. Please request a new OTP."}

    if not hmac.compare_digest(otp_clean, str(record.get("otp", ""))):
        return {"status": "error", "message": "Invalid OTP. Please check and try again."}

    # OTP verified — remove from store
    saved_name = record.get("name", "")
    saved_pw_hash = record.get("password_hash", "")
    del store[email_clean]
    _save_otp_store(store)

    existing = _find_candidate_by_email(email_clean)
    if mode == "signup" and not existing:
        cid = f"cand_{uuid.uuid4().hex[:12]}"
        candidates = _load_candidates()
        candidates[cid] = {
            "candidate_id": cid,
            "name": saved_name or email_clean.split("@")[0].title(),
            "email": email_clean,
            "password_hash": saved_pw_hash,
            "auth_provider": "email",
            "created_at": datetime.utcnow().isoformat(),
        }
        _save_candidates(candidates)
        get_candidate_upload_dir(cid)
        return {"status": "success", "candidate": _sanitize_candidate(candidates[cid])}

    if not existing:
        return {"status": "error", "message": "Account not found. Please Sign Up first."}

    get_candidate_upload_dir(existing["candidate_id"])
    return {"status": "success", "candidate": _sanitize_candidate(existing)}


# =========================================================
# PERSONAL CANDIDATE PDF STORAGE SPACE
# =========================================================
def get_candidate_upload_dir(candidate_id: str) -> Path:
    safe_id = re.sub(r"[^a-zA-Z0-9_\-]", "", candidate_id)
    folder = CANDIDATE_UPLOADS_ROOT / safe_id
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def list_candidate_pdfs(candidate_id: str) -> List[Dict[str, Any]]:
    folder = get_candidate_upload_dir(candidate_id)
    items = []
    for f in sorted(folder.glob("*.pdf"), key=lambda p: p.stat().st_mtime, reverse=True):
        if not f.is_file():
            continue
        stat = f.stat()
        items.append({
            "filename": f.name,
            "size_bytes": stat.st_size,
            "size_human": _format_size(stat.st_size),
            "uploaded_at": datetime.fromtimestamp(stat.st_mtime).strftime("%b %d, %Y · %H:%M"),
            "download_url": f"/api/candidate/pdfs/download/{f.name}/",
            "preview_url": f"/api/candidate/pdfs/preview/{f.name}/",
        })
    return items


def save_candidate_pdf(candidate_id: str, uploaded_file) -> Dict[str, Any]:
    orig_name = Path(uploaded_file.name).name
    clean_name = re.sub(r"[^\w.\-]", "_", orig_name)
    if not clean_name.lower().endswith(".pdf"):
        return {"status": "error", "message": "Only PDF files are allowed in your personal PDF space."}

    folder = get_candidate_upload_dir(candidate_id)
    target_path = folder / clean_name
    with open(target_path, "wb") as dest:
        for chunk in uploaded_file.chunks():
            dest.write(chunk)

    stat = target_path.stat()
    return {
        "status": "success",
        "file": {
            "filename": clean_name,
            "size_bytes": stat.st_size,
            "size_human": _format_size(stat.st_size),
            "uploaded_at": datetime.fromtimestamp(stat.st_mtime).strftime("%b %d, %Y · %H:%M"),
            "download_url": f"/api/candidate/pdfs/download/{clean_name}/",
            "preview_url": f"/api/candidate/pdfs/preview/{clean_name}/",
        },
    }


def resolve_candidate_pdf_path(candidate_id: str, filename: str) -> Optional[Path]:
    folder = get_candidate_upload_dir(candidate_id).resolve()
    clean_name = Path(filename).name
    target = (folder / clean_name).resolve()
    try:
        target.relative_to(folder)
    except ValueError:
        return None
    return target if target.is_file() else None


def delete_candidate_pdf(candidate_id: str, filename: str) -> bool:
    target = resolve_candidate_pdf_path(candidate_id, filename)
    if not target:
        return False
    target.unlink()
    return True


def _count_candidate_pdfs_no_create(candidate_id: str) -> int:
    safe_id = re.sub(r"[^a-zA-Z0-9_\-]", "", candidate_id or "")
    if not safe_id:
        return 0
    folder = CANDIDATE_UPLOADS_ROOT / safe_id
    if not folder.is_dir():
        return 0
    return sum(1 for f in folder.glob("*.pdf") if f.is_file())


def list_all_candidates() -> List[Dict[str, Any]]:
    """Return all registered candidates (sanitized), sorted newest first."""
    candidates = _load_candidates()
    items: List[Dict[str, Any]] = []
    for cand in candidates.values():
        if not isinstance(cand, dict) or not cand.get("candidate_id"):
            continue
        sanitized = _sanitize_candidate(cand)
        sanitized["pdf_count"] = _count_candidate_pdfs_no_create(sanitized["candidate_id"])
        items.append(sanitized)
    items.sort(key=lambda c: c.get("created_at") or "", reverse=True)
    return items


def delete_candidate_by_id(candidate_id: str) -> Dict[str, Any]:
    """Delete a registered candidate account, pending OTP, and personal PDF directory."""
    cid = (candidate_id or "").strip()
    if not cid:
        return {"status": "error", "message": "candidate_id is required."}

    candidates = _load_candidates()
    cand = candidates.get(cid)
    if not cand:
        return {"status": "error", "message": "Registered user not found."}

    sanitized = _sanitize_candidate(cand)
    del candidates[cid]
    _save_candidates(candidates)

    # Clean up any pending OTP for this email
    email_norm = (cand.get("email") or "").strip().lower()
    if email_norm:
        otp_store = _load_otp_store()
        if email_norm in otp_store:
            del otp_store[email_norm]
            _save_otp_store(otp_store)

    # Remove personal candidate upload directory if present
    removed_pdfs = 0
    safe_id = re.sub(r"[^a-zA-Z0-9_\-]", "", cid)
    if safe_id:
        root_resolved = CANDIDATE_UPLOADS_ROOT.resolve()
        folder = (CANDIDATE_UPLOADS_ROOT / safe_id).resolve()
        try:
            folder.relative_to(root_resolved)
            if folder != root_resolved and folder.is_dir():
                removed_pdfs = sum(1 for f in folder.rglob("*") if f.is_file())
                shutil.rmtree(folder, ignore_errors=True)
        except ValueError:
            pass

    return {
        "status": "success",
        "deleted_candidate": sanitized,
        "removed_pdfs": removed_pdfs,
    }
