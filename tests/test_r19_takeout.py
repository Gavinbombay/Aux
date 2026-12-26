"""Round 19 tests: R19-C Kid-Safe Takeout ZIP (0600 temp file, O_NOFOLLOW, caps, strict excludes)."""

from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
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
from aux_app.server import create_server


def make_png(width: int = 128, height: int = 128) -> bytes:
    def chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    row = b"\x00" + (b"\x44\x22\x88" * width)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(row * height, level=1)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


class Round19TakeoutTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.media_dir = self.root / "media"
        self.static_dir = self.root / "static"
        self.static_dir.mkdir(parents=True)
        (self.static_dir / "index.html").write_text("<html><body>AUX R19 Test</body></html>", encoding="utf-8")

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
                "AUX_PLUGIN_KEY": "SUPER_SECRET_PLUGIN_KEY_DO_NOT_EXPORT",
                "AUX_SESSION_SECRET": "SUPER_SECRET_SESSION_KEY_DO_NOT_EXPORT",
                "AUX_MC_RCON_PASSWORD": "SUPER_SECRET_RCON_PASS_DO_NOT_EXPORT",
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

    def _req(self, method: str, path: str, body: dict | None = None, headers: dict | None = None):
        hdrs = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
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

    def test_01_r19c_unauth_csrf_busy_429_and_version(self) -> None:
        ch, _, rh = self._req("GET", "/api/health")
        self.assertEqual(ch, 200)
        self.assertEqual(json.loads(rh)["version"], VERSION)

        # Unauth -> 401 0-byte body
        cu, _, bu = self._req("POST", "/api/aux/takeout", {})
        self.assertEqual(cu, 401)
        self.assertEqual(bu, b"")

        # Cookie-only without CSRF -> 403
        sid, csrf = self._unlock()
        c_no, _, r_no = self._req("POST", "/api/aux/takeout", {}, headers={"Cookie": f"aux_session={sid}"})
        self.assertEqual(c_no, 403)
        self.assertEqual(json.loads(r_no)["error"], "csrf_required")

        # Wrong CSRF -> 403
        c_bad, _, r_bad = self._req(
            "POST",
            "/api/aux/takeout",
            {},
            headers={"Cookie": f"aux_session={sid}", "X-CSRF-Token": "wrong"},
        )
        self.assertEqual(c_bad, 403)
        self.assertEqual(json.loads(r_bad)["error"], "invalid_csrf")

        # Busy Semaphore(1) -> 429 takeout_busy
        acquired = self.app.takeout._takeout_sem.acquire(blocking=False)
        self.assertTrue(acquired)
        try:
            c_busy, _, r_busy = self._req(
                "POST",
                "/api/aux/takeout",
                {},
                headers={"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf},
            )
            self.assertEqual(c_busy, 429)
            self.assertEqual(json.loads(r_busy)["error"], "takeout_busy")
        finally:
            self.app.takeout._takeout_sem.release()

    def test_02_r19c_happy_path_separation_excludes_and_temp_cleanup(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}
        now_ts = int(time.time())

        # Create active audio + cover PNG
        s1, d1 = self.app.vault.create_item_dir()
        mp3_blob = b"ID3\x03\x00\x00\x00\x00\x00\x10" + (b"\xaa" * 512)
        (d1 / "track.mp3").write_bytes(mp3_blob)
        self.app.vault.register_item(item_id=s1, kind="vocal_song", title="Warden Boss Anthem", formats=["mp3"])

        t1, td1 = self.app.vault.create_item_dir()
        png_blob = make_png(128, 128)
        (td1 / "thumb.png").write_bytes(png_blob)
        self.app.vault.register_item(item_id=t1, kind="thumbnail", title="Warden Cover", formats=["png"])

        # Create expired Vault item (must be skipped honestly in MANIFEST.txt!)
        exp_id, exp_dir = self.app.vault.create_item_dir()
        (exp_dir / "track.mp3").write_bytes(b"ID3EXPIRED")
        self.app.vault.register_item(
            item_id=exp_id,
            kind="sfx",
            title="Expired Horn",
            formats=["mp3"],
            expires_at=now_ts - 60,
        )

        # Create YouTube project
        cp, _, _ = self._req(
            "POST",
            "/api/aux/youtube/projects",
            {"title": "Deep Dark Challenge", "hook": "Escaping with 1 heart!"},
            headers=hdrs,
        )
        self.assertEqual(cp, 201)

        # Create active + archived world coords (with distinctive coords to verify zero coord logs & zero coords in MANIFEST!)
        c_act, _, _ = self._req(
            "POST",
            "/api/aux/world/coords",
            {"label": "Lantern Base", "dimension": "overworld", "x": 123456, "y": 72, "z": -654321, "tag": "base"},
            headers=hdrs,
        )
        self.assertEqual(c_act, 201)

        c_arc_create, _, r_arc_create = self._req(
            "POST",
            "/api/aux/world/coords",
            {"label": "Old Cave Camp", "dimension": "nether", "x": 44444, "y": 60, "z": -55555, "tag": "portal"},
            headers=hdrs,
        )
        self.assertEqual(c_arc_create, 201)
        arc_entry = json.loads(r_arc_create)["entry"]
        c_arc, _, _ = self._req(
            "POST",
            f"/api/aux/world/coords/{arc_entry['entry_group_id']}/archive",
            {"confirm": True, "expected_updated_at": arc_entry["updated_at_ts"]},
            headers=hdrs,
        )
        self.assertEqual(c_arc, 200)

        # Execute POST /api/aux/takeout while capturing stdout/stderr for zero-coord-log proof
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
            code, zh, zbytes = self._req("POST", "/api/aux/takeout", {}, headers=hdrs)

        self.assertEqual(code, 200)
        self.assertEqual(zh.get("content-type"), "application/zip")
        self.assertEqual(zh.get("x-content-type-options"), "nosniff")
        self.assertEqual(zh.get("cache-control"), "no-store")
        self.assertEqual(zh.get("content-disposition"), 'attachment; filename="aux-my-stuff-takeout.zip"')

        # Zero coord logs
        logs = out_buf.getvalue() + err_buf.getvalue()
        for coord_tok in ("123456", "-654321", "44444", "-55555"):
            self.assertNotIn(coord_tok, logs)

        # Zero leftover temp files
        tmp_dir = self.media_dir.parent / "tmp"
        leftover = list(tmp_dir.glob("aux_takeout_*.zip")) if tmp_dir.exists() else []
        self.assertEqual(leftover, [])

        # Inspect ZIP integrity, separation, compression, strict excludes, and MANIFEST.txt
        with zipfile.ZipFile(io.BytesIO(zbytes), "r") as zf:
            names = zf.namelist()
            self.assertEqual(len(names), len(set(names)))
            for req_name in (
                "MANIFEST.txt",
                "vault/index.json",
                "youtube/projects.json",
                "world/coords-active.json",
                "world/coords-archived.json",
                "badges/milestones.json",
            ):
                self.assertIn(req_name, names)

            # Active media stored uncompressed (ZIP_STORED) and exact bytes
            media_entries = [n for n in names if n.startswith("vault/media/")]
            self.assertEqual(len(media_entries), 2)
            for me in media_entries:
                self.assertEqual(zf.getinfo(me).compress_type, zipfile.ZIP_STORED)
            mp3_arc = [m for m in media_entries if m.endswith(".mp3")][0]
            png_arc = [m for m in media_entries if m.endswith(".png")][0]
            self.assertEqual(zf.read(mp3_arc), mp3_blob)
            self.assertEqual(zf.read(png_arc), png_blob)

            # Active vs Archived coords explicitly separated
            c_act_doc = json.loads(zf.read("world/coords-active.json"))
            c_arc_doc = json.loads(zf.read("world/coords-archived.json"))
            self.assertEqual([e["label"] for e in c_act_doc["entries"]], ["Lantern Base"])
            self.assertEqual([e["label"] for e in c_arc_doc["archived_entries"]], ["Old Cave Camp"])

            # Milestones present
            ms_doc = json.loads(zf.read("badges/milestones.json"))
            self.assertEqual(ms_doc["total_count"], 8)
            self.assertGreaterEqual(ms_doc["earned_count"], 1)

            # Vault index contains NO internal disk paths (rel_dir / media_dir)
            vidx_text = zf.read("vault/index.json").decode("utf-8")
            self.assertNotIn("rel_dir", vidx_text)
            self.assertNotIn(str(self.media_dir), vidx_text)

            # MANIFEST.txt checks: zero \r, zero dashes, zero paths, zero coords, expired item noted
            manifest = zf.read("MANIFEST.txt").decode("utf-8")
            self.assertNotIn("\r", manifest)
            self.assertNotIn("\u2014", manifest)
            self.assertNotIn("\u2013", manifest)
            self.assertNotIn("/var/lib/", manifest)
            self.assertNotIn("/opt/app/", manifest)
            self.assertNotIn(str(self.root), manifest)
            for coord_tok in ("123456", "-654321", "44444", "-55555"):
                self.assertNotIn(coord_tok, manifest)
            self.assertIn("[SKIPPED: expired]", manifest)
            self.assertIn("[EXPORTED]", manifest)

            # Strict exclude check across ALL files in archive: zero secrets, sessions, PIN hashes!
            pin_hash = json.loads(self.pin_file.read_text(encoding="utf-8"))["hash_hex"]
            all_text = "\n".join(zf.read(n).decode("utf-8", errors="ignore") for n in names)
            for forbidden in (
                sid,
                csrf,
                pin_hash,
                "SUPER_SECRET_PLUGIN_KEY_DO_NOT_EXPORT",
                "SUPER_SECRET_SESSION_KEY_DO_NOT_EXPORT",
                "SUPER_SECRET_RCON_PASS_DO_NOT_EXPORT",
                "auth_failures",
            ):
                self.assertNotIn(forbidden, all_text)

    def test_03_r19c_symlink_rejected_and_caps_enforced_with_honest_manifest(self) -> None:
        # 1. Symlink media file -> skipped honestly (symlink_rejected), never followed!
        secret_file = self.root / "outside_secret.txt"
        secret_file.write_text("OUTSIDE_SECRET_NEVER_READ", encoding="utf-8")
        sym_id, sym_dir = self.app.vault.create_item_dir()
        os.symlink(str(secret_file), str(sym_dir / "track.mp3"))
        self.app.vault.register_item(item_id=sym_id, kind="vocal_song", title="Symlink Song", formats=["mp3"])

        # 2. Over per-file cap item (1000 B vs 500 B cap)
        big_id, big_dir = self.app.vault.create_item_dir()
        (big_dir / "track.mp3").write_bytes(b"A" * 1000)
        self.app.vault.register_item(item_id=big_id, kind="vocal_song", title="Too Big Song", formats=["mp3"])

        # 3. Two 400 B items under 600 B total cap -> first exports, second skipped (archive_cap_exceeded)!
        ok1_id, ok1_dir = self.app.vault.create_item_dir()
        (ok1_dir / "track.mp3").write_bytes(b"B" * 400)
        self.app.vault.register_item(item_id=ok1_id, kind="vocal_song", title="Fits First", formats=["mp3"])

        ok2_id, ok2_dir = self.app.vault.create_item_dir()
        (ok2_dir / "track.mp3").write_bytes(b"C" * 400)
        self.app.vault.register_item(item_id=ok2_id, kind="vocal_song", title="Hits Total Cap", formats=["mp3"])

        code, tmp_zip, _, _, _, meta = self.app.takeout.build_takeout_file(
            max_file_bytes=500,
            max_total_bytes=600,
        )
        self.assertEqual(code, 200)
        self.assertIsNotNone(tmp_zip)
        try:
            # Verify 0600 permissions on temp file before cleanup
            self.assertEqual(os.stat(tmp_zip).st_mode & 0o777, 0o600)
            self.assertEqual(meta["exported_files"], 1)
            self.assertEqual(meta["skipped_files"], 3)
            with zipfile.ZipFile(tmp_zip, "r") as zf:
                manifest = zf.read("MANIFEST.txt").decode("utf-8")
                self.assertIn("[SKIPPED: symlink_rejected]", manifest)
                self.assertIn("[SKIPPED: file_cap_exceeded]", manifest)
                self.assertIn("[SKIPPED: archive_cap_exceeded]", manifest)
                all_bytes = b"".join(zf.read(n) for n in zf.namelist())
                self.assertNotIn(b"OUTSIDE_SECRET_NEVER_READ", all_bytes)
        finally:
            if tmp_zip is not None and tmp_zip.exists():
                tmp_zip.unlink()


if __name__ == "__main__":
    unittest.main()
