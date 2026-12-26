"""R7-A Append-Only Creator Milestones + R7-D 9-Pad Live Soundboard Persistence."""

from __future__ import annotations

import json
import re
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple
import uuid

from .db import AuxDB, utc_now_iso
from .safety import check_kid_safe

SOUNDBOARD_META_KEY = "soundboard_pads_v1"
MAX_SOUNDBOARD_PADS = 9
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
_VALID_ARCHIVE_REASONS = frozenset({"expired_10d", "manual_delete"})

MILESTONE_CATALOG: Tuple[Dict[str, str], ...] = (
    {
        "code": "first_song",
        "title": "First Track Produced",
        "description": "Created your first audio track in Creator Studio.",
        "icon": "music",
        "default_ref_kind": "vault",
    },
    {
        "code": "seamless_looper",
        "title": "Seamless Looper",
        "description": "Built a sample-continuous loop in the Loop Workbench.",
        "icon": "loop",
        "default_ref_kind": "vault",
    },
    {
        "code": "video_ready",
        "title": "Music Video Ready",
        "description": "Rendered a visualizer video ready for YouTube.",
        "icon": "video",
        "default_ref_kind": "vault",
    },
    {
        "code": "mc_disc_creator",
        "title": "Minecraft Disc Creator",
        "description": "Exported a custom MyCraft music disc pack.",
        "icon": "disc",
        "default_ref_kind": "vault",
    },
    {
        "code": "album_producer",
        "title": "Soundtrack Album Producer",
        "description": "Assembled a multi-disc Minecraft soundtrack album.",
        "icon": "album",
        "default_ref_kind": "vault",
    },
    {
        "code": "drop_kit_ready",
        "title": "YouTube Drop Kit Shipped",
        "description": "Packaged a verified YouTube Drop Kit with MP4, masters, and Bedrock pack.",
        "icon": "kit",
        "default_ref_kind": "youtube",
    },
    {
        "code": "thumb_stamper",
        "title": "Thumbnail Hook Stamper",
        "description": "Stamped a custom 1280x720 thumbnail hook overlay.",
        "icon": "thumb",
        "default_ref_kind": "vault",
    },
    {
        "code": "lyric_cowriter",
        "title": "Lyric Co-Writer",
        "description": "Co-wrote song lyrics with AUX Creator Studio.",
        "icon": "lyrics",
        "default_ref_kind": "studio",
    },
)

MILESTONE_BY_CODE: Dict[str, Dict[str, str]] = {m["code"]: m for m in MILESTONE_CATALOG}


def scrub_milestone_text(text: str, max_len: int = 80) -> str:
    """Scrub CR/LF, NUL, and em/en dashes; never store raw paths or multi-line prompts."""
    cleaned = (text or "").replace("\u2014", " - ").replace("\u2013", "-")
    cleaned = cleaned.replace("\r", " ").replace("\n", " ").replace("\x00", "")
    cleaned = " ".join(cleaned.split())
    return cleaned[:max_len]


def award_milestone(
    db: AuxDB,
    milestone_code: str,
    *,
    ref_id: str = "",
    ref_kind: Optional[str] = None,
    ref_title: str = "",
    earned_at: Optional[int] = None,
) -> bool:
    """Idempotently award a creator milestone (INSERT OR IGNORE; never overwrites prior earned badge)."""
    spec = MILESTONE_BY_CODE.get(milestone_code)
    if spec is None:
        return False
    clean_ref = str(ref_id or "").strip()
    if clean_ref and not _SAFE_ID_RE.fullmatch(clean_ref):
        clean_ref = ""
    rk = str(ref_kind or spec["default_ref_kind"]).strip()
    if rk not in ("vault", "youtube", "studio"):
        rk = spec["default_ref_kind"]
    clean_title = scrub_milestone_text(ref_title, max_len=80)
    ts = int(earned_at if earned_at is not None else time.time())
    mid = f"ms_{uuid.uuid4().hex[:10]}"
    with db.transaction() as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO creator_milestones"
            "(id, milestone_code, title, ref_id, ref_kind, ref_title, earned_at, archive_reason) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, '')",
            (mid, milestone_code, spec["title"], clean_ref, rk, clean_title, ts),
        )
        return cur.rowcount == 1


def mark_ref_archived(db: AuxDB, ref_ids: Iterable[str], reason: str) -> int:
    """Mark milestones referencing purged/deleted items without ever deleting the milestone row."""
    if reason not in _VALID_ARCHIVE_REASONS:
        return 0
    ids = [str(x).strip() for x in ref_ids if str(x).strip()]
    if not ids:
        return 0
    updated = 0
    with db.transaction() as conn:
        for rid in ids:
            cur = conn.execute(
                "UPDATE creator_milestones SET archive_reason = ? "
                "WHERE ref_id = ? AND archive_reason = ''",
                (reason, rid),
            )
            updated += cur.rowcount
    return updated


def backfill_milestones(db: AuxDB) -> int:
    """Idempotently backfill creator milestones from existing live Vault items once at startup."""
    ts = int(time.time())
    awarded = 0
    with db.read() as conn:
        first_audio = conn.execute(
            "SELECT id, title, created_at FROM vault_items "
            "WHERE deleted = 0 AND (pinned = 1 OR expires_at > ?) AND category NOT IN ('thumbnail', 'pack_icon') "
            "ORDER BY created_at ASC LIMIT 1",
            (ts,),
        ).fetchone()
        first_loop = conn.execute(
            "SELECT id, title, created_at FROM vault_items "
            "WHERE deleted = 0 AND (pinned = 1 OR expires_at > ?) AND (kind = 'loop' OR lower(about) LIKE 'seamless loop%') "
            "ORDER BY created_at ASC LIMIT 1",
            (ts,),
        ).fetchone()
        first_vid = conn.execute(
            "SELECT id, title, created_at FROM vault_items "
            "WHERE deleted = 0 AND (pinned = 1 OR expires_at > ?) AND (formats_json LIKE '%\"mp4\"%' OR formats_json LIKE '%\"shorts_mp4\"%') "
            "ORDER BY created_at ASC LIMIT 1",
            (ts,),
        ).fetchone()
        first_stamp = conn.execute(
            "SELECT id, title, created_at FROM vault_items "
            "WHERE deleted = 0 AND (pinned = 1 OR expires_at > ?) AND category = 'thumbnail' AND lower(about) LIKE 'stamped thumbnail%' "
            "ORDER BY created_at ASC LIMIT 1",
            (ts,),
        ).fetchone()

    if first_audio:
        if award_milestone(
            db,
            "first_song",
            ref_id=str(first_audio["id"]),
            ref_kind="vault",
            ref_title=str(first_audio["title"]),
            earned_at=int(first_audio["created_at"]),
        ):
            awarded += 1
    if first_loop:
        if award_milestone(
            db,
            "seamless_looper",
            ref_id=str(first_loop["id"]),
            ref_kind="vault",
            ref_title=str(first_loop["title"]),
            earned_at=int(first_loop["created_at"]),
        ):
            awarded += 1
    if first_vid:
        if award_milestone(
            db,
            "video_ready",
            ref_id=str(first_vid["id"]),
            ref_kind="vault",
            ref_title=str(first_vid["title"]),
            earned_at=int(first_vid["created_at"]),
        ):
            awarded += 1
    if first_stamp:
        if award_milestone(
            db,
            "thumb_stamper",
            ref_id=str(first_stamp["id"]),
            ref_kind="vault",
            ref_title=str(first_stamp["title"]),
            earned_at=int(first_stamp["created_at"]),
        ):
            awarded += 1
    return awarded


def list_milestones(db: AuxDB, now_ts: Optional[int] = None) -> Dict[str, Any]:
    """Return full honest creator progress shelf (LEFT JOIN live vault/youtube items; never 404s on purged items)."""
    ts = int(now_ts if now_ts is not None else time.time())
    with db.read() as conn:
        rows = conn.execute(
            "SELECT cm.id, cm.milestone_code, cm.title, cm.ref_id, cm.ref_kind, cm.ref_title, "
            "       cm.earned_at, cm.archive_reason, "
            "       vi.id AS live_vault_id, vi.title AS live_vault_title, vi.deleted AS live_vault_deleted, vi.expires_at AS live_vault_expires, vi.pinned AS live_vault_pinned, "
            "       yp.id AS live_yt_id, yp.title AS live_yt_title "
            "FROM creator_milestones cm "
            "LEFT JOIN vault_items vi ON cm.ref_kind = 'vault' AND cm.ref_id != '' AND cm.ref_id = vi.id "
            "LEFT JOIN youtube_projects yp ON cm.ref_kind = 'youtube' AND cm.ref_id != '' AND cm.ref_id = yp.id"
        ).fetchall()

    earned_by_code = {str(r["milestone_code"]): r for r in rows}
    out: List[Dict[str, Any]] = []
    earned_count = 0

    for spec in MILESTONE_CATALOG:
        code = spec["code"]
        row = earned_by_code.get(code)
        if row is None:
            out.append(
                {
                    "code": code,
                    "title": spec["title"],
                    "description": spec["description"],
                    "icon": spec["icon"],
                    "earned": False,
                    "earned_at": None,
                    "ref_id": "",
                    "ref_kind": spec["default_ref_kind"],
                    "ref_title": "",
                    "state": "locked",
                    "available": False,
                    "archive_message": "",
                }
            )
            continue

        earned_count += 1
        ref_id = str(row["ref_id"] or "")
        ref_kind = str(row["ref_kind"] or spec["default_ref_kind"])
        ref_title = scrub_milestone_text(str(row["ref_title"] or ""), max_len=80)
        archive_reason = str(row["archive_reason"] or "")

        state = "unknown"
        available = False
        archive_message = ""

        if ref_kind == "vault":
            if (
                row["live_vault_id"] is not None
                and int(row["live_vault_deleted"] or 0) == 0
                and (int(row["live_vault_pinned"] or 0) == 1 or int(row["live_vault_expires"] or 0) > ts)
            ):
                state = "active"
                available = True
                ref_title = scrub_milestone_text(str(row["live_vault_title"] or ref_title), max_len=80)
            elif archive_reason == "expired_10d" or (
                row["live_vault_id"] is not None and int(row["live_vault_expires"] or 0) <= ts
            ):
                state = "archived_10d"
                available = False
                archive_message = "Archived after 10 days to keep My Vault clean."
            elif archive_reason == "manual_delete" or (
                row["live_vault_id"] is not None and int(row["live_vault_deleted"] or 0) == 1
            ):
                state = "deleted"
                available = False
                archive_message = "Removed from My Vault."
            elif not ref_id:
                state = "active"
                available = False
                archive_message = "Earned in Creator Studio."
            else:
                state = "unknown"
                available = False
                archive_message = "No longer in My Vault."
        elif ref_kind == "youtube":
            if row["live_yt_id"] is not None:
                state = "active"
                available = True
                ref_title = scrub_milestone_text(str(row["live_yt_title"] or ref_title), max_len=80)
            elif archive_reason == "manual_delete":
                state = "deleted"
                available = False
                archive_message = "Removed from YouTube Manager."
            elif not ref_id:
                state = "active"
                available = False
                archive_message = "Earned in YouTube Manager."
            else:
                state = "unknown"
                available = False
                archive_message = "Video project is no longer listed."
        else:
            state = "active"
            available = False
            archive_message = "Earned in Creator Studio."

        out.append(
            {
                "code": code,
                "title": spec["title"],
                "description": spec["description"],
                "icon": spec["icon"],
                "earned": True,
                "earned_at": utc_now_iso(int(row["earned_at"])),
                "ref_id": ref_id,
                "ref_kind": ref_kind,
                "ref_title": ref_title,
                "state": state,
                "available": available,
                "archive_message": archive_message,
            }
        )

    return {
        "ok": True,
        "earned_count": earned_count,
        "total_count": len(MILESTONE_CATALOG),
        "milestones": out,
    }


def _primary_audio_format(formats_json: str) -> str:
    try:
        fmts = json.loads(formats_json or "[]")
        if not isinstance(fmts, list):
            fmts = []
    except ValueError:
        fmts = []
    for preferred in ("mp3", "wav", "ogg"):
        if preferred in fmts:
            return preferred
    return "mp3"


def get_soundboard(db: AuxDB, now_ts: Optional[int] = None) -> Dict[str, Any]:
    """R7-D: Load 9-pad soundboard state enriched with live Vault clip availability."""
    ts = int(now_ts if now_ts is not None else time.time())
    raw = db.get_meta(SOUNDBOARD_META_KEY, "[]")
    try:
        stored = json.loads(raw or "[]")
        if not isinstance(stored, list):
            stored = []
    except ValueError:
        stored = []

    by_slot: Dict[int, Dict[str, str]] = {}
    for entry in stored:
        if not isinstance(entry, dict):
            continue
        slot = entry.get("slot")
        if isinstance(slot, bool) or not isinstance(slot, int) or slot < 0 or slot >= MAX_SOUNDBOARD_PADS:
            continue
        iid = str(entry.get("item_id") or "").strip()
        lbl = scrub_milestone_text(str(entry.get("label") or ""), max_len=32)
        if iid and _SAFE_ID_RE.fullmatch(iid):
            by_slot[slot] = {"item_id": iid, "label": lbl}

    item_ids = sorted({v["item_id"] for v in by_slot.values()})
    live_rows: Dict[str, Any] = {}
    if item_ids:
        placeholders = ",".join("?" for _ in item_ids)
        with db.read() as conn:
            rows = conn.execute(
                f"SELECT id, title, category, duration_secs, formats_json, deleted, expires_at, pinned "
                f"FROM vault_items WHERE id IN ({placeholders})",
                tuple(item_ids),
            ).fetchall()
        for r in rows:
            live_rows[str(r["id"])] = r

    pads: List[Dict[str, Any]] = []
    for slot in range(MAX_SOUNDBOARD_PADS):
        cfg = by_slot.get(slot)
        if not cfg:
            pads.append(
                {
                    "slot": slot,
                    "item_id": "",
                    "label": "",
                    "available": False,
                    "state": "empty",
                    "item_title": "",
                    "category": "",
                    "duration_secs": 0.0,
                    "stream_url": "",
                }
            )
            continue

        iid = cfg["item_id"]
        lbl = cfg["label"]
        row = live_rows.get(iid)
        if (
            row is not None
            and int(row["deleted"] or 0) == 0
            and (int(row["pinned"] or 0) == 1 or int(row["expires_at"] or 0) > ts)
            and str(row["category"]) not in ("thumbnail", "pack_icon")
        ):
            primary_fmt = _primary_audio_format(str(row["formats_json"] or "[]"))
            clean_item_title = scrub_milestone_text(str(row["title"] or ""), max_len=64)
            pads.append(
                {
                    "slot": slot,
                    "item_id": iid,
                    "label": lbl or clean_item_title[:32],
                    "available": True,
                    "state": "active",
                    "item_title": clean_item_title,
                    "category": str(row["category"]),
                    "duration_secs": round(float(row["duration_secs"] or 0.0), 2),
                    "stream_url": f"/api/aux/vault/{iid}/download?fmt={primary_fmt}&inline=1",
                }
            )
        else:
            missing_state = "deleted" if (row is not None and int(row["deleted"] or 0) == 1) else "archived_10d"
            pads.append(
                {
                    "slot": slot,
                    "item_id": iid,
                    "label": lbl or "Archived Clip",
                    "available": False,
                    "state": missing_state,
                    "item_title": "",
                    "category": "",
                    "duration_secs": 0.0,
                    "stream_url": "",
                }
            )

    return {
        "ok": True,
        "max_pads": MAX_SOUNDBOARD_PADS,
        "pads": pads,
    }


def save_soundboard(db: AuxDB, body: Dict[str, Any], now_ts: Optional[int] = None) -> Tuple[int, Dict[str, Any]]:
    """R7-D: Validate and persist up to 9 soundboard pad bindings in SQLite meta."""
    ts = int(now_ts if now_ts is not None else time.time())
    raw_pads = body.get("pads")
    if not isinstance(raw_pads, list):
        return 400, {"ok": False, "error": "invalid_pads", "message": "pads must be a list of pad assignments."}
    if len(raw_pads) > MAX_SOUNDBOARD_PADS:
        return 400, {"ok": False, "error": "too_many_pads", "message": f"Soundboard supports at most {MAX_SOUNDBOARD_PADS} pads."}

    seen_slots: set[int] = set()
    normalized: List[Dict[str, Any]] = []

    for entry in raw_pads:
        if not isinstance(entry, dict):
            return 400, {"ok": False, "error": "invalid_pad_entry", "message": "Each pad entry must be an object."}
        slot = entry.get("slot")
        if isinstance(slot, bool) or not isinstance(slot, int) or slot < 0 or slot >= MAX_SOUNDBOARD_PADS:
            return 400, {"ok": False, "error": "invalid_slot", "message": "Each pad slot must be an integer from 0 to 8."}
        if slot in seen_slots:
            return 400, {"ok": False, "error": "duplicate_slot", "message": f"Duplicate soundboard slot {slot}."}
        seen_slots.add(slot)

        item_id = str(entry.get("item_id") or "").strip()
        if not item_id:
            continue
        if not _SAFE_ID_RE.fullmatch(item_id):
            return 400, {"ok": False, "error": "invalid_item_id", "message": "Invalid Vault item_id on soundboard pad."}

        raw_label = str(entry.get("label") or "")
        label = scrub_milestone_text(raw_label, max_len=32)
        if label:
            safety = check_kid_safe(label)
            if not safety.allowed:
                return 400, {"ok": False, "blocked": True, "error": safety.category, "message": safety.friendly_message}

        with db.read() as conn:
            row = conn.execute(
                "SELECT id, title, category FROM vault_items WHERE id = ? AND deleted = 0 AND (pinned = 1 OR expires_at > ?)",
                (item_id, ts),
            ).fetchone()
        if not row:
            return 404, {"ok": False, "error": "item_not_found", "message": f"Vault clip '{item_id}' not found or expired."}
        if str(row["category"]) in ("thumbnail", "pack_icon"):
            return 400, {"ok": False, "error": "audio_required", "message": "Soundboard pads can only hold audio clips, not thumbnails."}

        final_label = label or scrub_milestone_text(str(row["title"] or "Clip"), max_len=32)
        normalized.append({"slot": slot, "item_id": item_id, "label": final_label})

    normalized.sort(key=lambda p: int(p["slot"]))
    db.set_meta(SOUNDBOARD_META_KEY, json.dumps(normalized, separators=(",", ":")))
    return 200, get_soundboard(db, now_ts=ts)
