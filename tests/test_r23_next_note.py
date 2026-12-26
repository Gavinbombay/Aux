"""Round 23 tests: R23-D MyCraft 'Remember for next time' sticky note (meta key, zero migrations)."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock
import urllib.error
import urllib.request
import zipfile

from aux_app import VERSION
from aux_app.auth import hash_pin
from aux_app.config import load_config
from aux_app.server import create_server


class Round23NextNoteTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.media_dir = self.root / "media"
        self.static_dir = self.root / "static"
        self.static_dir.mkdir(parents=True)
        (self.static_dir / "index.html").write_text("<html><body>AUX R23 Test</body></html>", encoding="utf-8")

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
            with urllib.request.urlopen(req, timeout=20.0) as resp:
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

    def test_01_r23d_unauth_401_csrf_403_and_version(self) -> None:
        ch, _, rh = self._req("GET", "/api/health")
        self.assertEqual(ch, 200)
        self.assertEqual(json.loads(rh)["version"], VERSION)

        # Unauth -> 401 0-byte body on GET, PUT, DELETE
        for method, body in (("GET", None), ("PUT", {"note": "Hi"}), ("DELETE", None)):
            c, _, b = self._req(method, "/api/aux/world/next-note", body)
            self.assertEqual(c, 401)
            self.assertEqual(b, b"")

        sid, csrf = self._unlock()
        # Cookie-only PUT & DELETE without CSRF -> 403
        cp, _, rp = self._req("PUT", "/api/aux/world/next-note", {"note": "Hi"}, headers={"Cookie": f"aux_session={sid}"})
        self.assertEqual(cp, 403)
        self.assertEqual(json.loads(rp)["error"], "csrf_required")

        cd, _, rd = self._req("DELETE", "/api/aux/world/next-note", headers={"Cookie": f"aux_session={sid}"})
        self.assertEqual(cd, 403)
        self.assertEqual(json.loads(rd)["error"], "csrf_required")

        # Wrong CSRF -> 403
        cp2, _, rp2 = self._req(
            "PUT",
            "/api/aux/world/next-note",
            {"note": "Hi"},
            headers={"Cookie": f"aux_session={sid}", "X-CSRF-Token": "wrong"},
        )
        self.assertEqual(cp2, 403)
        self.assertEqual(json.loads(rp2)["error"], "invalid_csrf")

        # Both X-CSRF-Token and X-AUX-CSRF succeed cleanly
        c_ok1, _, _ = self._req(
            "PUT",
            "/api/aux/world/next-note",
            {"note": "Bring torches"},
            headers={"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf},
        )
        self.assertEqual(c_ok1, 200)
        c_ok2, _, _ = self._req(
            "PUT",
            "/api/aux/world/next-note",
            {"note": "Bring buckets"},
            headers={"Cookie": f"aux_session={sid}", "X-AUX-CSRF": csrf},
        )
        self.assertEqual(c_ok2, 200)

    def test_02_r23d_scrubbing_cap_gaming_allowance_unsafe_block_and_clear(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}

        # Initially empty
        c0, _, r0 = self._req("GET", "/api/aux/world/next-note", headers=hdrs)
        self.assertEqual(c0, 200)
        d0 = json.loads(r0)
        self.assertEqual(d0["note"], "")
        self.assertIsNone(d0["updated_at"])

        # Gaming phrases with stop/restart/op allowed (check_minecraft_cmd=False) + 0 RCON calls
        with mock.patch.object(self.app.minecraft, "_get_rcon", side_effect=AssertionError("Must never call RCON")):
            for note in ("Restart nether hub before exploring", "Stop mining near lava and bring gold boots"):
                c, _, raw = self._req("PUT", "/api/aux/world/next-note", {"note": note}, headers=hdrs)
                self.assertEqual(c, 200)
                d = json.loads(raw)
                self.assertEqual(d["note"], note)
                self.assertIsNotNone(d["updated_at"])

        # Exact 200 chars allowed; 201 chars rejected 400 note_too_long
        c200, _, r200 = self._req("PUT", "/api/aux/world/next-note", {"note": "A" * 200}, headers=hdrs)
        self.assertEqual(c200, 200)
        self.assertEqual(len(json.loads(r200)["note"]), 200)

        c201, _, r201 = self._req("PUT", "/api/aux/world/next-note", {"note": "A" * 201}, headers=hdrs)
        self.assertEqual(c201, 400)
        self.assertEqual(json.loads(r201)["error"], "note_too_long")

        # Dash, control char, LAN IP, MAC, and filesystem path scrubbing
        dirty = "Finish\r\nbridge\u2014near\u2013portal 10.99.99.250 aa:bb:cc:dd:ee:ff /var/lib/aux-studio/secret ok!"
        c_sc, _, r_sc = self._req("PUT", "/api/aux/world/next-note", {"note": dirty}, headers=hdrs)
        self.assertEqual(c_sc, 200)
        saved = json.loads(r_sc)["note"]
        for bad_tok in ("\r", "\n", "\u2014", "\u2013", "10.99.99.250", "aa:bb:cc:dd:ee:ff", "/var/lib/"):
            self.assertNotIn(bad_tok, saved)
        self.assertIn("Finish bridge-near-portal", saved)

        # Unsafe profanity blocked with ZERO raw rejection payload echoed or logged!
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
            c_bad, _, r_bad = self._req(
                "PUT",
                "/api/aux/world/next-note",
                {"note": "fucking SECRET_BAD_TOKEN_XYZ_999"},
                headers=hdrs,
            )
        self.assertEqual(c_bad, 400)
        self.assertTrue(json.loads(r_bad)["blocked"])
        self.assertNotIn("SECRET_BAD_TOKEN_XYZ_999", r_bad.decode("utf-8"))
        self.assertNotIn("SECRET_BAD_TOKEN_XYZ_999", out_buf.getvalue() + err_buf.getvalue())

        # Empty string PUT clears the key
        c_clr1, _, r_clr1 = self._req("PUT", "/api/aux/world/next-note", {"note": "   "}, headers=hdrs)
        self.assertEqual(c_clr1, 200)
        self.assertTrue(json.loads(r_clr1)["cleared"])
        self.assertEqual(self.app.db.get_meta("world_next_time_note", ""), "")

        # Set then DELETE clears the key cleanly
        self._req("PUT", "/api/aux/world/next-note", {"note": "Craft enchanted pickaxe"}, headers=hdrs)
        c_del, _, r_del = self._req("DELETE", "/api/aux/world/next-note", headers=hdrs)
        self.assertEqual(c_del, 200)
        self.assertEqual(json.loads(r_del)["note"], "")
        self.assertIsNone(json.loads(r_del)["updated_at"])
        self.assertEqual(self.app.db.get_meta("world_next_time_note", ""), "")

    def test_03_r23d_takeout_5_json_contract_invariant(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}

        self._req("PUT", "/api/aux/world/next-note", {"note": "Feed wolves in cherry valley"}, headers=hdrs)

        ct, _, zbytes = self._req("POST", "/api/aux/takeout", {}, headers=hdrs)
        self.assertEqual(ct, 200)
        with zipfile.ZipFile(io.BytesIO(zbytes), "r") as zf:
            json_files = sorted(n for n in zf.namelist() if n.endswith(".json"))
        self.assertEqual(
            json_files,
            [
                "badges/milestones.json",
                "vault/index.json",
                "world/coords-active.json",
                "world/coords-archived.json",
                "youtube/projects.json",
            ],
        )

        vhdrs = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf, "Content-Type": "application/zip"}
        cv, _, rv = self._req("POST", "/api/aux/takeout/verify", zbytes, headers=vhdrs)
        self.assertEqual(cv, 200)
        dv = json.loads(rv)
        self.assertTrue(dv["ok"])
        self.assertEqual(dv["valid_json_count"], 5)
        self.assertEqual(dv["checksum_status"], "verified")


if __name__ == "__main__":
    unittest.main()
