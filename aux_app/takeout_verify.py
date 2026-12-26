"""R21-B + R22-B Server-Side Read-Only Takeout ZIP Verifier (<=8 MiB upload, 0600 temp, streaming SHA-256, zero leaks)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import threading
from typing import Any, Dict, List, Optional, Tuple
import zipfile
import zlib

MAX_VERIFY_UPLOAD_BYTES = 8 * 1024 * 1024
MAX_VERIFY_ENTRIES = 256
MAX_VERIFY_JSON_BYTES = 2 * 1024 * 1024
MAX_VERIFY_ENTRY_BYTES = 16 * 1024 * 1024
MAX_VERIFY_TOTAL_BYTES = 64 * 1024 * 1024
MAX_SHA256SUMS_BYTES = 64 * 1024
VERIFY_CHUNK_BYTES = 65536
MAX_DEFLATED_NONTEXT_RATIO = 20.0
MAX_DEFLATED_OVERALL_RATIO = 100.0

EXPECTED_JSON_FILES: Tuple[str, ...] = (
    "vault/index.json",
    "youtube/projects.json",
    "world/coords-active.json",
    "world/coords-archived.json",
    "badges/milestones.json",
)
EXPECTED_CORE_FILES: Tuple[str, ...] = ("MANIFEST.txt",) + EXPECTED_JSON_FILES
_TEXT_EXTS = frozenset({".json", ".txt"})
_SHA256SUMS_LINE_RE = re.compile(r"^([0-9a-f]{64})  ([^\r\n]+)$")


def _check_media_magic(ext: str, hdr: bytes) -> Optional[bool]:
    """Return True if magic bytes match known media format, False if corrupt, None if not media."""
    e = ext.lower()
    if e == ".png":
        return hdr.startswith(b"\x89PNG\r\n\x1a\n")
    if e == ".mp4":
        return len(hdr) >= 12 and hdr[4:8] == b"ftyp"
    if e == ".ogg":
        return hdr.startswith(b"OggS")
    if e == ".wav":
        return len(hdr) >= 12 and hdr[:4] == b"RIFF" and hdr[8:12] == b"WAVE"
    if e == ".mp3":
        if hdr.startswith(b"ID3"):
            return True
        return len(hdr) >= 2 and hdr[0] == 0xFF and (hdr[1] & 0xE0) == 0xE0
    if e in (".zip", ".mcpack"):
        return hdr.startswith(b"PK\x03\x04")
    return None


def _is_unsafe_zip_member(name: str) -> bool:
    if not name or name.startswith("/") or "\\" in name or "\r" in name or "\n" in name or "\x00" in name:
        return True
    parts = name.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return True
    return False


class TakeoutVerifier:
    """Read-only server-side ZIP verifier using a dedicated Semaphore(1) and streaming chunked CRC32 + SHA-256 checks."""

    def __init__(self, media_dir: Path):
        self.media_dir = Path(media_dir)
        self._verify_sem = threading.Semaphore(1)

    def acquire_slot(self) -> bool:
        return self._verify_sem.acquire(blocking=False)

    def release_slot(self) -> None:
        self._verify_sem.release()

    def verify_zip_path(
        self,
        zip_path: Path,
        *,
        max_entries: int = MAX_VERIFY_ENTRIES,
        max_json_bytes: int = MAX_VERIFY_JSON_BYTES,
        max_entry_bytes: int = MAX_VERIFY_ENTRY_BYTES,
        max_total_bytes: int = MAX_VERIFY_TOTAL_BYTES,
    ) -> Tuple[int, Dict[str, Any]]:
        """Stream-verify a takeout ZIP without ever calling ZipFile.testzip() or extracting to disk.

        Returns counts & booleans ONLY (never echoes attacker filenames, paths, or coordinates).
        """
        entry_count = 0
        valid_json_count = 0
        media_ok_count = 0
        warnings_count = 0
        errors_count = 0
        seen_names: set[str] = set()
        computed_sha256: Dict[str, str] = {}
        sha_sums_bytes: Optional[bytes] = None

        checksum_status = "legacy_no_checksums"
        checksums_checked = 0
        checksums_matched = 0
        checksums_mismatched = 0
        checksums_missing = 0
        checksums_unlisted = 0

        def _payload(ok_flag: bool, status_str: str, err_code: Optional[str] = None) -> Dict[str, Any]:
            missing = [f for f in EXPECTED_CORE_FILES if f not in seen_names]
            out: Dict[str, Any] = {
                "ok": ok_flag,
                "status": status_str,
                "entry_count": entry_count,
                "valid_json_count": valid_json_count,
                "media_ok_count": media_ok_count,
                "warnings_count": warnings_count,
                "errors_count": max(1, errors_count) if not ok_flag and status_str == "invalid" else errors_count,
                "missing_expected": missing,
                "checksum_status": checksum_status,
                "checksums_checked": checksums_checked,
                "checksums_matched": checksums_matched,
                "checksums_mismatched": checksums_mismatched,
                "checksums_missing": checksums_missing,
                "checksums_unlisted": checksums_unlisted,
            }
            if err_code is not None:
                out["error"] = err_code
            return out

        def _reject(err_code: str) -> Tuple[int, Dict[str, Any]]:
            return 400, _payload(False, "invalid", err_code)

        try:
            upload_size = max(1, int(os.stat(zip_path).st_size))
            zf = zipfile.ZipFile(zip_path, "r")
        except (zipfile.BadZipFile, OSError):
            errors_count += 1
            return _reject("invalid_zip")

        total_decompressed = 0
        with zf:
            infolist = zf.infolist()
            entry_count = len(infolist)
            if entry_count == 0:
                errors_count += 1
                return _reject("empty_zip")
            if entry_count > max_entries:
                errors_count += 1
                return _reject("entry_limit_exceeded")

            for zi in infolist:
                name = zi.filename
                if _is_unsafe_zip_member(name):
                    errors_count += 1
                    return _reject("zip_slip")
                if name in seen_names:
                    errors_count += 1
                    return _reject("duplicate_entry")
                if ((zi.external_attr >> 16) & 0o170000) == 0o120000:
                    errors_count += 1
                    return _reject("symlink_entry")
                seen_names.add(name)

            # Stream every entry chunk-by-chunk (NEVER ZipFile.testzip()!), computing CRC32 + SHA-256 incrementally
            for zi in infolist:
                name = zi.filename
                ext = Path(name).suffix.lower()
                is_text = ext in _TEXT_EXTS
                is_shasums = name == "SHA256SUMS.txt"
                entry_cap = MAX_SHA256SUMS_BYTES if is_shasums else (max_json_bytes if is_text else max_entry_bytes)
                capture_text = is_shasums or (name in EXPECTED_JSON_FILES) or (name == "MANIFEST.txt")
                text_buf = bytearray() if capture_text else None
                hdr_buf = bytearray()
                entry_actual = 0
                crc_acc = 0
                sha_acc = hashlib.sha256()

                try:
                    with zf.open(zi, "r") as fp:
                        while True:
                            chunk = fp.read(VERIFY_CHUNK_BYTES)
                            if not chunk:
                                break
                            entry_actual += len(chunk)
                            total_decompressed += len(chunk)
                            if entry_actual > entry_cap or total_decompressed > max_total_bytes:
                                errors_count += 1
                                return _reject("size_limit_exceeded")
                            crc_acc = zlib.crc32(chunk, crc_acc)
                            if not is_shasums:
                                sha_acc.update(chunk)
                            if len(hdr_buf) < 16:
                                hdr_buf.extend(chunk[: 16 - len(hdr_buf)])
                            if text_buf is not None:
                                text_buf.extend(chunk)
                except (zipfile.BadZipFile, zlib.error, RuntimeError, OSError):
                    errors_count += 1
                    return _reject("corrupt_crc")

                if (crc_acc & 0xFFFFFFFF) != (int(zi.CRC) & 0xFFFFFFFF):
                    errors_count += 1
                    return _reject("corrupt_crc")

                # Compression bomb ratio check (ZIP_STORED 1:1 is always allowed)
                if zi.compress_type != zipfile.ZIP_STORED and entry_actual >= 65536:
                    comp_sz = max(1, int(zi.compress_size))
                    ratio = float(entry_actual) / float(comp_sz)
                    if (not is_text and ratio > MAX_DEFLATED_NONTEXT_RATIO) or (ratio > MAX_DEFLATED_OVERALL_RATIO):
                        errors_count += 1
                        return _reject("compression_bomb")

                if is_shasums and text_buf is not None:
                    sha_sums_bytes = bytes(text_buf)
                    continue

                computed_sha256[name] = sha_acc.hexdigest()

                if name in EXPECTED_JSON_FILES and text_buf is not None:
                    try:
                        parsed = json.loads(text_buf.decode("utf-8"))
                        if isinstance(parsed, dict):
                            valid_json_count += 1
                        else:
                            errors_count += 1
                    except (UnicodeDecodeError, ValueError):
                        errors_count += 1
                elif name == "MANIFEST.txt" and text_buf is not None:
                    try:
                        if not text_buf.decode("utf-8").strip():
                            warnings_count += 1
                    except UnicodeDecodeError:
                        errors_count += 1
                elif name.startswith("vault/media/"):
                    magic_ok = _check_media_magic(ext, bytes(hdr_buf))
                    if magic_ok is True:
                        media_ok_count += 1
                    elif magic_ok is False:
                        warnings_count += 1

            # Aggregate archive compression ratio guard
            if total_decompressed >= (1024 * 1024) and (float(total_decompressed) / float(upload_size)) > MAX_DEFLATED_OVERALL_RATIO:
                errors_count += 1
                return _reject("compression_bomb")

        # Reconcile SHA256SUMS.txt AFTER scanning all entries (two-pass ZIP order safety!)
        if sha_sums_bytes is not None:
            try:
                sums_text = sha_sums_bytes.decode("utf-8")
            except UnicodeDecodeError:
                checksum_status = "mismatch"
                errors_count += 1
                return _reject("corrupt_checksums")

            if "\r" in sums_text:
                checksum_status = "mismatch"
                errors_count += 1
                return _reject("corrupt_checksums")

            listed: Dict[str, str] = {}
            for raw_line in sums_text.split("\n"):
                if not raw_line:
                    continue
                m = _SHA256SUMS_LINE_RE.fullmatch(raw_line)
                if not m:
                    checksum_status = "mismatch"
                    errors_count += 1
                    return _reject("corrupt_checksums")
                digest_hex, member_path = m.group(1), m.group(2)
                if member_path == "SHA256SUMS.txt" or _is_unsafe_zip_member(member_path) or member_path in listed:
                    checksum_status = "mismatch"
                    errors_count += 1
                    return _reject("corrupt_checksums")
                listed[member_path] = digest_hex

            checksums_checked = len(listed)
            for mpath, expected_hex in listed.items():
                actual_hex = computed_sha256.get(mpath)
                if actual_hex is None:
                    checksums_missing += 1
                elif actual_hex == expected_hex:
                    checksums_matched += 1
                else:
                    checksums_mismatched += 1
            checksums_unlisted = sum(1 for k in computed_sha256 if k not in listed)

            if (
                checksums_checked > 0
                and checksums_mismatched == 0
                and checksums_missing == 0
                and checksums_unlisted == 0
            ):
                checksum_status = "verified"
            else:
                checksum_status = "mismatch"
                errors_count += max(1, checksums_mismatched + checksums_missing + checksums_unlisted)
                return _reject("checksum_mismatch")

        missing_expected = [f for f in EXPECTED_CORE_FILES if f not in seen_names]
        if errors_count > 0:
            return 400, _payload(False, "invalid", "content_invalid")

        status = "ok" if not missing_expected else "incomplete"
        return 200, _payload(status == "ok", status)
