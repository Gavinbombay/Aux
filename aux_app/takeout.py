"""R19-C Kid-Safe Takeout ZIP Builder (0600 temp file, O_NOFOLLOW, 64 MiB/file & 128 MiB total caps)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
import zipfile

from .config import AuxConfig
from .db import AuxDB, utc_now_iso
from .milestones import list_milestones
from .vault import (
    FILENAME_BY_FORMAT,
    MediaVault,
    open_regular_nofollow,
    sanitize_filename_stem,
)
from .world_journal import WorldJournal
from .youtube import YouTubeManager

MAX_TAKEOUT_FILE_BYTES = 64 * 1024 * 1024
MAX_TAKEOUT_TOTAL_BYTES = 128 * 1024 * 1024
TAKEOUT_CHUNK_BYTES = 262144
TAKEOUT_FILENAME = "aux-my-stuff-takeout.zip"

_STORED_EXTS = frozenset({".mp3", ".mp4", ".png", ".ogg", ".wav", ".zip"})
_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
_LAN_IP_RE = re.compile(
    r"\b(?:10(?:\.\d{1,3}){3}|127(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2})\b"
)
_MAC_RE = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")
_UNIX_PATH_RE = re.compile(r"(?<!\w)/(?:srv|var|etc|home|Users|tmp|opt|root|proc|sys)(?:/[^\s,;)\]]*)*")


def _scrub_manifest_text(raw: str, max_len: int = 120) -> str:
    s = (raw or "").replace("\u2014", " - ").replace("\u2013", "-")
    s = s.replace("\r", " ").replace("\n", " ").replace("\x00", "")
    s = _LAN_IP_RE.sub("", s)
    s = _MAC_RE.sub("", s)
    s = _UNIX_PATH_RE.sub("", s)
    s = " ".join(s.split())
    return s[:max_len]


def _alloc_unique_arcname(used: set[str], folder: str, stem: str, ext: str) -> str:
    clean_folder = "/".join(
        sanitize_filename_stem(seg, "item")
        for seg in folder.strip("/").split("/")
        if seg and seg not in (".", "..")
    )
    clean_stem = sanitize_filename_stem(stem, "file")
    clean_ext = re.sub(r"[^a-z0-9]+", "", (ext or "").lower().lstrip(".")) or "bin"
    prefix = f"{clean_folder}/" if clean_folder else ""
    cand = f"{prefix}{clean_stem}.{clean_ext}"
    idx = 2
    while cand in used:
        cand = f"{prefix}{clean_stem}_{idx}.{clean_ext}"
        idx += 1
    used.add(cand)
    return cand


class TakeoutBuilder:
    """Builds Creator's kid-safe Takeout ZIP strictly to a 0600 temp file under Semaphore(1)."""

    def __init__(
        self,
        db: AuxDB,
        cfg: AuxConfig,
        vault: MediaVault,
        youtube: YouTubeManager,
        world_journal: WorldJournal,
    ):
        self.db = db
        self.cfg = cfg
        self.vault = vault
        self.youtube = youtube
        self.world_journal = world_journal
        self._takeout_sem = threading.Semaphore(1)

    def _detect_skip_reason_when_unopened(self, rel_dir: str, filename: str) -> str:
        """Distinguish symlink_rejected vs missing_file without following symlinks."""
        if not _SAFE_SEGMENT_RE.fullmatch(rel_dir or "") or not filename or "/" in filename or "\\" in filename or ".." in filename:
            return "unsafe_path"
        item_dir = self.vault.media_dir / rel_dir
        try:
            if item_dir.is_symlink():
                return "symlink_rejected"
            cand = item_dir / filename
            if cand.is_symlink():
                return "symlink_rejected"
            if not cand.exists():
                return "missing_file"
            st = os.lstat(str(cand))
            if not stat.S_ISREG(st.st_mode):
                return "non_regular_file"
        except OSError:
            return "unreadable_file"
        return "path_rejected"

    def build_takeout_file(
        self,
        *,
        max_file_bytes: int = MAX_TAKEOUT_FILE_BYTES,
        max_total_bytes: int = MAX_TAKEOUT_TOTAL_BYTES,
        now_ts: Optional[int] = None,
    ) -> Tuple[int, Optional[Path], str, str, str, Dict[str, Any]]:
        """Build takeout archive to a 0600 temp file. Caller streams and unlinks the returned Path."""
        if not self._takeout_sem.acquire(blocking=False):
            return (
                429,
                None,
                "",
                "takeout_busy",
                "A takeout archive is already being built. Try again in a moment.",
                {},
            )

        tmp_path: Optional[Path] = None
        try:
            ts = int(now_ts if now_ts is not None else time.time())
            tmp_dir = self.vault.media_dir.parent / "tmp"
            tmp_dir.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(tmp_dir, 0o700)
            except OSError:
                pass

            tfd, tname = tempfile.mkstemp(prefix="aux_takeout_", suffix=".zip", dir=str(tmp_dir))
            os.close(tfd)
            tmp_path = Path(tname)
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass

            used_names: set[str] = set()
            member_sha256: Dict[str, str] = {}
            total_written = 0
            exported_files = 0
            skipped_files = 0
            manifest_entries: List[str] = []
            vault_index_items: List[Dict[str, Any]] = []

            # Collect non-secret structured exports (strictly excluding sessions/challenges/auth/pins/secrets!)
            yt_raw = self.youtube.list_projects().get("projects", [])
            yt_export: List[Dict[str, Any]] = []
            for p in yt_raw:
                yt_export.append(
                    {
                        "id": str(p.get("id") or ""),
                        "title": _scrub_manifest_text(str(p.get("title") or ""), 120),
                        "topic": _scrub_manifest_text(str(p.get("topic") or ""), 160),
                        "status": str(p.get("status") or "idea"),
                        "hook": _scrub_manifest_text(str(p.get("hook") or ""), 280),
                        "title_ideas": [_scrub_manifest_text(str(x), 140) for x in (p.get("title_ideas") or [])],
                        "shots": [_scrub_manifest_text(str(x), 200) for x in (p.get("shots") or [])],
                        "chapters": [_scrub_manifest_text(str(x), 160) for x in (p.get("chapters") or [])],
                        "notes": _scrub_manifest_text(str(p.get("notes") or ""), 400),
                        "created_at": str(p.get("created_at") or ""),
                        "updated_at": str(p.get("updated_at") or ""),
                    }
                )

            wc_data = self.world_journal.list_coords(include_history=True, include_archived=True)
            coords_active = list(wc_data.get("entries") or [])
            coords_archived = list(wc_data.get("archived_entries") or [])
            milestones_data = list_milestones(self.db, now_ts=ts)

            with self.db.read() as conn:
                vrows = conn.execute(
                    "SELECT id, kind, category, title, sounds_like, about, duration_secs, "
                    "       formats_json, rel_dir, project_id, created_at, expires_at, pinned "
                    "FROM vault_items WHERE deleted = 0 ORDER BY created_at DESC"
                ).fetchall()

            with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                # 1. Stream active, unexpired Vault media files with O_NOFOLLOW + strict per-file & aggregate caps
                for vr in vrows:
                    item_id = str(vr["id"])
                    item_title = _scrub_manifest_text(str(vr["title"] or item_id), 80)
                    rel_dir = str(vr["rel_dir"] or "")
                    expires_at = int(vr["expires_at"] or 0)

                    is_pinned = int(vr["pinned"] or 0) == 1
                    if not is_pinned and expires_at <= ts:
                        skipped_files += 1
                        manifest_entries.append(f"[SKIPPED: expired] {item_id} ({item_title})")
                        continue

                    try:
                        fmts = json.loads(str(vr["formats_json"] or "[]"))
                        if not isinstance(fmts, list):
                            fmts = []
                    except ValueError:
                        fmts = []

                    item_slug = sanitize_filename_stem(item_title, "item")
                    short_id = sanitize_filename_stem(item_id[-8:], "id")
                    folder = f"vault/media/{item_slug}_{short_id}"
                    item_exported: List[str] = []

                    for fmt in fmts:
                        if fmt not in FILENAME_BY_FORMAT:
                            continue
                        src_name = FILENAME_BY_FORMAT[fmt]
                        opened = open_regular_nofollow(self.vault.media_dir, rel_dir, src_name)
                        if opened is None:
                            reason = self._detect_skip_reason_when_unopened(rel_dir, src_name)
                            skipped_files += 1
                            manifest_entries.append(f"[SKIPPED: {reason}] {item_id} ({item_title}) {fmt}")
                            continue

                        fd, st, _ = opened
                        try:
                            fsize = int(st.st_size)
                            if not stat.S_ISREG(st.st_mode):
                                skipped_files += 1
                                manifest_entries.append(f"[SKIPPED: non_regular_file] {item_id} ({item_title}) {fmt}")
                                continue
                            if fsize <= 0:
                                skipped_files += 1
                                manifest_entries.append(f"[SKIPPED: empty_file] {item_id} ({item_title}) {fmt}")
                                continue
                            if fsize > max_file_bytes:
                                skipped_files += 1
                                manifest_entries.append(f"[SKIPPED: file_cap_exceeded] {item_id} ({item_title}) {fmt}")
                                continue
                            if (total_written + fsize) > max_total_bytes:
                                skipped_files += 1
                                manifest_entries.append(f"[SKIPPED: archive_cap_exceeded] {item_id} ({item_title}) {fmt}")
                                continue

                            ext = "mp4" if fmt in ("mp4", "shorts_mp4") else fmt
                            base_stem = f"{item_slug}_shorts" if fmt == "shorts_mp4" else item_slug
                            arcname = _alloc_unique_arcname(used_names, folder, base_stem, ext)
                            compress = zipfile.ZIP_STORED if f".{ext}" in _STORED_EXTS else zipfile.ZIP_DEFLATED

                            zi = zipfile.ZipInfo(arcname)
                            zi.compress_type = compress
                            file_written = 0
                            sha_acc = hashlib.sha256()
                            with os.fdopen(fd, "rb") as mfp, zf.open(zi, "w") as zout:
                                fd = -1
                                while True:
                                    chunk = mfp.read(TAKEOUT_CHUNK_BYTES)
                                    if not chunk:
                                        break
                                    if (file_written + len(chunk)) > max_file_bytes or (total_written + len(chunk)) > max_total_bytes:
                                        raise OverflowError("takeout_cap_exceeded_mid_write")
                                    zout.write(chunk)
                                    sha_acc.update(chunk)
                                    file_written += len(chunk)
                                    total_written += len(chunk)
                            member_sha256[arcname] = sha_acc.hexdigest()

                            exported_files += 1
                            item_exported.append(arcname)
                            manifest_entries.append(f"[EXPORTED] {arcname} ({file_written} bytes)")
                        finally:
                            if fd >= 0:
                                try:
                                    os.close(fd)
                                except OSError:
                                    pass

                    vault_index_items.append(
                        {
                            "id": item_id,
                            "kind": str(vr["kind"]),
                            "category": str(vr["category"]),
                            "title": item_title,
                            "sounds_like": _scrub_manifest_text(str(vr["sounds_like"] or ""), 120),
                            "about": _scrub_manifest_text(str(vr["about"] or ""), 240),
                            "duration_secs": round(float(vr["duration_secs"] or 0.0), 2),
                            "formats": [str(f) for f in fmts if f in FILENAME_BY_FORMAT],
                            "project_id": str(vr["project_id"]) if vr["project_id"] else None,
                            "created_at": utc_now_iso(int(vr["created_at"])),
                            "expires_at": utc_now_iso(expires_at),
                            "exported_files": item_exported,
                        }
                    )

                # 2. Write sanitized JSON metadata files (never internal paths, never auth/secrets!)
                meta_files: List[Tuple[str, bytes]] = [
                    ("vault/index.json", (json.dumps({"items": vault_index_items}, indent=2) + "\n").encode("utf-8")),
                    ("youtube/projects.json", (json.dumps({"projects": yt_export}, indent=2) + "\n").encode("utf-8")),
                    (
                        "world/coords-active.json",
                        (json.dumps({"entries": coords_active}, indent=2) + "\n").encode("utf-8"),
                    ),
                    (
                        "world/coords-archived.json",
                        (json.dumps({"archived_entries": coords_archived}, indent=2) + "\n").encode("utf-8"),
                    ),
                    (
                        "badges/milestones.json",
                        (json.dumps(milestones_data, indent=2) + "\n").encode("utf-8"),
                    ),
                ]
                for arcname, payload in meta_files:
                    used_names.add(arcname)
                    member_sha256[arcname] = hashlib.sha256(payload).hexdigest()
                    zf.writestr(arcname, payload, compress_type=zipfile.ZIP_DEFLATED)

                # 3. Build honest CR/LF-clean MANIFEST.txt (NO private paths, NO coordinates, NO secrets, NO dashes!)
                manifest_lines = [
                    "CREATOR AUX CREATOR STUDIO - MY STUFF TAKEOUT",
                    "=============================================",
                    f"Generated: {utc_now_iso(ts)}",
                    f"Vault media files exported: {exported_files}",
                    f"Vault media files skipped: {skipped_files}",
                    f"YouTube projects exported: {len(yt_export)}",
                    f"Active world locations exported: {len(coords_active)}",
                    f"Archived world locations exported: {len(coords_archived)}",
                    f"Creator badges earned: {milestones_data.get('earned_count', 0)} / {milestones_data.get('total_count', 0)}",
                    "",
                    "METADATA FILES INCLUDED",
                    "-----------------------",
                    "- vault/index.json",
                    "- youtube/projects.json",
                    "- world/coords-active.json",
                    "- world/coords-archived.json",
                    "- badges/milestones.json",
                    "",
                    "VAULT MEDIA REPORT",
                    "------------------",
                ]
                if manifest_entries:
                    manifest_lines.extend(manifest_entries)
                else:
                    manifest_lines.append("(No active Vault media files at export time.)")
                manifest_lines.append("")
                manifest_text = "\n".join(manifest_lines).replace("\r", "").replace("\u2014", " - ").replace("\u2013", "-")
                manifest_bytes = manifest_text.encode("utf-8")
                used_names.add("MANIFEST.txt")
                member_sha256["MANIFEST.txt"] = hashlib.sha256(manifest_bytes).hexdigest()
                zf.writestr("MANIFEST.txt", manifest_bytes, compress_type=zipfile.ZIP_DEFLATED)

                # 4. Write deterministic SHA256SUMS.txt LAST (LF-normalized, sorted by member name, excluding itself)
                sha_lines = [f"{member_sha256[name]}  {name}\n" for name in sorted(member_sha256.keys())]
                used_names.add("SHA256SUMS.txt")
                zf.writestr("SHA256SUMS.txt", "".join(sha_lines).encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)

            return (
                200,
                tmp_path,
                TAKEOUT_FILENAME,
                "",
                "",
                {
                    "exported_files": exported_files,
                    "skipped_files": skipped_files,
                    "total_media_bytes": total_written,
                },
            )
        except Exception as exc:
            if tmp_path is not None:
                try:
                    if tmp_path.exists() or tmp_path.is_symlink():
                        tmp_path.unlink()
                except OSError:
                    pass
            return (
                500,
                None,
                "",
                "takeout_failed",
                f"Could not build takeout archive ({type(exc).__name__}).",
                {},
            )
        finally:
            self._takeout_sem.release()
