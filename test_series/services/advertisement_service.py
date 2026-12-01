"""
Institute & College Advertisement Banner Service.
Manages creation, banner image storage, enquiry URL linking, activation, and deletion.
"""
import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

ADS_FILE = Path(__file__).resolve().parent.parent / "advertisements.json"
AD_IMAGES_DIR = Path(__file__).resolve().parent.parent.parent / "uploads" / "advertisements"

ALLOWED_IMAGE_EXTS = {
    ".png", ".jpg", ".jpeg", ".jfif", ".webp", ".gif",
    ".svg", ".bmp", ".ico", ".avif", ".tif", ".tiff", ".apng", ".heic", ".heif",
}


def _load_ads() -> Dict[str, Dict[str, Any]]:
    if ADS_FILE.exists():
        try:
            with open(ADS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    return {}


def _save_ads(ads: Dict[str, Dict[str, Any]]) -> None:
    try:
        ADS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(ADS_FILE, "w", encoding="utf-8") as f:
            json.dump(ads, f, indent=2)
    except Exception as e:
        print("[ADVERTISEMENTS] Failed to save ads:", e)


def _normalize_url(url: str) -> str:
    clean = (url or "").strip()
    if clean and not clean.startswith(("http://", "https://", "/")):
        clean = "https://" + clean
    return clean


def _parse_dt(val: Optional[str]) -> Optional[datetime]:
    if not val:
        return None
    try:
        clean = val.strip()
        if clean.endswith("Z"):
            clean = clean[:-1]
        if "+" in clean and len(clean) > 19:
            clean = clean.split("+", 1)[0]
        return datetime.fromisoformat(clean)
    except Exception:
        return None


def _ad_effective_status(ad: Dict[str, Any], now: Optional[datetime] = None) -> str:
    now = now or datetime.now()
    if not ad.get("active", True):
        return "paused"
    end_dt = _parse_dt(ad.get("end_at"))
    if end_dt and now >= end_dt:
        return "ended"
    start_dt = _parse_dt(ad.get("start_at"))
    if start_dt and now < start_dt:
        return "scheduled"
    return "active"


def create_advertisement(
    target_url: str = "",
    active: bool = True,
    banner_image_file: Any = None,
    start_at: Optional[str] = None,
    end_at: Optional[str] = None,
    title: str = "",
    institute_name: str = "",
    category: str = "",
    description: str = "",
) -> Dict[str, Any]:
    ad_id = f"ad_{uuid.uuid4().hex[:10]}"
    banner_image_url = None
    banner_image_filename = None

    if banner_image_file is not None:
        try:
            AD_IMAGES_DIR.mkdir(parents=True, exist_ok=True)
            orig_name = Path(getattr(banner_image_file, "name", "banner.png")).name
            ext = Path(orig_name).suffix.lower() or ".png"
            if ext not in ALLOWED_IMAGE_EXTS:
                ext = ".png"
            fname = f"{ad_id}{ext}"
            dest = AD_IMAGES_DIR / fname
            with open(dest, "wb") as f:
                if hasattr(banner_image_file, "chunks"):
                    for chunk in banner_image_file.chunks():
                        f.write(chunk)
                else:
                    f.write(banner_image_file.read())
            banner_image_filename = fname
            banner_image_url = f"/api/test-series/advertisements/{ad_id}/image/"
        except Exception as e:
            print("[ADVERTISEMENTS] Failed to save banner image:", e)

    ad = {
        "ad_id": ad_id,
        "title": (title or "").strip(),
        "institute_name": (institute_name or "").strip(),
        "category": (category or "").strip(),
        "description": (description or "").strip(),
        "target_url": _normalize_url(target_url),
        "active": bool(active),
        "start_at": (start_at or "").strip() or None,
        "end_at": (end_at or "").strip() or None,
        "banner_image_url": banner_image_url,
        "banner_image_filename": banner_image_filename,
        "created_at": datetime.now().isoformat(),
    }

    ads = _load_ads()
    ads[ad_id] = ad
    _save_ads(ads)
    ad_copy = dict(ad)
    ad_copy["effective_status"] = _ad_effective_status(ad)
    return ad_copy


def list_advertisements(active_only: bool = False) -> List[Dict[str, Any]]:
    ads = _load_ads()
    now = datetime.now()
    items = []
    for ad in ads.values():
        eff = _ad_effective_status(ad, now=now)
        if active_only and eff != "active":
            continue
        item = dict(ad)
        item["effective_status"] = eff
        items.append(item)
    items.sort(key=lambda x: x.get("created_at") or "", reverse=True)
    return items


def perform_ad_action(ad_id: str, action: str) -> Dict[str, Any]:
    ads = _load_ads()
    ad = ads.get(ad_id)
    if not ad:
        return {"status": "error", "message": "Advertisement not found."}

    if action == "toggle":
        ad["active"] = not bool(ad.get("active", True))
        _save_ads(ads)
        return {"status": "success", "advertisement": ad}
    elif action == "delete":
        fname = ad.get("banner_image_filename")
        if fname:
            p = AD_IMAGES_DIR / Path(fname).name
            if p.is_file():
                try:
                    p.unlink()
                except Exception:
                    pass
        del ads[ad_id]
        _save_ads(ads)
        return {"status": "success", "message": "Advertisement deleted."}
    else:
        return {"status": "error", "message": f"Unknown action: {action}"}


def resolve_ad_banner_path(ad_id: str) -> Optional[Path]:
    ads = _load_ads()
    ad = ads.get(ad_id)
    if not ad:
        return None
    fname = ad.get("banner_image_filename")
    if not fname:
        return None
    path = AD_IMAGES_DIR / Path(fname).name
    return path if path.is_file() else None
