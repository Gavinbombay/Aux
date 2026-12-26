"""Round 21 tests: R21-C Vault Favorites Pin (max 5, 256 MiB) & R21-B Server-Side Takeout Verifier."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import sqlite3
import struct
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
import zlib

from aux_app import VERSION
from aux_app.auth import hash_pin
from aux_app.config import load_config
from aux_app.db import AuxDB
from aux_app.server import create_server


def make_png(width: int = 64, height: int = 64) -> bytes:
    def chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    row = b"\x00" + (b"\x22\x44\x88" * width)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(row * height, level=1)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def make_valid_takeout_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("MANIFEST.txt", "CREATOR AUX TAKEOUT\nGenerated: 2026-12-26T00:00:00Z\n")
        zf.writestr("vault/index.json", json.dumps({"items": []}))
        zf.writestr("youtube/projects.json", json.dumps({"projects": []}))
        zf.writestr("world/coords-active.json", json.dumps({"entries": []}))
        zf.writestr("world/coords-archived.json", json.dumps({"archived_entries": []}))
        zf.writestr("badges/milestones.json", json.dumps({"earned_count": 0, "total_count": 8, "milestones": []}))
        zf.writestr("vault/media/song_1/track.mp3", b"ID3\x03\x00\x00\x00\x00\x00\x10" + b"\xaa" * 256, compress_type=zipfile.ZIP_STORED)
        zf.writestr("vault/media/cover_1/thumb.png", make_png(64, 64), compress_type=zipfile.ZIP_STORED)
    return buf.getvalue()


class Round21PinAndVerifyTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.media_dir = self.root / "media"
        self.static_dir = self.root / "static"
        self.static_dir.mkdir(parents=True)
        (self.static_dir / "index.html").write_text("<html><body>AUX R21 Test</body></html>", encoding="utf-8")

        self.pin_file = self.root / "pin.json"
        self.pin_file.write_text(json.dumps(hash_pin("4242", iterations=10000)), encoding="utf-8")
        self.env_file = self.root / "empty.env"
        self.env_file.write_text("", encoding="utf-8")

        self.cfg = load_config(
            {
                "AUX_ENV_FILE": str(self.env_file),
                "AUX_BIND_HOST": "127.0.0.1",
                "AUX_BIND_PORT": "0",
                "AUX_DB_PATH": str(self.root / "aux.db"),
                "AUX_MEDIA_DIR": str(self.media_dir),
                "AUX_STATIC_DIR": str(self.static_dir),
                "AUX_PIN_FILE": str(self.pin_file),
                "AUX_THALADEX_URL": "http://127.0.0.1:19999",
                "AUX_NOD_URL": "http://127.0.0.1:19994",
                "AUX_NOD_TOKEN_FILE": str(self.root / "no_nod_tok"),
                "AUX_CODEX_BIN": str(self.root / "no_codex"),
                "AUX_LOCAL_LLM_URL": "http://127.0.0.1:19998/v1/chat/completions",
                "AUX_LOCAL_LLM_KEY_FILE": str(self.root / "no_llm_key"),
                "DIFFUSER_URL": "http://127.0.0.1:19997",
                "DIFFUSER_POWERD_URL": "http://127.0.0.1:19996",
                "DIFFUSER_POWERD_BEARER_FILE": str(self.root / "no_powerd_key"),
                "VOICE_STUDIO_URL": "http://127.0.0.1:19995",
                "AUX_PLUGIN_KEY": "test_plugin_secret_key_123",
                "AUX_SESSION_SECRET": "test_session_secret_456",
                "AUX_RETENTION_SECS": "864000",
            }
        )
        self.server, self.app = create_server(self.cfg, start_reaper=False)
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.app.close()
        self.server.server_close()
        self.thread.join(timeout=2.0)
        self.tmp.cleanup()

    def _req(self, method: str, path: str, body: dict | bytes | None = None, headers: dict | None = None):
        hdrs = dict(headers or {})
        data = None
        if isinstance(body, bytes):
            data = body
        elif body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(f"{self.base_url}{path}", data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=25.0) as resp:
                return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()

    def _unlock(self) -> tuple[str, str]:
        _, _, raw = self._req("GET", "/api/aux/auth/challenge")
        ch = json.loads(raw)
        code, _, u_raw = self._req(
            "POST",
            "/api/aux/auth/unlock",
            {"pin": "4242", "nonce": ch["nonce"], "csrf_token": ch["csrf_token"]},
        )
        self.assertEqual(code, 200)
        data = json.loads(u_raw)
        return data["session_id"], data["csrf_token"]

    def _make_audio_item(self, title: str, *, ttl: int = 864000, size: int = 256) -> str:
        iid, idir = self.app.vault.create_item_dir()
        (idir / "track.mp3").write_bytes(b"ID3" + (b"\x55" * max(1, size - 3)))
        self.app.vault.register_item(
            item_id=iid,
            kind="vocal_song",
            title=title,
            formats=["mp3"],
            expires_at=int(time.time()) + ttl,
        )
        return iid

    def test_01_r21_migration_version_auth_and_csrf(self) -> None:
        # 1. Idempotent additive migration on legacy vault_items lacking pinned / pinned_at
        legacy_db = self.root / "legacy_r21.db"
        conn = sqlite3.connect(str(legacy_db))
        conn.execute(
            "CREATE TABLE vault_items ("
            "id TEXT PRIMARY KEY, kind TEXT NOT NULL, category TEXT NOT NULL, title TEXT NOT NULL, "
            "prompt TEXT NOT NULL DEFAULT '', sounds_like TEXT NOT NULL DEFAULT '', about TEXT NOT NULL DEFAULT '', "
            "duration_secs REAL NOT NULL DEFAULT 0.0, formats_json TEXT NOT NULL DEFAULT '[]', "
            "rel_dir TEXT NOT NULL, project_id TEXT, created_at INTEGER NOT NULL, "
            "expires_at INTEGER NOT NULL, deleted INTEGER NOT NULL DEFAULT 0)"
        )
        conn.commit()
        conn.close()
        AuxDB(legacy_db)
        db2 = AuxDB(legacy_db)
        with db2.read() as rconn:
            cols = {str(r[1]) for r in rconn.execute("PRAGMA table_info(vault_items)").fetchall()}
        self.assertIn("pinned", cols)
        self.assertIn("pinned_at", cols)

        # 2. Health version
        ch, _, rh = self._req("GET", "/api/health")
        self.assertEqual(ch, 200)
        self.assertEqual(json.loads(rh)["version"], VERSION)

        # 3. Unauth 401 0-byte on pin, unpin, verify
        for path, body, hdrs in (
            ("/api/aux/vault/item_1234567890/pin", {}, {}),
            ("/api/aux/vault/item_1234567890/unpin", {"confirm": True}, {}),
            ("/api/aux/takeout/verify", make_valid_takeout_zip(), {"Content-Type": "application/zip"}),
        ):
            c, _, b = self._req("POST", path, body, headers=hdrs)
            self.assertEqual(c, 401)
            self.assertEqual(b, b"")

        # 4. Cookie-only CSRF required (403)
        sid, _ = self._unlock()
        c_p, _, r_p = self._req("POST", "/api/aux/vault/item_1234567890/pin", {}, headers={"Cookie": f"aux_session={sid}"})
        self.assertEqual(c_p, 403)
        self.assertEqual(json.loads(r_p)["error"], "csrf_required")

        c_v, _, r_v = self._req(
            "POST",
            "/api/aux/takeout/verify",
            make_valid_takeout_zip(),
            headers={"Cookie": f"aux_session={sid}", "Content-Type": "application/zip"},
        )
        self.assertEqual(c_v, 403)
        self.assertEqual(json.loads(r_v)["error"], "csrf_required")

    def test_02_r21c_pin_cap_5_idempotent_reaper_skip_unpin_reset_and_delete(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}

        ids = [self._make_audio_item(f"Fav Track {i}", ttl=100) for i in range(6)]

        # Pin 5 favorites cleanly
        first_pinned_at = None
        for idx in range(5):
            c, _, raw = self._req("POST", f"/api/aux/vault/{ids[idx]}/pin", {}, headers=hdrs)
            self.assertEqual(c, 200)
            d = json.loads(raw)
            self.assertTrue(d["item"]["pinned"])
            self.assertIsNotNone(d["item"]["pinned_at"])
            self.assertEqual(d["pinned_count"], idx + 1)
            self.assertEqual(d["max_pins"], 5)
            if idx == 0:
                first_pinned_at = d["item"]["pinned_at"]

        # Re-pinning already pinned item is idempotent 200 preserving original pinned_at
        c_idem, _, r_idem = self._req("POST", f"/api/aux/vault/{ids[0]}/pin", {}, headers=hdrs)
        self.assertEqual(c_idem, 200)
        d_idem = json.loads(r_idem)
        self.assertTrue(d_idem["already_pinned"])
        self.assertEqual(d_idem["item"]["pinned_at"], first_pinned_at)

        # 6th pin hits 409 pin_limit_reached!
        c6, _, r6 = self._req("POST", f"/api/aux/vault/{ids[5]}/pin", {}, headers=hdrs)
        self.assertEqual(c6, 409)
        self.assertEqual(json.loads(r6)["error"], "pin_limit_reached")

        # Reaper past day 10 skips all 5 pinned favorites and purges ONLY unpinned ids[5]!
        future_ts = int(time.time()) + 500
        purge_res = self.app.vault.purge_expired(now_ts=future_ts)
        self.assertEqual(purge_res["purged_ids"], [ids[5]])

        # Pinned items stay visible in GET /api/aux/vault past original expires_at!
        cv, _, rv = self._req("GET", "/api/aux/vault", headers=hdrs)
        self.assertEqual(cv, 200)
        dv = json.loads(rv)
        self.assertEqual(dv["pinned_count"], 5)
        self.assertEqual(dv["max_pins"], 5)
        self.assertEqual(len(dv["items"]), 5)

        # Unpin requires confirm=true (400 otherwise)
        c_nc, _, r_nc = self._req("POST", f"/api/aux/vault/{ids[0]}/unpin", {}, headers=hdrs)
        self.assertEqual(c_nc, 400)
        self.assertEqual(json.loads(r_nc)["error"], "confirm_required")

        # Unpin sets expires_at = max(expires_at, now + retention_secs) so reaper will NOT immediately delete it!
        c_unp, d_unp = self.app.vault.unpin_item(ids[0], {"confirm": True}, now_ts=future_ts)
        self.assertEqual(c_unp, 200)
        self.assertFalse(d_unp["item"]["pinned"])
        self.assertIsNone(d_unp["item"]["pinned_at"])
        self.assertEqual(d_unp["pinned_count"], 4)
        # Verify expires_at is fresh (+10d from future_ts), so immediate reaper run does NOT purge ids[0]!
        reap_after = self.app.vault.purge_expired(now_ts=future_ts + 60)
        self.assertEqual(reap_after["purged_count"], 0)

        # Deleting a pinned item clears its pin count cleanly
        c_del, _, _ = self._req("DELETE", f"/api/aux/vault/{ids[1]}", headers=hdrs)
        self.assertEqual(c_del, 200)
        cv2, _, rv2 = self._req("GET", "/api/aux/vault", headers=hdrs)
        self.assertEqual(json.loads(rv2)["pinned_count"], 3)

        # Aggregate pinned bytes limit test (direct call with tight cap)
        big_id = self._make_audio_item("Huge Track", size=4096)
        c_bytes, d_bytes = self.app.vault.pin_item(big_id, max_pinned_bytes=1024)
        self.assertEqual(c_bytes, 409)
        self.assertEqual(d_bytes["error"], "pinned_bytes_limit")

    def test_03_r21b_verify_valid_zip_413_limit_and_429_busy(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf, "Content-Type": "application/zip"}

        # 1. Valid Takeout ZIP -> 200 ok=True, status='ok', 5 JSON, 2 media, 0 temp files left
        valid_zip = make_valid_takeout_zip()
        c, _, raw = self._req("POST", "/api/aux/takeout/verify", valid_zip, headers=hdrs)
        self.assertEqual(c, 200)
        d = json.loads(raw)
        self.assertTrue(d["ok"])
        self.assertEqual(d["status"], "ok")
        self.assertEqual(d["entry_count"], 8)
        self.assertEqual(d["valid_json_count"], 5)
        self.assertEqual(d["media_ok_count"], 2)
        self.assertEqual(d["errors_count"], 0)
        self.assertEqual(d["missing_expected"], [])

        tmp_dir = self.media_dir.parent / "tmp"
        leftover = list(tmp_dir.glob("aux_verify_*.zip")) if tmp_dir.exists() else []
        self.assertEqual(leftover, [])

        # 2. Wrong Content-Type -> 400 zip_required
        c_ct, _, r_ct = self._req(
            "POST",
            "/api/aux/takeout/verify",
            valid_zip,
            headers={"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf, "Content-Type": "application/octet-stream"},
        )
        self.assertEqual(c_ct, 400)
        self.assertEqual(json.loads(r_ct)["error"], "zip_required")

        # 3. > 8 MiB Content-Length -> 413 payload_too_large (using raw socket so server rejects without reading 9 MiB)
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5.0)
        conn.putrequest("POST", "/api/aux/takeout/verify")
        conn.putheader("Cookie", f"aux_session={sid}")
        conn.putheader("X-CSRF-Token", csrf)
        conn.putheader("Content-Type", "application/zip")
        conn.putheader("Content-Length", str((8 * 1024 * 1024) + 1))
        conn.endheaders()
        resp = conn.getresponse()
        body_413 = resp.read()
        self.assertEqual(resp.status, 413)
        self.assertEqual(json.loads(body_413)["error"], "payload_too_large")
        conn.close()

        # 4. Separate _verify_sem busy -> 429 verify_busy (while _takeout_sem remains independent!)
        self.assertTrue(self.app.takeout_verifier.acquire_slot())
        try:
            c_b, _, r_b = self._req("POST", "/api/aux/takeout/verify", valid_zip, headers=hdrs)
            self.assertEqual(c_b, 429)
            self.assertEqual(json.loads(r_b)["error"], "verify_busy")
        finally:
            self.app.takeout_verifier.release_slot()

    def test_04_r21b_verify_rejects_corrupt_crc_dup_zipslip_symlink_bomb_with_zero_leaks(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf, "Content-Type": "application/zip"}

        # 1. Zip-Slip traversal rejected WITHOUT echoing attacker filename
        buf_slip = io.BytesIO()
        with zipfile.ZipFile(buf_slip, "w") as zf:
            zf.writestr("../SECRET_ATTACKER_PATH_XYZ.txt", "boom")
        c_sl, _, r_sl = self._req("POST", "/api/aux/takeout/verify", buf_slip.getvalue(), headers=hdrs)
        self.assertEqual(c_sl, 400)
        self.assertEqual(json.loads(r_sl)["error"], "zip_slip")
        self.assertNotIn("SECRET_ATTACKER_PATH_XYZ", r_sl.decode("utf-8"))

        # 2. Duplicate ZIP entry rejected
        buf_dup = io.BytesIO()
        with zipfile.ZipFile(buf_dup, "w") as zf:
            zf.writestr("MANIFEST.txt", "a")
            zf.writestr("MANIFEST.txt", "b")
        c_dp, _, r_dp = self._req("POST", "/api/aux/takeout/verify", buf_dup.getvalue(), headers=hdrs)
        self.assertEqual(c_dp, 400)
        self.assertEqual(json.loads(r_dp)["error"], "duplicate_entry")

        # 3. Symlink entry rejected
        buf_sym = io.BytesIO()
        with zipfile.ZipFile(buf_sym, "w") as zf:
            zi = zipfile.ZipInfo("vault/media/link_attack.png")
            zi.external_attr = (0o120777 << 16)
            zf.writestr(zi, "/etc/passwd")
        c_sy, _, r_sy = self._req("POST", "/api/aux/takeout/verify", buf_sym.getvalue(), headers=hdrs)
        self.assertEqual(c_sy, 400)
        self.assertEqual(json.loads(r_sy)["error"], "symlink_entry")
        self.assertNotIn("link_attack", r_sy.decode("utf-8"))

        # 4. Deflated compression bomb (>100x ratio) rejected
        buf_bomb = io.BytesIO()
        with zipfile.ZipFile(buf_bomb, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            zf.writestr("vault/media/bomb.mp3", b"\x00" * (2 * 1024 * 1024))
        c_bm, _, r_bm = self._req("POST", "/api/aux/takeout/verify", buf_bomb.getvalue(), headers=hdrs)
        self.assertEqual(c_bm, 400)
        self.assertEqual(json.loads(r_bm)["error"], "compression_bomb")

        # 5. Corrupted CRC byte in stored ZIP rejected
        good = bytearray(make_valid_takeout_zip())
        idx = good.find(b"\xaa" * 32)
        self.assertGreater(idx, 0)
        good[idx] ^= 0xFF
        c_cr, _, r_cr = self._req("POST", "/api/aux/takeout/verify", bytes(good), headers=hdrs)
        self.assertEqual(c_cr, 400)
        self.assertEqual(json.loads(r_cr)["error"], "corrupt_crc")


if __name__ == "__main__":
    unittest.main()
