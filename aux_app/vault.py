"""10-Day Auto-Delete Media Vault with strict realpath + O_NOFOLLOW containment and Dual 12-Slot Minecraft Pack exporter."""

from __future__ import annotations

import base64
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import time
from typing import Any, Dict, List, Optional, Tuple
import uuid
import zipfile
import zlib

from .config import AuxConfig
from .db import AuxDB, utc_now_iso
from .milestones import award_milestone, mark_ref_archived
from .safety import check_kid_safe

DEFAULT_RETENTION_SECS = 10 * 86400
MAX_VAULT_PINS = 5
MAX_PINNED_TOTAL_BYTES = 256 * 1024 * 1024
EXPIRING_SOON_SECS = 2 * 86400
ALLOWED_FORMATS = frozenset({"mp3", "wav", "ogg", "png", "mp4", "shorts_mp4"})

MIME_BY_FORMAT = {
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "ogg": "audio/ogg",
    "png": "image/png",
    "mp4": "video/mp4",
    "shorts_mp4": "video/mp4",
}

FILENAME_BY_FORMAT = {
    "mp3": "track.mp3",
    "wav": "track.wav",
    "ogg": "track.ogg",
    "png": "thumb.png",
    "mp4": "visualizer_16x9.mp4",
    "shorts_mp4": "visualizer_9x16.mp4",
}

DISC_SLOT_ORDER: Tuple[str, ...] = (
    "cat",
    "blocks",
    "chirp",
    "far",
    "mall",
    "mellohi",
    "stal",
    "strad",
    "ward",
    "wait",
    "otherside",
    "pigstep",
)

DISC_SLOT_MAP: Dict[str, Dict[str, str]] = {
    "cat": {"label": "Cat (Green)", "java_sound": "music_disc.cat", "bedrock_sound": "record.cat", "java_lang": "item.minecraft.music_disc_cat.desc", "bedrock_lang": "item.record_cat.desc"},
    "blocks": {"label": "Blocks (Orange)", "java_sound": "music_disc.blocks", "bedrock_sound": "record.blocks", "java_lang": "item.minecraft.music_disc_blocks.desc", "bedrock_lang": "item.record_blocks.desc"},
    "chirp": {"label": "Chirp (Red)", "java_sound": "music_disc.chirp", "bedrock_sound": "record.chirp", "java_lang": "item.minecraft.music_disc_chirp.desc", "bedrock_lang": "item.record_chirp.desc"},
    "far": {"label": "Far (Lime)", "java_sound": "music_disc.far", "bedrock_sound": "record.far", "java_lang": "item.minecraft.music_disc_far.desc", "bedrock_lang": "item.record_far.desc"},
    "mall": {"label": "Mall (Purple)", "java_sound": "music_disc.mall", "bedrock_sound": "record.mall", "java_lang": "item.minecraft.music_disc_mall.desc", "bedrock_lang": "item.record_mall.desc"},
    "mellohi": {"label": "Mellohi (Pink)", "java_sound": "music_disc.mellohi", "bedrock_sound": "record.mellohi", "java_lang": "item.minecraft.music_disc_mellohi.desc", "bedrock_lang": "item.record_mellohi.desc"},
    "stal": {"label": "Stal (Black)", "java_sound": "music_disc.stal", "bedrock_sound": "record.stal", "java_lang": "item.minecraft.music_disc_stal.desc", "bedrock_lang": "item.record_stal.desc"},
    "strad": {"label": "Strad (White)", "java_sound": "music_disc.strad", "bedrock_sound": "record.strad", "java_lang": "item.minecraft.music_disc_strad.desc", "bedrock_lang": "item.record_strad.desc"},
    "ward": {"label": "Ward (Teal)", "java_sound": "music_disc.ward", "bedrock_sound": "record.ward", "java_lang": "item.minecraft.music_disc_ward.desc", "bedrock_lang": "item.record_ward.desc"},
    "wait": {"label": "Wait (Blue)", "java_sound": "music_disc.wait", "bedrock_sound": "record.wait", "java_lang": "item.minecraft.music_disc_wait.desc", "bedrock_lang": "item.record_wait.desc"},
    "otherside": {"label": "Otherside (Cyan)", "java_sound": "music_disc.otherside", "bedrock_sound": "record.otherside", "java_lang": "item.minecraft.music_disc_otherside.desc", "bedrock_lang": "item.record_otherside.desc"},
    "pigstep": {"label": "Pigstep (Nether Gold)", "java_sound": "music_disc.pigstep", "bedrock_sound": "record.pigstep", "java_lang": "item.minecraft.music_disc_pigstep.desc", "bedrock_lang": "item.record_pigstep.desc"},
}

BEDROCK_UUID_NS = uuid.UUID("8d636e1c-7e4b-4b70-9c56-48d88a2b71f4")

SFX_SLOT_ORDER: Tuple[str, ...] = (
    "level_up",
    "boss_entrance",
    "victory_fanfare",
)

SFX_SLOT_MAP: Dict[str, Dict[str, str]] = {
    "level_up": {
        "label": "Level Up",
        "java_sound": "entity.player.levelup",
        "bedrock_sound": "random.levelup",
        "bedrock_category": "player",
        "java_cmd": "/playsound minecraft:entity.player.levelup player @p",
        "bedrock_cmd": "/playsound random.levelup @p",
    },
    "boss_entrance": {
        "label": "Boss Entrance",
        "java_sound": "entity.ender_dragon.growl",
        "bedrock_sound": "mob.enderdragon.growl",
        "bedrock_category": "hostile",
        "java_cmd": "/playsound minecraft:entity.ender_dragon.growl hostile @p",
        "bedrock_cmd": "/playsound mob.enderdragon.growl @p",
    },
    "victory_fanfare": {
        "label": "Victory Fanfare",
        "java_sound": "ui.toast.challenge_complete",
        "bedrock_sound": "random.totem",
        "bedrock_category": "player",
        "java_cmd": "/playsound minecraft:ui.toast.challenge_complete player @p",
        "bedrock_cmd": "/playsound random.totem @p",
    },
}

MAX_SFX_PACK_BYTES = 32 * 1024 * 1024
SFX_UUID_NS = uuid.UUID("3a4f8b92-19e4-49d6-8f1e-55c92b7d4109")

_SAFE_SLUG_RE = re.compile(r"[^a-z0-9_-]+")
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
_CLEAN_ENV_KEYS = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "TERM", "TZ", "TMPDIR")


def _clean_env() -> Dict[str, str]:
    env = {k: os.environ[k] for k in _CLEAN_ENV_KEYS if k in os.environ}
    env.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin")
    return env


def sanitize_filename_stem(title: str, fallback: str = "aux-creation") -> str:
    low = (title or "").strip().lower().replace(" ", "_")
    slug = _SAFE_SLUG_RE.sub("_", low).strip("_-")
    return (slug[:48] or fallback)


def clean_mc_text(text: str, max_len: int = 80) -> str:
    """Strip CR/LF, control characters, and typographic dashes for Minecraft JSON/lang files."""
    raw = (text or "").replace("\u2014", " - ").replace("\u2013", "-")
    cleaned = "".join(ch for ch in raw if ord(ch) >= 32 and ch not in ("\r", "\n", "\t"))
    cleaned = " ".join(cleaned.split()).strip()
    return (cleaned[:max_len] or "Creator Track")


def validate_disc_slot(disc: Optional[str]) -> Optional[str]:
    if disc is None or str(disc).strip() == "":
        return "cat"
    slot = str(disc).strip().lower()
    return slot if slot in DISC_SLOT_MAP else None


def build_astra_gradient_png(width: int = 256, height: int = 256) -> bytes:
    """Generate a deterministic Astra V1 purple/teal voxel gradient PNG in pure Python stdlib."""
    def chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    raw_rows = bytearray()
    tile = max(8, min(width, height) // 12)
    for y in range(height):
        raw_rows.append(0)
        ty = y // tile
        fy = y / max(1, height - 1)
        for x in range(width):
            tx = x // tile
            fx = x / max(1, width - 1)
            # Blend #100C20 -> #A883FF -> #73E7D3 with subtle voxel tile highlight
            r = int(16 + (152 * fx * 0.65) + (38 * fy))
            g = int(12 + (110 * fy * 0.75) + (95 * fx * fy))
            b = int(32 + (195 * (0.45 + 0.55 * fx)))
            if (tx + ty) % 2 == 0:
                r = min(255, r + 10)
                g = min(255, g + 8)
                b = min(255, b + 16)
            raw_rows.extend((min(255, r), min(255, g), min(255, b)))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=6)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", idat)
        + chunk(b"IEND", b"")
    )


NON_AUDIO_CATEGORIES = frozenset({"thumbnail", "pack_icon"})
VIDEO_CATEGORIES = frozenset({"video_clip", "video"})


def category_for_kind(kind: str) -> str:
    k = (kind or "").strip().lower()
    if k in ("vocal_song", "instrumental_beat", "music"):
        return "music"
    if k == "sfx":
        return "sfx"
    if k == "voice_over":
        return "voice_over"
    if k in ("voice_intro", "voice", "tts"):
        return "voice"
    if k == "thumbnail":
        return "thumbnail"
    if k == "pack_icon":
        return "pack_icon"
    if k in ("video_clip", "clip"):
        return "video_clip"
    if k in ("video", "clip_render"):
        return "video"
    return "music"


def safe_resolve_under_media(media_dir: Path, *parts: str) -> Optional[Path]:
    """Resolve path strictly inside media_dir, refusing traversal and symlinks."""
    if not parts:
        return None
    root = Path(os.path.realpath(str(media_dir)))
    candidate = root
    for part in parts:
        if not part or part in (".", "..") or "/" in part or "\\" in part or "\x00" in part:
            return None
        candidate = candidate / part
        if candidate.is_symlink():
            return None
    resolved = Path(os.path.realpath(str(candidate)))
    try:
        resolved.relative_to(root)
    except ValueError:
        return None
    return resolved


def open_regular_nofollow(media_dir: Path, *parts: str) -> Optional[Tuple[int, os.stat_result, Path]]:
    """Open an existing regular file under media_dir using O_NOFOLLOW. Caller owns fd."""
    path = safe_resolve_under_media(media_dir, *parts)
    if path is None:
        return None
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(path), flags)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            os.close(fd)
            return None
        return fd, st, path
    except OSError:
        os.close(fd)
        return None


def safe_delete_item_dir(media_dir: Path, rel_dir: str) -> bool:
    """Safely remove an item directory strictly inside media_dir without following symlinks."""
    if not rel_dir or not _SAFE_ID_RE.fullmatch(rel_dir):
        return False
    root = Path(os.path.realpath(str(media_dir)))
    target = root / rel_dir
    if target.is_symlink():
        return False
    resolved = Path(os.path.realpath(str(target)))
    try:
        resolved.relative_to(root)
    except ValueError:
        return False
    if resolved == root or not resolved.exists():
        return False
    if not resolved.is_dir():
        return False
    for entry in list(resolved.iterdir()):
        if entry.is_symlink():
            try:
                entry.unlink()
            except OSError:
                pass
        elif entry.is_file():
            try:
                entry.unlink()
            except OSError:
                pass
        elif entry.is_dir():
            shutil.rmtree(entry, ignore_errors=True)
    try:
        resolved.rmdir()
        return True
    except OSError:
        return False


def purge_expired_media(db: AuxDB, media_dir: Path, now_ts: Optional[int] = None) -> Dict[str, Any]:
    """Delete expired or deleted vault items strictly within media_dir."""
    ts = int(now_ts if now_ts is not None else time.time())
    media_dir.mkdir(parents=True, exist_ok=True)
    with db.read() as conn:
        rows = conn.execute(
            "SELECT id, rel_dir, deleted FROM vault_items WHERE deleted = 1 OR (pinned = 0 AND expires_at <= ?)",
            (ts,),
        ).fetchall()

    purged_ids: List[str] = []
    expired_ids: List[str] = []
    deleted_ids: List[str] = []
    for row in rows:
        item_id = str(row["id"])
        rel_dir = str(row["rel_dir"])
        safe_delete_item_dir(media_dir, rel_dir)
        purged_ids.append(item_id)
        if int(row["deleted"] or 0) == 1:
            deleted_ids.append(item_id)
        else:
            expired_ids.append(item_id)

    if expired_ids:
        mark_ref_archived(db, expired_ids, "expired_10d")
    if deleted_ids:
        mark_ref_archived(db, deleted_ids, "manual_delete")

    if purged_ids:
        with db.transaction() as conn:
            conn.executemany("DELETE FROM vault_items WHERE id = ?", [(i,) for i in purged_ids])

    return {"purged_count": len(purged_ids), "purged_ids": purged_ids, "checked_at": utc_now_iso(ts)}


def serialize_vault_row(row: Any, now_ts: Optional[int] = None) -> Dict[str, Any]:
    ts = int(now_ts if now_ts is not None else time.time())
    item_id = str(row["id"])
    kind = str(row["kind"])
    category = str(row["category"])
    created_at = int(row["created_at"])
    expires_at = int(row["expires_at"])
    secs_left = max(0, expires_at - ts)
    days_left = max(0, (secs_left + 86399) // 86400) if secs_left > 0 else 0
    try:
        formats = json.loads(str(row["formats_json"] or "[]"))
    except ValueError:
        formats = []

    urls: Dict[str, str] = {}
    if category in NON_AUDIO_CATEGORIES:
        urls["stream"] = f"/api/aux/vault/{item_id}/download?fmt=png&inline=1"
        urls["png"] = f"/api/aux/vault/{item_id}/download?fmt=png"
    elif category in VIDEO_CATEGORIES:
        urls["stream"] = f"/api/aux/vault/{item_id}/download?fmt=mp4&inline=1"
        urls["mp4"] = f"/api/aux/vault/{item_id}/download?fmt=mp4"
        urls["mp4_stream"] = f"/api/aux/vault/{item_id}/download?fmt=mp4&inline=1"
        if "png" in formats:
            urls["png"] = f"/api/aux/vault/{item_id}/download?fmt=png&inline=1"
            urls["poster"] = f"/api/aux/vault/{item_id}/download?fmt=png&inline=1"
        if "shorts_mp4" in formats:
            urls["shorts_mp4"] = f"/api/aux/vault/{item_id}/download?fmt=shorts_mp4"
            urls["shorts_mp4_stream"] = f"/api/aux/vault/{item_id}/download?fmt=shorts_mp4&inline=1"
    else:
        primary_fmt = "mp3" if "mp3" in formats else ("wav" if "wav" in formats else "ogg")
        urls["stream"] = f"/api/aux/vault/{item_id}/download?fmt={primary_fmt}&inline=1"
        urls["mp3"] = f"/api/aux/vault/{item_id}/download?fmt=mp3"
        urls["wav"] = f"/api/aux/vault/{item_id}/download?fmt=wav"
        urls["ogg"] = f"/api/aux/vault/{item_id}/download?fmt=ogg"
        urls["minecraft_pack"] = f"/api/aux/vault/{item_id}/minecraft-pack.zip"
        urls["minecraft_bedrock_pack"] = f"/api/aux/vault/{item_id}/minecraft-pack.mcpack"
        if "mp4" in formats:
            urls["mp4"] = f"/api/aux/vault/{item_id}/download?fmt=mp4"
            urls["mp4_stream"] = f"/api/aux/vault/{item_id}/download?fmt=mp4&inline=1"
        if "shorts_mp4" in formats:
            urls["shorts_mp4"] = f"/api/aux/vault/{item_id}/download?fmt=shorts_mp4"
            urls["shorts_mp4_stream"] = f"/api/aux/vault/{item_id}/download?fmt=shorts_mp4&inline=1"

    return {
        "id": item_id,
        "kind": kind,
        "category": category,
        "title": str(row["title"]),
        "prompt": str(row["prompt"]),
        "sounds_like": str(row["sounds_like"]),
        "about": str(row["about"]),
        "duration_secs": round(float(row["duration_secs"] or 0.0), 2),
        "formats": formats,
        "project_id": row["project_id"],
        "created_at": utc_now_iso(created_at),
        "expires_at": utc_now_iso(expires_at),
        "pinned": bool(int(row["pinned"] or 0)) if "pinned" in row.keys() else False,
        "pinned_at": utc_now_iso(int(row["pinned_at"])) if ("pinned_at" in row.keys() and row["pinned_at"] is not None) else None,
        "seconds_remaining": secs_left,
        "days_remaining": days_left,
        "expiring_soon": secs_left < EXPIRING_SOON_SECS,
        "urls": urls,
    }


class MediaVault:
    def __init__(self, db: AuxDB, cfg: AuxConfig):
        self.db = db
        self.cfg = cfg
        self.media_dir = Path(cfg.media_dir)
        self.media_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.media_dir, 0o700)
        except OSError:
            pass

    def purge_expired(self, now_ts: Optional[int] = None) -> Dict[str, Any]:
        return purge_expired_media(self.db, self.media_dir, now_ts=now_ts)

    def create_item_dir(self) -> Tuple[str, Path]:
        item_id = f"item_{uuid.uuid4().hex[:12]}"
        target = safe_resolve_under_media(self.media_dir, item_id)
        if target is None:
            raise RuntimeError("Failed to create safe vault directory")
        target.mkdir(parents=True, exist_ok=False)
        return item_id, target

    def register_item(
        self,
        *,
        item_id: str,
        kind: str,
        title: str,
        prompt: str = "",
        sounds_like: str = "",
        about: str = "",
        duration_secs: float = 0.0,
        formats: List[str],
        project_id: Optional[str] = None,
        created_at: Optional[int] = None,
        expires_at: Optional[int] = None,
    ) -> Dict[str, Any]:
        ts = int(created_at if created_at is not None else time.time())
        exp = int(expires_at) if expires_at is not None else (ts + int(self.cfg.retention_secs or DEFAULT_RETENTION_SECS))
        cat = category_for_kind(kind)
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO vault_items("
                "id, kind, category, title, prompt, sounds_like, about, duration_secs, "
                "formats_json, rel_dir, project_id, created_at, expires_at, deleted"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)",
                (
                    item_id,
                    kind,
                    cat,
                    title[:120],
                    prompt[:1000],
                    sounds_like[:240],
                    about[:500],
                    float(duration_secs),
                    json.dumps(formats),
                    item_id,
                    project_id,
                    ts,
                    exp,
                ),
            )
            row = conn.execute("SELECT * FROM vault_items WHERE id = ?", (item_id,)).fetchone()
        if str(row["category"]) not in NON_AUDIO_CATEGORIES and str(row["category"]) not in VIDEO_CATEGORIES:
            award_milestone(self.db, "first_song", ref_id=item_id, ref_kind="vault", ref_title=title, earned_at=ts)
        return serialize_vault_row(row, now_ts=ts)

    def add_format(self, item_id: str, fmt: str) -> None:
        if fmt not in ALLOWED_FORMATS:
            return
        with self.db.transaction() as conn:
            row = conn.execute("SELECT formats_json FROM vault_items WHERE id = ?", (item_id,)).fetchone()
            if not row:
                return
            try:
                fmts = json.loads(str(row["formats_json"] or "[]"))
            except ValueError:
                fmts = []
            if fmt not in fmts:
                fmts.append(fmt)
                conn.execute(
                    "UPDATE vault_items SET formats_json = ? WHERE id = ?",
                    (json.dumps(fmts), item_id),
                )

    def list_items(
        self,
        *,
        kind_filter: Optional[str] = None,
        project_id: Optional[str] = None,
        now_ts: Optional[int] = None,
    ) -> Dict[str, Any]:
        ts = int(now_ts if now_ts is not None else time.time())
        clauses = ["deleted = 0", "(pinned = 1 OR expires_at > ?)"]
        params: List[Any] = [ts]
        kf = (kind_filter or "all").strip().lower()
        if kf and kf != "all":
            if kf in ("music", "sfx", "voice", "voice_over", "thumbnail", "pack_icon", "video_clip", "video"):
                clauses.append("category = ?")
                params.append(kf)
            else:
                clauses.append("kind = ?")
                params.append(kf)
        if project_id:
            clauses.append("project_id = ?")
            params.append(project_id.strip())
        sql = "SELECT * FROM vault_items WHERE " + " AND ".join(clauses) + " ORDER BY created_at DESC"
        with self.db.read() as conn:
            rows = conn.execute(sql, params).fetchall()
            pinned_count = int(conn.execute("SELECT COUNT(*) FROM vault_items WHERE deleted = 0 AND pinned = 1").fetchone()[0])
        return {
            "ok": True,
            "retention_days": max(1, int(self.cfg.retention_secs // 86400)),
            "pinned_count": pinned_count,
            "max_pins": MAX_VAULT_PINS,
            "disc_slots": [{"id": d, "label": DISC_SLOT_MAP[d]["label"]} for d in DISC_SLOT_ORDER],
            "sfx_slots": [
                {
                    "id": s,
                    "label": SFX_SLOT_MAP[s]["label"],
                    "java_sound": SFX_SLOT_MAP[s]["java_sound"],
                    "bedrock_sound": SFX_SLOT_MAP[s]["bedrock_sound"],
                    "java_cmd": SFX_SLOT_MAP[s]["java_cmd"],
                    "bedrock_cmd": SFX_SLOT_MAP[s]["bedrock_cmd"],
                }
                for s in SFX_SLOT_ORDER
            ],
            "items": [serialize_vault_row(r, now_ts=ts) for r in rows],
        }

    def get_item_row(self, item_id: str, now_ts: Optional[int] = None) -> Optional[Any]:
        if not item_id or not _SAFE_ID_RE.fullmatch(item_id):
            return None
        ts = int(now_ts if now_ts is not None else time.time())
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM vault_items WHERE id = ? AND deleted = 0 AND (pinned = 1 OR expires_at > ?)",
                (item_id, ts),
            ).fetchone()
        return row

    def get_item(self, item_id: str, now_ts: Optional[int] = None) -> Optional[Dict[str, Any]]:
        row = self.get_item_row(item_id, now_ts=now_ts)
        return serialize_vault_row(row, now_ts=now_ts) if row else None

    def find_linked_thumbnail_row(self, item_row: Any) -> Optional[Any]:
        project_id = item_row["project_id"]
        if not project_id:
            return None
        ts = int(time.time())
        with self.db.read() as conn:
            trow = conn.execute(
                "SELECT * FROM vault_items WHERE project_id = ? AND category = 'thumbnail' "
                "AND deleted = 0 AND (pinned = 1 OR expires_at > ?) ORDER BY created_at DESC LIMIT 1",
                (str(project_id), ts),
            ).fetchone()
        return trow

    def find_linked_thumbnail_path(self, item_row: Any) -> Optional[Path]:
        trow = self.find_linked_thumbnail_row(item_row)
        if not trow:
            return None
        p = safe_resolve_under_media(self.media_dir, str(trow["rel_dir"]), "thumb.png")
        if p is not None and p.is_file() and not p.is_symlink():
            return p
        return None

    def resolve_custom_pack_icon(self, icon_id: Optional[str]) -> Tuple[int, Optional[bytes], str, str]:
        """R10-D: Validate and load a 256x256 pack_icon PNG via O_NOFOLLOW (strictly category=='pack_icon')."""
        cid = str(icon_id or "").strip()
        if not cid:
            return 200, None, "", ""
        if not _SAFE_ID_RE.fullmatch(cid):
            return 400, None, "invalid_icon_id", "Invalid pack icon ID."
        row = self.get_item_row(cid)
        if not row:
            return 404, None, "icon_not_found", "Selected pack icon not found or expired."
        if str(row["category"]) != "pack_icon":
            return 400, None, "pack_icon_required", "Selected item is not a 256x256 Minecraft pack icon."
        opened = open_regular_nofollow(self.media_dir, str(row["rel_dir"]), "thumb.png")
        if opened is None:
            return 404, None, "icon_missing", "Pack icon file is missing."
        fd, st, _ = opened
        try:
            if st.st_size <= 0 or st.st_size > MAX_PACK_ICON_PNG_BYTES:
                os.close(fd)
                return 400, None, "invalid_pack_icon", "Pack icon PNG size is invalid."
            with os.fdopen(fd, "rb") as fp:
                raw = fp.read(MAX_PACK_ICON_PNG_BYTES + 1)
        except OSError:
            return 500, None, "icon_read_failed", "Could not read pack icon."
        sc, clean_png, serr = sanitize_exact_dims_png(raw, 256, 256, max_bytes=MAX_PACK_ICON_PNG_BYTES)
        if sc != 200 or clean_png is None:
            return 400, None, "invalid_pack_icon", serr
        return 200, clean_png, "", ""

    def _build_pack_icon_png(self, item_row: Any) -> bytes:
        thumb = self.find_linked_thumbnail_path(item_row)
        if thumb is not None:
            tmp_icon = safe_resolve_under_media(self.media_dir, str(item_row["rel_dir"]), f"tmp_icon_{uuid.uuid4().hex[:8]}.png")
            if tmp_icon is not None:
                cmd = [
                    self.cfg.ffmpeg_bin,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(thumb),
                    "-vf",
                    "scale=256:256:force_original_aspect_ratio=increase,crop=256:256",
                    "-frames:v",
                    "1",
                    str(tmp_icon),
                ]
                try:
                    proc = subprocess.run(cmd, capture_output=True, timeout=20, shell=False, check=False, env=_clean_env())
                    if proc.returncode == 0 and tmp_icon.is_file() and not tmp_icon.is_symlink():
                        data = tmp_icon.read_bytes()
                        if data.startswith(b"\x89PNG\r\n\x1a\n"):
                            return data
                except (OSError, subprocess.TimeoutExpired):
                    pass
                finally:
                    try:
                        if tmp_icon.exists():
                            tmp_icon.unlink()
                    except OSError:
                        pass
        return build_astra_gradient_png(256, 256)

    def patch_item(
        self,
        item_id: str,
        body: Dict[str, Any],
        *,
        now_ts: Optional[int] = None,
    ) -> Tuple[int, Dict[str, Any]]:
        """R22-C: Atomic kid-safe Vault title rename / project link (DB title only, never mutates rel_dir)."""
        ts = int(now_ts if now_ts is not None else time.time())
        parsed_title: Optional[str] = None

        if "title" in body and body["title"] is not None:
            raw_t = str(body["title"]).replace("\u2014", "-").replace("\u2013", "-")
            cleaned_chars = "".join(" " if (ord(ch) < 32 or ord(ch) == 127) else ch for ch in raw_t)
            candidate = " ".join(cleaned_chars.strip().split())
            if not candidate or len(candidate) > 80:
                return 400, {"ok": False, "error": "invalid_title", "message": "Title must be 1 to 80 characters."}
            safety = check_kid_safe(candidate, check_minecraft_cmd=False)
            if not safety.allowed:
                return 400, {"ok": False, "blocked": True, "error": safety.category, "message": safety.friendly_message}
            parsed_title = candidate

        has_project = "project_id" in body
        req_pid = body.get("project_id") if has_project else None

        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM vault_items WHERE id = ?", (item_id,)).fetchone()
            if not row or int(row["deleted"] or 0) != 0:
                return 404, {"ok": False, "error": "not_found", "message": "Vault item not found."}
            if int(row["pinned"] or 0) == 0 and int(row["expires_at"] or 0) <= ts:
                return 409, {"ok": False, "error": "item_expired", "message": "This item has already expired."}

            new_title = parsed_title if parsed_title is not None else str(row["title"])
            new_project_id = row["project_id"]
            if has_project:
                if req_pid is None or str(req_pid).strip() == "":
                    new_project_id = None
                else:
                    pid_str = str(req_pid).strip()
                    proj = conn.execute("SELECT id FROM youtube_projects WHERE id = ?", (pid_str,)).fetchone()
                    if not proj:
                        return 404, {"ok": False, "error": "project_not_found", "message": "YouTube project not found."}
                    new_project_id = pid_str

            cur = conn.execute(
                "UPDATE vault_items SET title = ?, project_id = ? WHERE id = ? AND deleted = 0",
                (new_title, new_project_id, item_id),
            )
            if cur.rowcount != 1:
                return 404, {"ok": False, "error": "not_found", "message": "Vault item not found."}
            updated = conn.execute("SELECT * FROM vault_items WHERE id = ?", (item_id,)).fetchone()
            if not updated:
                return 404, {"ok": False, "error": "not_found", "message": "Vault item not found."}
        return 200, {"ok": True, "item": serialize_vault_row(updated, now_ts=ts)}

    def delete_item(self, item_id: str) -> Tuple[int, Dict[str, Any]]:
        row = self.get_item_row(item_id)
        if not row:
            return 404, {"ok": False, "error": "not_found", "message": "Vault item not found."}
        safe_delete_item_dir(self.media_dir, str(row["rel_dir"]))
        mark_ref_archived(self.db, [item_id], "manual_delete")
        with self.db.transaction() as conn:
            conn.execute("UPDATE vault_items SET deleted = 1, pinned = 0, pinned_at = NULL WHERE id = ?", (item_id,))
            conn.execute("DELETE FROM vault_items WHERE id = ?", (item_id,))
        return 200, {"ok": True, "deleted": True, "id": item_id}

    def _item_disk_bytes_nofollow(self, rel_dir: str) -> int:
        """Sum regular file sizes strictly inside media_dir/rel_dir without following symlinks."""
        item_dir = safe_resolve_under_media(self.media_dir, rel_dir)
        if item_dir is None or not item_dir.is_dir() or item_dir.is_symlink():
            return 0
        total = 0
        try:
            for child in item_dir.iterdir():
                if child.is_symlink():
                    continue
                try:
                    st = os.lstat(str(child))
                    if stat.S_ISREG(st.st_mode):
                        total += max(0, int(st.st_size))
                except OSError:
                    continue
        except OSError:
            return 0
        return total

    def pin_item(
        self,
        item_id: str,
        *,
        now_ts: Optional[int] = None,
        max_pinned_bytes: int = MAX_PINNED_TOTAL_BYTES,
    ) -> Tuple[int, Dict[str, Any]]:
        """R21-C: Pin a Vault favorite (max 5 items, <=256 MiB aggregate pinned bytes, atomic BEGIN IMMEDIATE)."""
        ts = int(now_ts if now_ts is not None else time.time())
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM vault_items WHERE id = ? AND deleted = 0",
                (item_id,),
            ).fetchone()
            if not row:
                return 404, {"ok": False, "error": "not_found", "message": "Vault item not found."}

            pinned_rows = conn.execute(
                "SELECT id, rel_dir FROM vault_items WHERE deleted = 0 AND pinned = 1"
            ).fetchall()
            pinned_count = len(pinned_rows)

            if int(row["pinned"] or 0) == 1:
                return 200, {
                    "ok": True,
                    "already_pinned": True,
                    "item": serialize_vault_row(row, now_ts=ts),
                    "pinned_count": pinned_count,
                    "max_pins": MAX_VAULT_PINS,
                }

            if int(row["expires_at"] or 0) <= ts:
                return 409, {
                    "ok": False,
                    "error": "item_expired",
                    "message": "This item has already expired and cannot be pinned.",
                }

            if pinned_count >= MAX_VAULT_PINS:
                return 409, {
                    "ok": False,
                    "error": "pin_limit_reached",
                    "message": f"You can pin up to {MAX_VAULT_PINS} favorites at a time. Unpin one first!",
                    "pinned_count": pinned_count,
                    "max_pins": MAX_VAULT_PINS,
                }

            agg_bytes = self._item_disk_bytes_nofollow(str(row["rel_dir"]))
            for pr in pinned_rows:
                agg_bytes += self._item_disk_bytes_nofollow(str(pr["rel_dir"]))
            if agg_bytes > max_pinned_bytes:
                return 409, {
                    "ok": False,
                    "error": "pinned_bytes_limit",
                    "message": "Pinned favorites exceed the 256 MiB storage limit. Unpin a larger item first.",
                    "max_pinned_bytes": max_pinned_bytes,
                    "pinned_count": pinned_count,
                    "max_pins": MAX_VAULT_PINS,
                }

            conn.execute(
                "UPDATE vault_items SET pinned = 1, pinned_at = ? WHERE id = ? AND deleted = 0 AND pinned = 0",
                (ts, item_id),
            )
            updated = conn.execute("SELECT * FROM vault_items WHERE id = ?", (item_id,)).fetchone()
            new_count = int(
                conn.execute("SELECT COUNT(*) FROM vault_items WHERE deleted = 0 AND pinned = 1").fetchone()[0]
            )
        return 200, {
            "ok": True,
            "already_pinned": False,
            "item": serialize_vault_row(updated, now_ts=ts),
            "pinned_count": new_count,
            "max_pins": MAX_VAULT_PINS,
        }

    def unpin_item(
        self,
        item_id: str,
        body: Dict[str, Any],
        *,
        confirmed_query: bool = False,
        now_ts: Optional[int] = None,
    ) -> Tuple[int, Dict[str, Any]]:
        """R21-C: Confirm-gated unpin setting expires_at = max(expires_at, now + retention_secs)."""
        confirmed = bool(confirmed_query) or (body.get("confirm") is True)
        if not confirmed:
            return 400, {
                "ok": False,
                "error": "confirm_required",
                "message": "Confirmation is required before unpinning a favorite.",
            }
        ts = int(now_ts if now_ts is not None else time.time())
        retention = int(self.cfg.retention_secs or DEFAULT_RETENTION_SECS)
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM vault_items WHERE id = ? AND deleted = 0",
                (item_id,),
            ).fetchone()
            if not row:
                return 404, {"ok": False, "error": "not_found", "message": "Vault item not found."}

            if int(row["pinned"] or 0) == 0:
                cur_count = int(
                    conn.execute("SELECT COUNT(*) FROM vault_items WHERE deleted = 0 AND pinned = 1").fetchone()[0]
                )
                return 200, {
                    "ok": True,
                    "already_unpinned": True,
                    "item": serialize_vault_row(row, now_ts=ts),
                    "pinned_count": cur_count,
                    "max_pins": MAX_VAULT_PINS,
                }

            new_exp = max(int(row["expires_at"] or 0), ts + retention)
            conn.execute(
                "UPDATE vault_items SET pinned = 0, pinned_at = NULL, expires_at = ? "
                "WHERE id = ? AND deleted = 0 AND pinned = 1",
                (new_exp, item_id),
            )
            updated = conn.execute("SELECT * FROM vault_items WHERE id = ?", (item_id,)).fetchone()
            new_count = int(
                conn.execute("SELECT COUNT(*) FROM vault_items WHERE deleted = 0 AND pinned = 1").fetchone()[0]
            )
        return 200, {
            "ok": True,
            "already_unpinned": False,
            "item": serialize_vault_row(updated, now_ts=ts),
            "pinned_count": new_count,
            "max_pins": MAX_VAULT_PINS,
        }

    def ensure_ogg(self, item_row: Any) -> Optional[Path]:
        """Convert existing audio track to mono -ac 1 .ogg via ffmpeg (shell=False, clean env)."""
        rel_dir = str(item_row["rel_dir"])
        ogg_path = safe_resolve_under_media(self.media_dir, rel_dir, "track.ogg")
        if ogg_path is None:
            return None
        if ogg_path.is_file() and not ogg_path.is_symlink():
            return ogg_path

        src_path = None
        for cand_name in ("track.wav", "track.mp3"):
            p = safe_resolve_under_media(self.media_dir, rel_dir, cand_name)
            if p is not None and p.is_file() and not p.is_symlink():
                src_path = p
                break
        if src_path is None:
            return None

        cmd = [
            self.cfg.ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(src_path),
            "-ac",
            "1",
            "-c:a",
            "libvorbis",
            "-q:a",
            "5",
            str(ogg_path),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=60, shell=False, check=False, env=_clean_env())
        except (OSError, subprocess.TimeoutExpired):
            return None
        if proc.returncode != 0 or not ogg_path.is_file():
            return None

        self.add_format(str(item_row["id"]), "ogg")
        return ogg_path

    def open_download_file(self, item_id: str, fmt: str) -> Tuple[int, Optional[Tuple[int, os.stat_result, str, str]], str]:
        """Open vault file safely for streaming/download. Returns (status, (fd, stat, mime, filename), error)."""
        f = (fmt or "").strip().lower()
        if f not in ALLOWED_FORMATS:
            return 400, None, "Unsupported format."
        row = self.get_item_row(item_id)
        if not row:
            return 404, None, "Vault item not found."
        if str(row["category"]) in NON_AUDIO_CATEGORIES and f != "png":
            return 400, None, "Thumbnails are available in PNG format."
        if str(row["category"]) in VIDEO_CATEGORIES:
            if f not in ("mp4", "shorts_mp4", "png"):
                return 400, None, "Video clips are available in MP4 or PNG poster format."
        elif str(row["category"]) not in NON_AUDIO_CATEGORIES and f == "png":
            return 400, None, "Audio creations are available in MP3, WAV, OGG, or MP4 format."

        if f == "ogg":
            self.ensure_ogg(row)

        fname = FILENAME_BY_FORMAT[f]
        opened = open_regular_nofollow(self.media_dir, str(row["rel_dir"]), fname)
        if opened is None:
            return 404, None, "Requested format is not available for this item."
        fd, st, _ = opened
        ext = "mp4" if f in ("mp4", "shorts_mp4") else f
        suffix = "-shorts" if f == "shorts_mp4" else ""
        dl_name = f"{sanitize_filename_stem(str(row['title']), item_id)}{suffix}.{ext}"
        return 200, (fd, st, MIME_BY_FORMAT[f], dl_name), ""

    def _read_ogg_bytes(self, row: Any) -> Tuple[int, Optional[bytes], str]:
        if str(row["category"]) in NON_AUDIO_CATEGORIES or str(row["category"]) in VIDEO_CATEGORIES:
            return 400, None, "Minecraft music disc packs are for audio tracks."
        ogg_path = self.ensure_ogg(row)
        if ogg_path is None:
            return 500, None, "Could not prepare OGG audio for Minecraft pack."
        opened = open_regular_nofollow(self.media_dir, str(row["rel_dir"]), "track.ogg")
        if opened is None:
            return 404, None, "OGG track missing."
        fd, _, _ = opened
        try:
            with os.fdopen(fd, "rb") as fp:
                return 200, fp.read(), ""
        except OSError:
            return 500, None, "Could not read OGG audio."

    def build_minecraft_pack_zip(
        self,
        item_id: str,
        disc: Optional[str] = "cat",
        icon_id: Optional[str] = None,
    ) -> Tuple[int, Optional[bytes], str, str]:
        """Build a valid Java Edition 1.21+ Resource Pack ZIP for any of the 12 allowlisted vanilla disc slots."""
        slot = validate_disc_slot(disc)
        if slot is None:
            return 400, None, "", "Invalid disc slot. Choose one of: " + ", ".join(DISC_SLOT_ORDER)
        row = self.get_item_row(item_id)
        if not row:
            return 404, None, "", "Vault item not found."

        code, ogg_bytes, err = self._read_ogg_bytes(row)
        if code != 200 or ogg_bytes is None:
            return code, None, "", err

        spec = DISC_SLOT_MAP[slot]
        clean_title = clean_mc_text(str(row["title"]), max_len=64)
        disc_slug = sanitize_filename_stem(clean_title, "creator_track")
        pack_mcmeta = {
            "pack": {
                "pack_format": 34,
                "supported_formats": {"min_inclusive": 34, "max_inclusive": 64},
                "description": f"Creator AUX Disc ({slot}): {clean_title[:48]}",
            }
        }
        sounds_json = {
            spec["java_sound"]: {
                "replace": True,
                "sounds": [
                    {
                        "name": f"records/{disc_slug}",
                        "stream": True,
                    }
                ],
            },
            f"aux.{disc_slug}": {
                "sounds": [
                    {
                        "name": f"records/{disc_slug}",
                        "stream": True,
                    }
                ]
            },
        }
        lang_json = {
            spec["java_lang"]: f"Creator - {clean_title}",
        }
        ic, custom_icon, _, ierr = self.resolve_custom_pack_icon(icon_id)
        if ic != 200:
            return ic, None, "", ierr
        icon_png = custom_icon if custom_icon is not None else self._build_pack_icon_png(row)
        how_to = (
            "HOW TO USE YOUR CUSTOM MYCRAFT MUSIC DISC (JAVA EDITION)\n"
            "==========================================================\n\n"
            f"Track: {clean_title}\n"
            f"Disc Slot: {spec['label']} ({slot})\n"
            f"Custom Sound ID: aux.{disc_slug}\n\n"
            "1. Open Minecraft Java Edition (1.21+).\n"
            "2. Go to Options -> Resource Packs -> Open Pack Folder.\n"
            "3. Drag this .zip file straight into that folder.\n"
            "4. Turn the pack ON (move it to the Selected column) and click Done.\n"
            f"5. Put a '{slot}' Music Disc into a Jukebox in MyCraft to hear your song!\n"
            f"   Or run: /playsound minecraft:aux.{disc_slug} record @p\n\n"
            "Made with Creator's AUX Creator Studio!\n"
        )

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("pack.mcmeta", json.dumps(pack_mcmeta, indent=2) + "\n")
            zf.writestr("pack.png", icon_png)
            zf.writestr(f"assets/minecraft/sounds/records/{disc_slug}.ogg", ogg_bytes)
            zf.writestr("assets/minecraft/sounds.json", json.dumps(sounds_json, indent=2) + "\n")
            zf.writestr("assets/minecraft/lang/en_us.json", json.dumps(lang_json, indent=2) + "\n")
            zf.writestr("HOW-TO-USE-IN-MYCRAFT.txt", how_to)

        award_milestone(self.db, "mc_disc_creator", ref_id=item_id, ref_kind="vault", ref_title=str(row["title"]))
        zip_name = f"mycraft-disc-{slot}-{disc_slug}.zip"
        return 200, buf.getvalue(), zip_name, ""

    def build_minecraft_bedrock_mcpack(
        self,
        item_id: str,
        disc: Optional[str] = "cat",
        icon_id: Optional[str] = None,
    ) -> Tuple[int, Optional[bytes], str, str]:
        """Build a valid flat-root Bedrock Edition .mcpack for iPad/Console/Windows for any of the 12 vanilla disc slots."""
        slot = validate_disc_slot(disc)
        if slot is None:
            return 400, None, "", "Invalid disc slot. Choose one of: " + ", ".join(DISC_SLOT_ORDER)
        row = self.get_item_row(item_id)
        if not row:
            return 404, None, "", "Vault item not found."

        code, ogg_bytes, err = self._read_ogg_bytes(row)
        if code != 200 or ogg_bytes is None:
            return code, None, "", err

        spec = DISC_SLOT_MAP[slot]
        clean_title = clean_mc_text(str(row["title"]), max_len=64)
        disc_slug = sanitize_filename_stem(clean_title, "creator_track")
        header_uuid = str(uuid.uuid5(BEDROCK_UUID_NS, f"{item_id}:{slot}:header"))
        module_uuid = str(uuid.uuid5(BEDROCK_UUID_NS, f"{item_id}:{slot}:module"))

        manifest = {
            "format_version": 2,
            "header": {
                "name": f"AUX Disc ({slot}): {clean_title[:42]}",
                "description": f"Creator custom music disc replacing {slot} in Minecraft Bedrock.",
                "uuid": header_uuid,
                "version": [1, 0, 0],
                "min_engine_version": [1, 20, 0],
            },
            "modules": [
                {
                    "type": "resources",
                    "uuid": module_uuid,
                    "version": [1, 0, 0],
                }
            ],
        }
        sound_definitions = {
            "format_version": "1.14.0",
            "sound_definitions": {
                spec["bedrock_sound"]: {
                    "category": "record",
                    "sounds": [
                        {
                            "name": f"sounds/music/{disc_slug}",
                            "stream": True,
                            "load_on_low_memory": True,
                        }
                    ],
                }
            },
        }
        languages_json = ["en_US"]
        en_us_lang = f"{spec['bedrock_lang']}=Creator - {clean_title}\n"
        ic, custom_icon, _, ierr = self.resolve_custom_pack_icon(icon_id)
        if ic != 200:
            return ic, None, "", ierr
        icon_png = custom_icon if custom_icon is not None else self._build_pack_icon_png(row)
        how_to = (
            "HOW TO USE YOUR CUSTOM MYCRAFT MUSIC DISC (IPAD / BEDROCK)\n"
            "============================================================\n\n"
            f"Track: {clean_title}\n"
            f"Disc Slot: {spec['label']} ({slot})\n\n"
            "1. Tap the downloaded .mcpack file on your iPad, phone, or Windows PC.\n"
            "2. Choose Open in Minecraft (Minecraft imports it automatically!).\n"
            "3. Go to Settings -> Global Resources -> My Packs and activate this pack.\n"
            f"4. Drop a '{slot}' Music Disc into a Jukebox to play your custom song!\n\n"
            "Made with Creator's AUX Creator Studio!\n"
        )

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", json.dumps(manifest, indent=2) + "\n")
            zf.writestr("pack_icon.png", icon_png)
            zf.writestr(f"sounds/music/{disc_slug}.ogg", ogg_bytes)
            zf.writestr("sounds/sound_definitions.json", json.dumps(sound_definitions, indent=2) + "\n")
            zf.writestr("texts/languages.json", json.dumps(languages_json, indent=2) + "\n")
            zf.writestr("texts/en_US.lang", en_us_lang)
            zf.writestr("HOW-TO-USE-ON-IPAD-BEDROCK.txt", how_to)

        award_milestone(self.db, "mc_disc_creator", ref_id=item_id, ref_kind="vault", ref_title=str(row["title"]))
        pack_name = f"mycraft-disc-{slot}-{disc_slug}.mcpack"
        return 200, buf.getvalue(), pack_name, ""

    def probe_audio_duration(self, item_row: Any) -> float:
        """Probe audio duration accurately from WAV header or fallback to DB metadata."""
        rel_dir = str(item_row["rel_dir"])
        opened = open_regular_nofollow(self.media_dir, rel_dir, "track.wav")
        if opened is not None:
            fd, st, _ = opened
            try:
                with os.fdopen(fd, "rb") as fp:
                    hdr = fp.read(44)
                if len(hdr) >= 44 and hdr[:4] == b"RIFF" and hdr[8:12] == b"WAVE":
                    byte_rate = struct.unpack("<I", hdr[28:32])[0]
                    if byte_rate > 0:
                        dur = max(0.0, (st.st_size - 44) / float(byte_rate))
                        if dur > 0.05:
                            return round(dur, 3)
            except OSError:
                pass
        return round(float(item_row["duration_secs"] or 0.0), 3)

    def _resolve_sfx_slot_items(self, slot_map: Dict[str, str]) -> Tuple[int, Optional[List[Tuple[str, Any, bytes]]], str]:
        """Validate 1..3 allowlisted SFX slots and read their mono OGG bytes via O_NOFOLLOW."""
        if not slot_map:
            return 400, None, "Select at least one SFX clip (level_up, boss_entrance, or victory_fanfare)."
        resolved: List[Tuple[str, Any, bytes]] = []
        total_bytes = 0
        for raw_key, raw_id in slot_map.items():
            key = (raw_key or "").strip().lower()
            if key not in SFX_SLOT_MAP:
                return 400, None, "Invalid SFX slot. Allowed: " + ", ".join(SFX_SLOT_ORDER)
            item_id = (raw_id or "").strip()
            if not item_id:
                continue
            row = self.get_item_row(item_id)
            if not row:
                return 404, None, f"Vault item not found for {key}."
            code, ogg_bytes, err = self._read_ogg_bytes(row)
            if code != 200 or ogg_bytes is None:
                return code, None, err
            total_bytes += len(ogg_bytes)
            if total_bytes > MAX_SFX_PACK_BYTES:
                return 413, None, "SFX pack exceeds maximum 32 MiB size limit."
            resolved.append((key, row, ogg_bytes))
        if not resolved:
            return 400, None, "Select at least one SFX clip (level_up, boss_entrance, or victory_fanfare)."
        order_idx = {s: idx for idx, s in enumerate(SFX_SLOT_ORDER)}
        resolved.sort(key=lambda tup: order_idx[tup[0]])
        return 200, resolved, ""

    def build_sfx_pack_zip(self, slot_map: Dict[str, str]) -> Tuple[int, Optional[bytes], str, str]:
        """Build a valid Java Edition 1.21+ 3-SFX Resource Pack ZIP."""
        code, items, err = self._resolve_sfx_slot_items(slot_map)
        if code != 200 or not items:
            return code, None, "", err

        pack_mcmeta = {
            "pack": {
                "pack_format": 34,
                "supported_formats": {"min_inclusive": 34, "max_inclusive": 64},
                "description": "Creator AUX Custom 3-SFX Pack (Java 1.21+)",
            }
        }
        sounds_json: Dict[str, Any] = {}
        lang_json: Dict[str, str] = {}
        cmd_lines: List[str] = []

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for slot, row, ogg_bytes in items:
                spec = SFX_SLOT_MAP[slot]
                clean_title = clean_mc_text(str(row["title"]), max_len=64)
                zf.writestr(f"assets/minecraft/sounds/aux_sfx/{slot}.ogg", ogg_bytes)
                sounds_json[spec["java_sound"]] = {
                    "replace": True,
                    "sounds": [{"name": f"aux_sfx/{slot}", "stream": False}],
                }
                sounds_json[f"aux.sfx.{slot}"] = {
                    "sounds": [{"name": f"aux_sfx/{slot}", "stream": False}],
                }
                lang_json[f"aux.sfx.{slot}.name"] = f"Creator - {clean_title}"
                cmd_lines.append(f"- {spec['label']} ({clean_title}): {spec['java_cmd']}")

            zf.writestr("pack.mcmeta", json.dumps(pack_mcmeta, indent=2) + "\n")
            zf.writestr("pack.png", build_astra_gradient_png(256, 256))
            zf.writestr("assets/minecraft/sounds.json", json.dumps(sounds_json, indent=2) + "\n")
            zf.writestr("assets/minecraft/lang/en_us.json", json.dumps(lang_json, indent=2) + "\n")
            how_to = (
                "HOW TO USE YOUR MYCRAFT 3-SFX PACK (JAVA EDITION)\n"
                "===================================================\n\n"
                "1. Open Minecraft Java Edition (1.21+).\n"
                "2. Go to Options -> Resource Packs -> Open Pack Folder.\n"
                "3. Drag this .zip file into the folder and activate it.\n"
                "4. Test your sounds in chat:\n"
                + "\n".join(cmd_lines)
                + "\n\nMade with Creator's AUX Creator Studio!\n"
            )
            zf.writestr("HOW-TO-USE-SFX-IN-MYCRAFT.txt", how_to)

        return 200, buf.getvalue(), "mycraft-sfx-pack.zip", ""

    def build_sfx_pack_mcpack(self, slot_map: Dict[str, str]) -> Tuple[int, Optional[bytes], str, str]:
        """Build a valid flat-root Bedrock Edition 3-SFX .mcpack with stream:false."""
        code, items, err = self._resolve_sfx_slot_items(slot_map)
        if code != 200 or not items:
            return code, None, "", err

        seed_key = "|".join(f"{slot}:{str(row['id'])}" for slot, row, _ in items)
        header_uuid = str(uuid.uuid5(SFX_UUID_NS, f"{seed_key}:header"))
        module_uuid = str(uuid.uuid5(SFX_UUID_NS, f"{seed_key}:module"))

        manifest = {
            "format_version": 2,
            "header": {
                "name": "Creator AUX Custom SFX Pack",
                "description": "Custom Level Up, Boss Entrance, and Victory Fanfare SFX for Bedrock.",
                "uuid": header_uuid,
                "version": [1, 0, 0],
                "min_engine_version": [1, 20, 0],
            },
            "modules": [
                {
                    "type": "resources",
                    "uuid": module_uuid,
                    "version": [1, 0, 0],
                }
            ],
        }
        sound_defs: Dict[str, Any] = {}
        lang_lines: List[str] = []
        cmd_lines: List[str] = []

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for slot, row, ogg_bytes in items:
                spec = SFX_SLOT_MAP[slot]
                clean_title = clean_mc_text(str(row["title"]), max_len=64)
                zf.writestr(f"sounds/aux_sfx/{slot}.ogg", ogg_bytes)
                sound_defs[spec["bedrock_sound"]] = {
                    "category": spec["bedrock_category"],
                    "sounds": [
                        {
                            "name": f"sounds/aux_sfx/{slot}",
                            "stream": False,
                        }
                    ],
                }
                lang_lines.append(f"aux.sfx.{slot}.name=Creator - {clean_title}")
                cmd_lines.append(f"- {spec['label']} ({clean_title}): {spec['bedrock_cmd']}")

            zf.writestr("manifest.json", json.dumps(manifest, indent=2) + "\n")
            zf.writestr("pack_icon.png", build_astra_gradient_png(256, 256))
            zf.writestr(
                "sounds/sound_definitions.json",
                json.dumps({"format_version": "1.14.0", "sound_definitions": sound_defs}, indent=2) + "\n",
            )
            zf.writestr("texts/languages.json", json.dumps(["en_US"], indent=2) + "\n")
            zf.writestr("texts/en_US.lang", "\n".join(lang_lines) + "\n")
            how_to = (
                "HOW TO USE YOUR MYCRAFT 3-SFX PACK (IPAD / BEDROCK)\n"
                "=====================================================\n\n"
                "1. Tap the downloaded .mcpack file and open in Minecraft.\n"
                "2. Activate it in Settings -> Global Resources -> My Packs.\n"
                "3. Test your sounds in chat:\n"
                + "\n".join(cmd_lines)
                + "\n\nMade with Creator's AUX Creator Studio!\n"
            )
            zf.writestr("HOW-TO-USE-SFX-ON-IPAD-BEDROCK.txt", how_to)

        return 200, buf.getvalue(), "mycraft-sfx-pack.mcpack", ""

    def _resolve_album_tracks(self, tracks_param: str) -> Tuple[int, Optional[List[Tuple[str, Any, bytes]]], str, str]:
        code, pairs, err_code, err_msg = parse_album_tracks_param(tracks_param)
        if code != 200 or not pairs:
            return code, None, err_code, err_msg
        resolved: List[Tuple[str, Any, bytes]] = []
        total_bytes = 0
        for item_id, slot in pairs:
            row = self.get_item_row(item_id)
            if not row:
                return 404, None, "not_found", f"Vault item not found for disc '{slot}'."
            rc, ogg_bytes, rerr = self._read_ogg_bytes(row)
            if rc != 200 or ogg_bytes is None:
                return rc, None, "ogg_failed", rerr
            total_bytes += len(ogg_bytes)
            if total_bytes > MAX_ALBUM_PACK_BYTES:
                return 413, None, "album_too_large", "Album pack exceeds 64 MiB safety limit."
            resolved.append((slot, row, ogg_bytes))
        return 200, resolved, "", ""

    def build_album_pack_zip(
        self,
        tracks_param: str,
        title: Optional[str] = None,
        icon_id: Optional[str] = None,
    ) -> Tuple[int, Optional[bytes], str, str, str]:
        """R4-D: Build one Java Edition 1.21+ Multi-Song Soundtrack Album ZIP (2..12 unique disc slots)."""
        ic, custom_icon, ic_err, ic_msg = self.resolve_custom_pack_icon(icon_id)
        if ic != 200:
            return ic, None, "", ic_err, ic_msg
        code, items, err_code, err_msg = self._resolve_album_tracks(tracks_param)
        if code != 200 or not items:
            return code, None, "", err_code, err_msg

        album_title = clean_mc_text(title or "Creator Soundtrack Album", max_len=48)
        album_slug = sanitize_filename_stem(album_title, "creator_album")
        pack_mcmeta = {
            "pack": {
                "pack_format": 34,
                "supported_formats": {"min_inclusive": 34, "max_inclusive": 64},
                "description": f"Creator AUX Album ({len(items)} discs): {album_title}",
            }
        }
        sounds_json: Dict[str, Any] = {}
        lang_json: Dict[str, str] = {}
        track_lines: List[str] = []

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for slot, row, ogg_bytes in items:
                spec = DISC_SLOT_MAP[slot]
                clean_title = clean_mc_text(str(row["title"]), max_len=64)
                slug = sanitize_filename_stem(clean_title, "track")
                rec_key = f"{slot}_{slug}"
                zf.writestr(f"assets/minecraft/sounds/records/{rec_key}.ogg", ogg_bytes)
                sounds_json[spec["java_sound"]] = {
                    "replace": True,
                    "sounds": [{"name": f"records/{rec_key}", "stream": True}],
                }
                sounds_json[f"aux.{rec_key}"] = {
                    "sounds": [{"name": f"records/{rec_key}", "stream": True}],
                }
                lang_json[spec["java_lang"]] = f"Creator - {clean_title}"
                track_lines.append(f"- Disc '{slot}' ({spec['label']}): {clean_title}")

            zf.writestr("pack.mcmeta", json.dumps(pack_mcmeta, indent=2) + "\n")
            zf.writestr("pack.png", custom_icon if custom_icon is not None else build_astra_gradient_png(256, 256))
            zf.writestr("assets/minecraft/sounds.json", json.dumps(sounds_json, indent=2) + "\n")
            zf.writestr("assets/minecraft/lang/en_us.json", json.dumps(lang_json, indent=2) + "\n")
            how_to = (
                f"HOW TO USE YOUR MYCRAFT SOUNDTRACK ALBUM (JAVA EDITION)\n"
                f"===========================================================\n\n"
                f"Album: {album_title} ({len(items)} custom music discs)\n\n"
                + "\n".join(track_lines)
                + "\n\n1. Open Minecraft Java Edition (1.21+).\n"
                "2. Options -> Resource Packs -> Open Pack Folder.\n"
                "3. Drop this .zip file in and activate it.\n"
                "4. Play any disc listed above in a Jukebox!\n\n"
                "Made with Creator's AUX Creator Studio!\n"
            )
            zf.writestr("HOW-TO-USE-ALBUM-IN-MYCRAFT.txt", how_to)

        award_milestone(self.db, "album_producer", ref_id=str(items[0][1]["id"]), ref_kind="vault", ref_title=album_title)
        return 200, buf.getvalue(), f"mycraft-album-{album_slug}.zip", "", ""

    def _build_album_pack_mcpack_from_items(
        self,
        items: List[Tuple[str, Any, bytes]],
        title: Optional[str] = None,
        custom_icon: Optional[bytes] = None,
    ) -> Tuple[bytes, str, Dict[str, Dict[str, str]]]:
        album_title = clean_mc_text(title or "Creator Soundtrack Album", max_len=48)
        album_slug = sanitize_filename_stem(album_title, "creator_album")
        sorted_seed = "|".join(f"{str(row['id'])}:{slot}" for slot, row, _ in sorted(items, key=lambda t: (str(t[1]["id"]), t[0])))
        header_uuid = str(uuid.uuid5(ALBUM_UUID_NS, f"{sorted_seed}:header"))
        module_uuid = str(uuid.uuid5(ALBUM_UUID_NS, f"{sorted_seed}:module"))

        manifest = {
            "format_version": 2,
            "header": {
                "name": f"AUX Album: {album_title[:36]}",
                "description": f"Creator {len(items)}-disc custom soundtrack album for Minecraft Bedrock.",
                "uuid": header_uuid,
                "version": [1, 0, 0],
                "min_engine_version": [1, 20, 0],
            },
            "modules": [
                {
                    "type": "resources",
                    "uuid": module_uuid,
                    "version": [1, 0, 0],
                }
            ],
        }
        sound_defs: Dict[str, Any] = {}
        lang_lines: List[str] = []
        track_lines: List[str] = []
        track_meta_by_slot: Dict[str, Dict[str, str]] = {}

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for slot, row, ogg_bytes in items:
                spec = DISC_SLOT_MAP[slot]
                clean_title = clean_mc_text(str(row["title"]), max_len=64)
                slug = sanitize_filename_stem(clean_title, "track")
                rec_key = f"{slot}_{slug}"
                zf.writestr(f"sounds/music/{rec_key}.ogg", ogg_bytes)
                sound_defs[spec["bedrock_sound"]] = {
                    "category": "record",
                    "sounds": [
                        {
                            "name": f"sounds/music/{rec_key}",
                            "stream": True,
                            "load_on_low_memory": True,
                        }
                    ],
                }
                lang_lines.append(f"{spec['bedrock_lang']}=Creator - {clean_title}")
                track_lines.append(f"- Disc '{slot}' ({spec['label']}): {clean_title}")
                item_id = str(row["id"])
                track_meta_by_slot[slot] = {
                    "item_id": item_id,
                    "title": clean_title,
                    "label": spec["label"],
                    "audition_url": f"/api/aux/vault/{item_id}/audition-cue?format=bedrock&disc={slot}",
                }

            zf.writestr("manifest.json", json.dumps(manifest, indent=2) + "\n")
            zf.writestr("pack_icon.png", custom_icon if custom_icon is not None else build_astra_gradient_png(256, 256))
            zf.writestr(
                "sounds/sound_definitions.json",
                json.dumps({"format_version": "1.14.0", "sound_definitions": sound_defs}, indent=2) + "\n",
            )
            zf.writestr("texts/languages.json", json.dumps(["en_US"], indent=2) + "\n")
            zf.writestr("texts/en_US.lang", "\n".join(lang_lines) + "\n")
            how_to = (
                f"HOW TO USE YOUR MYCRAFT SOUNDTRACK ALBUM (IPAD / BEDROCK)\n"
                f"=============================================================\n\n"
                f"Album: {album_title} ({len(items)} custom music discs)\n\n"
                + "\n".join(track_lines)
                + "\n\n1. Tap this .mcpack file and choose Open in Minecraft.\n"
                "2. Activate it in Settings -> Global Resources -> My Packs.\n"
                "3. Put any disc listed above into a Jukebox!\n\n"
                "Made with Creator's AUX Creator Studio!\n"
            )
            zf.writestr("HOW-TO-USE-ALBUM-ON-IPAD-BEDROCK.txt", how_to)

        return buf.getvalue(), f"mycraft-album-{album_slug}.mcpack", track_meta_by_slot

    def build_album_pack_mcpack(
        self,
        tracks_param: str,
        title: Optional[str] = None,
        icon_id: Optional[str] = None,
    ) -> Tuple[int, Optional[bytes], str, str, str]:
        """R4-D: Build one Bedrock Edition flat-root Multi-Song Soundtrack Album .mcpack (2..12 unique disc slots)."""
        ic, custom_icon, ic_err, ic_msg = self.resolve_custom_pack_icon(icon_id)
        if ic != 200:
            return ic, None, "", ic_err, ic_msg
        code, items, err_code, err_msg = self._resolve_album_tracks(tracks_param)
        if code != 200 or not items:
            return code, None, "", err_code, err_msg
        pack_bytes, filename, _ = self._build_album_pack_mcpack_from_items(items, title=title, custom_icon=custom_icon)
        award_milestone(self.db, "album_producer", ref_id=str(items[0][1]["id"]), ref_kind="vault", ref_title=title or "Creator Soundtrack Album")
        return 200, pack_bytes, filename, "", ""

    def inspect_album_pack(self, tracks_param: str, title: Optional[str] = None) -> Tuple[int, Dict[str, Any]]:
        """R6-F: Build the real Bedrock album .mcpack and inspect every manifest entry and OGG header."""
        code, items, err_code, err_msg = self._resolve_album_tracks(tracks_param)
        if code != 200 or not items:
            return code, {
                "ok": False,
                "error": err_code or "album_inspect_failed",
                "message": err_msg,
                "allowed_discs": list(DISC_SLOT_ORDER),
            }
        pack_bytes, filename, track_meta = self._build_album_pack_mcpack_from_items(items, title=title)
        icode, report = inspect_bedrock_album_mcpack(pack_bytes, track_meta_by_slot=track_meta)
        if icode == 200:
            report["filename"] = filename
        return icode, report

    def create_overlay_thumbnail(self, cover_id: str, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        """R4-E: Validate & sanitize a Canvas-2D 1280x720 PNG text overlay, saving a NEW Vault item inheriting cover.expires_at."""
        cover_row = self.get_item_row(cover_id)
        if not cover_row:
            return 404, {"ok": False, "error": "not_found", "message": "Base thumbnail not found in My Vault."}
        if str(cover_row["category"]) != "thumbnail":
            return 400, {"ok": False, "error": "thumbnail_required", "message": "Text stamps can only be applied to thumbnail items."}

        overlay_text = " ".join(str(body.get("overlay_text") or "").strip().split())
        if not overlay_text or len(overlay_text) > 120:
            return 400, {"ok": False, "error": "invalid_overlay_text", "message": "Hook text must be 1 to 120 characters."}
        safety = check_kid_safe(overlay_text)
        if not safety.allowed:
            return 400, {"ok": False, "blocked": True, "error": safety.category, "message": safety.friendly_message}

        raw_title = " ".join(str(body.get("title") or "").strip().split())[:100]
        if raw_title:
            tsafe = check_kid_safe(raw_title)
            if not tsafe.allowed:
                return 400, {"ok": False, "blocked": True, "error": tsafe.category, "message": tsafe.friendly_message}
            new_title = raw_title
        else:
            new_title = f"{str(cover_row['title'])[:64]} - {overlay_text[:32]}"

        raw_b64 = str(body.get("png_base64") or "").strip()
        if raw_b64.startswith("data:image/png;base64,"):
            raw_b64 = raw_b64[len("data:image/png;base64,") :].strip()
        if not raw_b64:
            return 400, {"ok": False, "error": "png_required", "message": "Rendered PNG data is required."}
        if len(raw_b64) > int(MAX_OVERLAY_PNG_BYTES * 1.4) + 64:
            return 413, {"ok": False, "error": "png_too_large", "message": "Thumbnail PNG exceeds 4 MiB limit."}
        try:
            decoded = base64.b64decode(raw_b64, validate=True)
        except Exception:
            return 400, {"ok": False, "error": "invalid_base64", "message": "Could not decode PNG image data."}

        sc, clean_png, serr = sanitize_1280x720_png(decoded)
        if sc != 200 or clean_png is None:
            return sc, {"ok": False, "error": "invalid_png", "message": serr}

        # TOCTOU recheck base cover still exists and is unexpired
        fresh_cover = self.get_item_row(cover_id)
        if not fresh_cover:
            return 404, {"ok": False, "error": "source_expired", "message": "Base thumbnail expired before stamp finished."}

        new_id, new_dir = self.create_item_dir()
        png_path = new_dir / "thumb.png"
        tmp_path = new_dir / f"tmp_overlay_{uuid.uuid4().hex[:8]}.png"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(str(tmp_path), flags, 0o600)
            try:
                with os.fdopen(fd, "wb") as fp:
                    fp.write(clean_png)
                    fp.flush()
                    os.fsync(fp.fileno())
            except Exception:
                try:
                    os.close(fd)
                except OSError:
                    pass
                raise
            os.replace(str(tmp_path), str(png_path))
        except Exception:
            try:
                if tmp_path.exists() or tmp_path.is_symlink():
                    tmp_path.unlink()
            except OSError:
                pass
            try:
                if not any(new_dir.iterdir()):
                    new_dir.rmdir()
            except OSError:
                pass
            return 500, {"ok": False, "error": "write_failed", "message": "Could not save stamped thumbnail cleanly."}

        new_item = self.register_item(
            item_id=new_id,
            kind="thumbnail",
            title=new_title,
            prompt=str(fresh_cover["prompt"]),
            sounds_like=str(fresh_cover["sounds_like"]),
            about=f"Stamped thumbnail: {overlay_text}",
            duration_secs=0.0,
            formats=["png"],
            project_id=fresh_cover["project_id"],
            expires_at=int(fresh_cover["expires_at"]),
        )
        award_milestone(self.db, "thumb_stamper", ref_id=new_id, ref_kind="vault", ref_title=new_title)
        return 201, {"ok": True, "item": new_item}

    def create_pack_icon(self, source_id: str, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        """R10-D: Validate & sanitize a Canvas-2D 256x256 PNG square pack icon, saving strictly under category='pack_icon'."""
        src_row = self.get_item_row(source_id)
        if not src_row:
            return 404, {"ok": False, "error": "not_found", "message": "Source cover image not found in My Vault."}
        if str(src_row["category"]) not in NON_AUDIO_CATEGORIES:
            return 400, {"ok": False, "error": "image_required", "message": "Pack icons can only be cropped from cover images."}

        raw_title = str(body.get("title") or "").replace("\u2014", " - ").replace("\u2013", "-")
        raw_title = " ".join(raw_title.replace("\r", " ").replace("\n", " ").replace("\x00", "").split())[:100]
        if raw_title:
            tsafe = check_kid_safe(raw_title)
            if not tsafe.allowed:
                return 400, {"ok": False, "blocked": True, "error": tsafe.category, "message": tsafe.friendly_message}
            new_title = raw_title
        else:
            base_t = str(src_row["title"] or "Pack").replace("\u2014", " - ").replace("\u2013", "-")[:68]
            new_title = f"{base_t} (256x256 Icon)"

        raw_b64 = str(body.get("png_data_url") or body.get("png_base64") or "").strip()
        if raw_b64.startswith("data:image/png;base64,"):
            raw_b64 = raw_b64[len("data:image/png;base64,") :].strip()
        if not raw_b64:
            return 400, {"ok": False, "error": "png_required", "message": "Cropped 256x256 PNG data is required."}
        if len(raw_b64) > int(MAX_PACK_ICON_PNG_BYTES * 1.4) + 64:
            return 413, {"ok": False, "error": "png_too_large", "message": "Pack icon PNG exceeds 1 MiB limit."}
        try:
            decoded = base64.b64decode(raw_b64, validate=True)
        except Exception:
            return 400, {"ok": False, "error": "invalid_base64", "message": "Could not decode pack icon PNG data."}

        sc, clean_png, serr = sanitize_exact_dims_png(decoded, 256, 256, max_bytes=MAX_PACK_ICON_PNG_BYTES)
        if sc != 200 or clean_png is None:
            return sc, {"ok": False, "error": "invalid_png", "message": serr}

        # TOCTOU recheck source image still exists & is unexpired
        fresh_src = self.get_item_row(source_id)
        if not fresh_src:
            return 404, {"ok": False, "error": "source_expired", "message": "Source image expired before pack icon finished."}

        new_id, new_dir = self.create_item_dir()
        png_path = new_dir / "thumb.png"
        tmp_path = new_dir / f"tmp_icon_{uuid.uuid4().hex[:8]}.png"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(str(tmp_path), flags, 0o600)
            try:
                with os.fdopen(fd, "wb") as fp:
                    fp.write(clean_png)
                    fp.flush()
                    os.fsync(fp.fileno())
            except Exception:
                try:
                    os.close(fd)
                except OSError:
                    pass
                raise
            os.replace(str(tmp_path), str(png_path))
        except Exception:
            try:
                if tmp_path.exists() or tmp_path.is_symlink():
                    tmp_path.unlink()
            except OSError:
                pass
            try:
                if not any(new_dir.iterdir()):
                    new_dir.rmdir()
            except OSError:
                pass
            return 500, {"ok": False, "error": "write_failed", "message": "Could not save pack icon cleanly."}

        new_item = self.register_item(
            item_id=new_id,
            kind="pack_icon",
            title=new_title,
            prompt=str(fresh_src["prompt"]),
            sounds_like=str(fresh_src["sounds_like"]),
            about="Minecraft 256x256 square pack icon",
            duration_secs=0.0,
            formats=["png"],
            project_id=fresh_src["project_id"],
            expires_at=int(fresh_src["expires_at"]),
        )
        return 201, {"ok": True, "item": new_item}


MAX_AUDITION_UNCOMPRESSED_BYTES = 16 * 1024 * 1024
MAX_ALBUM_PACK_BYTES = 64 * 1024 * 1024
MAX_OVERLAY_PNG_BYTES = 4 * 1024 * 1024
MAX_PACK_ICON_PNG_BYTES = 1 * 1024 * 1024
ALLOWED_ARCHIVE_EXTS = frozenset({".json", ".mcmeta", ".lang", ".ogg", ".png", ".txt"})
ALLOWED_PNG_CHUNKS = frozenset({b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND"})
ALBUM_UUID_NS = uuid.UUID("c1b9e6d2-77f4-4c58-9e1a-229f48a10c55")


def _bounded_zip_read(zf: zipfile.ZipFile, info: zipfile.ZipInfo, max_bytes: int) -> Optional[bytes]:
    """Stream-read a ZIP entry with a strict hard cap (max_bytes + 1) defeating spoofed header sizes."""
    with zf.open(info, "r") as fp:
        data = fp.read(max_bytes + 1)
    if len(data) > max_bytes:
        return None
    return data


def extract_cue_ogg_from_archive(
    archive_bytes: bytes,
    *,
    fmt: str,
    cue_key: str,
    max_uncompressed_bytes: int = MAX_AUDITION_UNCOMPRESSED_BYTES,
) -> Tuple[int, Optional[bytes], str, str]:
    """Safely parse a finished Java .zip or Bedrock .mcpack archive and extract the exact mapped OGG bytes.

    R4-SEC: rejects duplicate ZIP member names and stream-reads every member with bounded read(cap + 1).
    """
    if fmt not in ("java", "bedrock"):
        return 400, None, "", "Format must be java or bedrock."
    try:
        zf = zipfile.ZipFile(io.BytesIO(archive_bytes), "r")
    except (zipfile.BadZipFile, OSError):
        return 400, None, "", "Invalid archive bytes."

    with zf:
        infolist = zf.infolist()
        total_declared = 0
        entries_by_name: Dict[str, zipfile.ZipInfo] = {}
        for info in infolist:
            name = info.filename
            if not name or name.startswith("/") or name.startswith("\\") or "\x00" in name:
                return 400, None, "", "Unsafe archive entry path."
            parts = name.replace("\\", "/").split("/")
            if any(p in ("", ".", "..") for p in parts):
                return 400, None, "", "Archive path traversal rejected."
            if name in entries_by_name:
                return 400, None, "", "Duplicate archive entry rejected."
            if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                return 400, None, "", "Archive symlink entry rejected."
            ext = Path(name).suffix.lower()
            if ext not in ALLOWED_ARCHIVE_EXTS:
                return 400, None, "", f"Unexpected archive entry extension: {ext or 'none'}"
            total_declared += max(0, int(info.file_size))
            if total_declared > max_uncompressed_bytes:
                return 413, None, "", "Archive exceeds 16 MiB uncompressed safety limit."
            entries_by_name[name] = info

        if len(entries_by_name) != len(infolist):
            return 400, None, "", "Duplicate archive entry rejected."

        bytes_read_total = 0

        def _read_bounded_member(entry_name: str, local_cap: int) -> Tuple[int, Optional[bytes], str]:
            nonlocal bytes_read_total
            remaining = max_uncompressed_bytes - bytes_read_total
            eff_cap = min(local_cap, remaining)
            if eff_cap < 0:
                return 413, None, "Archive exceeds uncompressed safety limit."
            raw = _bounded_zip_read(zf, entries_by_name[entry_name], eff_cap)
            if raw is None:
                return 413, None, "Archive member exceeds uncompressed safety limit."
            bytes_read_total += len(raw)
            return 200, raw, ""

        try:
            if fmt == "java":
                if "assets/minecraft/sounds.json" not in entries_by_name:
                    return 400, None, "", "Java pack missing assets/minecraft/sounds.json."
                rc, raw_sounds, err = _read_bounded_member("assets/minecraft/sounds.json", 512 * 1024)
                if rc != 200 or raw_sounds is None:
                    return rc, None, "", err
                sounds_doc = json.loads(raw_sounds.decode("utf-8"))
                event = sounds_doc.get(cue_key)
                if not isinstance(event, dict) or not isinstance(event.get("sounds"), list) or not event["sounds"]:
                    return 404, None, "", f"Cue key {cue_key} not found in sounds.json."
                first = event["sounds"][0]
                sound_name = str(first.get("name") if isinstance(first, dict) else first).strip()
                if not sound_name or ".." in sound_name or sound_name.startswith("/"):
                    return 400, None, "", "Invalid sound name in sounds.json."
                archive_entry = f"assets/minecraft/sounds/{sound_name}.ogg"
            else:
                if "manifest.json" not in entries_by_name or "sounds/sound_definitions.json" not in entries_by_name:
                    return 400, None, "", "Bedrock pack missing manifest.json or sound_definitions.json."
                rc_m, raw_man, err_m = _read_bounded_member("manifest.json", 256 * 1024)
                if rc_m != 200 or raw_man is None:
                    return rc_m, None, "", err_m
                manifest = json.loads(raw_man.decode("utf-8"))
                if manifest.get("format_version") != 2:
                    return 400, None, "", "Bedrock manifest format_version must be 2."
                rc_s, raw_sdefs, err_s = _read_bounded_member("sounds/sound_definitions.json", 512 * 1024)
                if rc_s != 200 or raw_sdefs is None:
                    return rc_s, None, "", err_s
                sdefs_doc = json.loads(raw_sdefs.decode("utf-8"))
                sdefs = sdefs_doc.get("sound_definitions") or {}
                event = sdefs.get(cue_key)
                if not isinstance(event, dict) or not isinstance(event.get("sounds"), list) or not event["sounds"]:
                    return 404, None, "", f"Cue key {cue_key} not found in sound_definitions.json."
                first = event["sounds"][0]
                sound_name = str(first.get("name") if isinstance(first, dict) else first).strip()
                if not sound_name or ".." in sound_name or sound_name.startswith("/") or sound_name.endswith(".ogg"):
                    return 400, None, "", "Invalid sound name in sound_definitions.json."
                archive_entry = f"{sound_name}.ogg"
        except (ValueError, UnicodeDecodeError, KeyError):
            return 400, None, "", "Malformed pack manifest JSON."

        if archive_entry not in entries_by_name:
            return 404, None, "", f"Mapped audio entry missing from archive: {archive_entry}"

        rc_o, ogg_bytes, err_o = _read_bounded_member(archive_entry, max_uncompressed_bytes)
        if rc_o != 200 or ogg_bytes is None:
            return rc_o, None, "", err_o
        if not ogg_bytes.startswith(b"OggS"):
            return 400, None, "", "Extracted archive entry is not valid OggS audio."
        return 200, ogg_bytes, archive_entry, ""


def sanitize_exact_dims_png(
    raw_bytes: bytes,
    expected_width: int,
    expected_height: int,
    *,
    max_bytes: int = MAX_OVERLAY_PNG_BYTES,
) -> Tuple[int, Optional[bytes], str]:
    """Pure-stdlib PNG validator & ancillary chunk stripper enforcing exact (width, height) IHDR and valid CRCs."""
    if not raw_bytes or len(raw_bytes) > max_bytes:
        return (
            413 if raw_bytes and len(raw_bytes) > max_bytes else 400,
            None,
            f"PNG must be non-empty and at most {max_bytes // (1024 * 1024)} MiB.",
        )
    sig = b"\x89PNG\r\n\x1a\n"
    if not raw_bytes.startswith(sig):
        return 400, None, "Uploaded data is not a valid PNG image."

    pos = 8
    total = len(raw_bytes)
    out = bytearray(sig)
    seen_ihdr = False
    seen_idat = False
    seen_iend = False

    while pos < total:
        if pos + 12 > total:
            return 400, None, "Truncated PNG chunk header."
        length = struct.unpack(">I", raw_bytes[pos : pos + 4])[0]
        ctype = raw_bytes[pos + 4 : pos + 8]
        data_start = pos + 8
        data_end = data_start + length
        crc_end = data_end + 4
        if length > max_bytes or crc_end > total:
            return 400, None, "Malformed PNG chunk length."
        chunk_data = raw_bytes[data_start:data_end]
        expected_crc = struct.unpack(">I", raw_bytes[data_end:crc_end])[0]
        actual_crc = zlib.crc32(ctype + chunk_data) & 0xFFFFFFFF
        if actual_crc != expected_crc:
            return 400, None, "PNG chunk CRC verification failed."

        if not seen_ihdr:
            if ctype != b"IHDR" or length != 13:
                return 400, None, "PNG must begin with a valid 13-byte IHDR chunk."
            width, height, bit_depth, color_type, comp, filt, interlace = struct.unpack(">IIBBBBB", chunk_data)
            if width != expected_width or height != expected_height:
                return 400, None, f"PNG must be exactly {expected_width}x{expected_height} pixels."
            if bit_depth not in (1, 2, 4, 8, 16) or color_type not in (0, 2, 3, 4, 6) or comp != 0 or filt != 0 or interlace not in (0, 1):
                return 400, None, "Unsupported PNG IHDR parameters."
            seen_ihdr = True

        if ctype == b"IDAT":
            seen_idat = True
        if ctype == b"IEND":
            if length != 0:
                return 400, None, "PNG IEND chunk must be empty."
            seen_iend = True

        if ctype in ALLOWED_PNG_CHUNKS:
            out.extend(raw_bytes[pos:crc_end])

        pos = crc_end
        if seen_iend:
            if pos != total:
                return 400, None, "Trailing bytes after PNG IEND are not allowed."
            break

    if not (seen_ihdr and seen_idat and seen_iend):
        return 400, None, "PNG missing required IHDR, IDAT, or IEND chunks."
    return 200, bytes(out), ""


def sanitize_1280x720_png(raw_bytes: bytes) -> Tuple[int, Optional[bytes], str]:
    """Pure-stdlib PNG validator & ancillary chunk stripper enforcing exact 1280x720 IHDR and valid CRCs."""
    return sanitize_exact_dims_png(raw_bytes, 1280, 720, max_bytes=MAX_OVERLAY_PNG_BYTES)


def parse_album_tracks_param(raw: str) -> Tuple[int, Optional[List[Tuple[str, str]]], str, str]:
    """Parse 'id1:cat,id2:pigstep,...' enforcing 2..12 unique allowlisted disc slots."""
    cleaned = (raw or "").strip()
    if not cleaned:
        return 400, None, "tracks_required", "Pick 2 to 12 tracks with unique disc slots."
    pairs_raw = [p.strip() for p in cleaned.split(",") if p.strip()]
    if len(pairs_raw) < 2 or len(pairs_raw) > 12:
        return 400, None, "invalid_track_count", "An album pack needs between 2 and 12 tracks."
    seen_slots: set[str] = set()
    parsed: List[Tuple[str, str]] = []
    for entry in pairs_raw:
        if ":" not in entry:
            return 400, None, "invalid_track_format", "Each track must use item_id:disc_slot format."
        item_id, disc = entry.split(":", 1)
        item_id = item_id.strip()
        slot = validate_disc_slot(disc.strip())
        if not item_id or not _SAFE_ID_RE.fullmatch(item_id):
            return 400, None, "invalid_item_id", "Invalid vault item ID in album tracks."
        if slot is None or disc.strip() == "":
            return 400, None, "invalid_disc", "Invalid disc slot. Allowed: " + ", ".join(DISC_SLOT_ORDER)
        if slot in seen_slots:
            return 400, None, "duplicate_disc_slot", f"Disc slot '{slot}' was used more than once. Pick unique discs!"
        seen_slots.add(slot)
        parsed.append((item_id, slot))
    return 200, parsed, "", ""


MAX_MANIFEST_JSON_BYTES = 256 * 1024
_BEDROCK_SOUND_TO_SLOT: Dict[str, str] = {
    spec["bedrock_sound"]: slot for slot, spec in DISC_SLOT_MAP.items()
}


def inspect_bedrock_album_mcpack(
    archive_bytes: bytes,
    track_meta_by_slot: Optional[Dict[str, Dict[str, str]]] = None,
    *,
    max_uncompressed_bytes: int = MAX_ALBUM_PACK_BYTES,
) -> Tuple[int, Dict[str, Any]]:
    """R6-F: Safely inspect a real Bedrock .mcpack archive with duplicate rejection, <=256 KiB JSON caps, and OggS verification."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(archive_bytes), "r")
    except (zipfile.BadZipFile, OSError):
        return 400, {"ok": False, "error": "invalid_archive", "message": "Invalid album archive bytes."}

    with zf:
        infolist = zf.infolist()
        total_declared = 0
        entries_by_name: Dict[str, zipfile.ZipInfo] = {}
        for info in infolist:
            name = info.filename
            if not name or name.startswith("/") or name.startswith("\\") or "\x00" in name:
                return 400, {"ok": False, "error": "unsafe_archive_path", "message": "Unsafe archive entry path."}
            parts = name.replace("\\", "/").split("/")
            if any(p in ("", ".", "..") for p in parts):
                return 400, {"ok": False, "error": "archive_traversal", "message": "Archive path traversal rejected."}
            if name in entries_by_name:
                return 400, {"ok": False, "error": "duplicate_archive_entry", "message": "Duplicate archive entry rejected."}
            if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                return 400, {"ok": False, "error": "archive_symlink", "message": "Archive symlink entry rejected."}
            ext = Path(name).suffix.lower()
            if ext not in ALLOWED_ARCHIVE_EXTS:
                return 400, {"ok": False, "error": "unexpected_extension", "message": f"Unexpected archive entry extension: {ext or 'none'}"}
            total_declared += max(0, int(info.file_size))
            if total_declared > max_uncompressed_bytes:
                return 413, {"ok": False, "error": "album_too_large", "message": "Album archive exceeds 64 MiB uncompressed safety limit."}
            entries_by_name[name] = info

        if len(entries_by_name) != len(infolist):
            return 400, {"ok": False, "error": "duplicate_archive_entry", "message": "Duplicate archive entry rejected."}

        if "manifest.json" not in entries_by_name or "sounds/sound_definitions.json" not in entries_by_name:
            return 400, {"ok": False, "error": "missing_manifest", "message": "Bedrock pack missing manifest.json or sound_definitions.json."}

        raw_manifest = _bounded_zip_read(zf, entries_by_name["manifest.json"], MAX_MANIFEST_JSON_BYTES)
        if raw_manifest is None:
            return 413, {"ok": False, "error": "manifest_too_large", "message": "manifest.json exceeds 256 KiB safety limit."}
        raw_sdefs = _bounded_zip_read(zf, entries_by_name["sounds/sound_definitions.json"], MAX_MANIFEST_JSON_BYTES)
        if raw_sdefs is None:
            return 413, {"ok": False, "error": "sound_definitions_too_large", "message": "sound_definitions.json exceeds 256 KiB safety limit."}

        try:
            manifest = json.loads(raw_manifest.decode("utf-8"))
            sdefs_doc = json.loads(raw_sdefs.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return 400, {"ok": False, "error": "malformed_manifest", "message": "Malformed Bedrock pack manifest JSON."}

        if not isinstance(manifest, dict) or manifest.get("format_version") != 2:
            return 400, {"ok": False, "error": "invalid_format_version", "message": "Bedrock manifest format_version must be 2."}
        header = manifest.get("header") if isinstance(manifest.get("header"), dict) else {}
        pack_uuid = str(header.get("uuid") or "")
        pack_name = str(header.get("name") or "")
        sdefs = sdefs_doc.get("sound_definitions") if isinstance(sdefs_doc, dict) else None
        if not isinstance(sdefs, dict) or not sdefs:
            return 400, {"ok": False, "error": "empty_sound_definitions", "message": "sound_definitions.json has no cue mappings."}

        bytes_read_total = len(raw_manifest) + len(raw_sdefs)
        meta_map = track_meta_by_slot or {}
        inspected_entries: List[Dict[str, Any]] = []

        for cue_key, event in sdefs.items():
            if not isinstance(event, dict) or not isinstance(event.get("sounds"), list) or not event["sounds"]:
                return 400, {"ok": False, "error": "invalid_cue_entry", "message": f"Invalid cue definition for {cue_key}."}
            first = event["sounds"][0]
            sound_name = str(first.get("name") if isinstance(first, dict) else first).strip()
            if not sound_name or ".." in sound_name or sound_name.startswith("/") or "\\" in sound_name or "\x00" in sound_name or sound_name.endswith(".ogg"):
                return 400, {"ok": False, "error": "invalid_sound_name", "message": f"Unsafe sound path in sound_definitions.json for {cue_key}."}
            archive_entry = f"{sound_name}.ogg"
            if archive_entry not in entries_by_name:
                return 404, {"ok": False, "error": "missing_ogg_entry", "message": f"Mapped audio entry missing from archive: {archive_entry}"}

            ogg_info = entries_by_name[archive_entry]
            magic_prefix = bytearray()
            ogg_actual_bytes = 0
            with zf.open(ogg_info, "r") as fp:
                while True:
                    chunk = fp.read(65536)
                    if not chunk:
                        break
                    if len(magic_prefix) < 4:
                        magic_prefix.extend(chunk[: 4 - len(magic_prefix)])
                    ogg_actual_bytes += len(chunk)
                    bytes_read_total += len(chunk)
                    if bytes_read_total > max_uncompressed_bytes:
                        return 413, {"ok": False, "error": "album_too_large", "message": "Album audio exceeds 64 MiB uncompressed safety limit."}

            valid_ogg = bytes(magic_prefix) == b"OggS" and ogg_actual_bytes >= 27
            slot = _BEDROCK_SOUND_TO_SLOT.get(str(cue_key), str(cue_key).replace("record.", ""))
            spec = DISC_SLOT_MAP.get(slot, {})
            tmeta = meta_map.get(slot, {})
            item_id = str(tmeta.get("item_id") or "")
            audition_url = str(tmeta.get("audition_url") or (f"/api/aux/vault/{item_id}/audition-cue?format=bedrock&disc={slot}" if item_id else ""))
            inspected_entries.append(
                {
                    "slot": slot,
                    "label": str(tmeta.get("label") or spec.get("label") or slot),
                    "cue_key": str(cue_key),
                    "archive_entry": archive_entry,
                    "ogg_bytes": ogg_actual_bytes,
                    "valid_ogg": valid_ogg,
                    "title": str(tmeta.get("title") or slot),
                    "item_id": item_id,
                    "audition_url": audition_url,
                }
            )

        return 200, {
            "ok": True,
            "pack_uuid": pack_uuid,
            "pack_name": pack_name,
            "format_version": 2,
            "track_count": len(inspected_entries),
            "pack_bytes": len(archive_bytes),
            "all_valid": bool(inspected_entries) and all(e["valid_ogg"] for e in inspected_entries),
            "entries": inspected_entries,
        }
