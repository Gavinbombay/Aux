"""Round 9 feature & security tests: R9-F Pin Episode Idea -> isolated youtube_channel (:18643) layer."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock
import urllib.error
import urllib.request

from aux_app import VERSION
from aux_app.auth import hash_pin
from aux_app.config import load_config
from aux_app.server import create_server


class Round9FeaturesTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.media_dir = self.root / "media"
        self.static_dir = self.root / "static"
        self.static_dir.mkdir(parents=True)
        (self.static_dir / "index.html").write_text("<html><body>AUX R9 Test</body></html>", encoding="utf-8")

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

    def _req(self, method: str, path: str, body: dict | None = None, headers: dict | None = None):
        hdrs = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        req = urllib.request.Request(f"{self.base_url}{path}", data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20.0) as resp:
                return resp.status, dict(resp.headers.items()), resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers.items()), exc.read()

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

    def test_01_r9f_unauth_csrf_and_version(self) -> None:
        code, _, raw = self._req("GET", "/api/health")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw)["version"], VERSION)

        # Unauth -> 401 0-byte body
        for method, path in (
            ("POST", "/api/aux/youtube/pin-idea"),
            ("DELETE", "/api/aux/youtube/pin-idea/mem_1234567890ab?confirm=true"),
        ):
            c, _, b = self._req(method, path, {"text": "test"} if method == "POST" else None)
            self.assertEqual(c, 401)
            self.assertEqual(b, b"")

        sid, csrf = self._unlock()
        # Cookie-only without CSRF -> 403
        c1, _, r1 = self._req(
            "POST",
            "/api/aux/youtube/pin-idea",
            {"text": "Sky base finale"},
            headers={"Cookie": f"aux_session={sid}"},
        )
        self.assertEqual(c1, 403)
        self.assertEqual(json.loads(r1)["error"], "csrf_required")

        # Wrong CSRF -> 403
        c2, _, r2 = self._req(
            "POST",
            "/api/aux/youtube/pin-idea",
            {"text": "Sky base finale"},
            headers={"Cookie": f"aux_session={sid}", "X-CSRF-Token": "wrong"},
        )
        self.assertEqual(c2, 403)
        self.assertEqual(json.loads(r2)["error"], "invalid_csrf")

        # DELETE cookie-only without CSRF -> 403
        c3, _, r3 = self._req(
            "DELETE",
            "/api/aux/youtube/pin-idea/mem_1234567890ab?confirm=true",
            headers={"Cookie": f"aux_session={sid}"},
        )
        self.assertEqual(c3, 403)
        self.assertEqual(json.loads(r3)["error"], "csrf_required")

    def test_02_r9f_pin_dedupe_continuity_and_confirm_delete(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}

        # 1. Pin new idea -> 201 duplicate=False
        c1, _, r1 = self._req(
            "POST",
            "/api/aux/youtube/pin-idea",
            {"text": "Beat the Warden using only snowballs", "episode_tag": "Ep 5", "kind": "idea"},
            headers=hdrs,
        )
        self.assertEqual(c1, 201)
        d1 = json.loads(r1)
        self.assertTrue(d1["ok"])
        self.assertFalse(d1["duplicate"])
        item_id = d1["item"]["id"]
        self.assertEqual(d1["item"]["layer"], "youtube_channel")
        self.assertEqual(d1["item"]["statement"], "[Ep 5] Beat the Warden using only snowballs")

        # 2. Case-insensitive duplicate -> 200 duplicate=True without calling add_memory again!
        with mock.patch.object(self.app.memory, "add_memory", side_effect=AssertionError("Must not spam add_memory on duplicate")):
            c2, _, r2 = self._req(
                "POST",
                "/api/aux/youtube/pin-idea",
                {"text": "BEAT THE WARDEN USING ONLY SNOWBALLS", "episode_tag": "ep 5"},
                headers=hdrs,
            )
        self.assertEqual(c2, 200)
        d2 = json.loads(r2)
        self.assertTrue(d2["ok"])
        self.assertTrue(d2["duplicate"])
        self.assertEqual(d2["item"]["id"], item_id)

        # 3. Appears in GET /api/aux/youtube/continuity with can_forget=True
        cc, _, rc = self._req("GET", "/api/aux/youtube/continuity", headers=hdrs)
        self.assertEqual(cc, 200)
        facts = json.loads(rc)["facts"]
        matched = [f for f in facts if f["id"] == item_id]
        self.assertEqual(len(matched), 1)
        self.assertTrue(matched[0]["can_forget"])

        # 4. DELETE without confirm=true -> 400 confirm_required
        cd0, _, rd0 = self._req("DELETE", f"/api/aux/youtube/pin-idea/{item_id}", headers=hdrs)
        self.assertEqual(cd0, 400)
        self.assertEqual(json.loads(rd0)["error"], "confirm_required")

        # 5. DELETE with confirm=true -> 200 deleted=True
        cd1, _, rd1 = self._req("DELETE", f"/api/aux/youtube/pin-idea/{item_id}?confirm=true", headers=hdrs)
        self.assertEqual(cd1, 200)
        dd1 = json.loads(rd1)
        self.assertTrue(dd1["deleted"])
        self.assertEqual(dd1["layer"], "youtube_channel")

        # 6. Gone from continuity; re-pinning creates a fresh 201 item
        cc2, _, rc2 = self._req("GET", "/api/aux/youtube/continuity", headers=hdrs)
        self.assertFalse(any(f["id"] == item_id for f in json.loads(rc2)["facts"]))

        c3, _, r3 = self._req(
            "POST",
            "/api/aux/youtube/pin-idea",
            {"text": "Beat the Warden using only snowballs", "episode_tag": "Ep 5"},
            headers=hdrs,
        )
        self.assertEqual(c3, 201)
        self.assertFalse(json.loads(r3)["duplicate"])

    def test_03_r9f_layer_isolation_blocks_other_layers_delete(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"X-Aux-Session": sid, "X-CSRF-Token": csrf}

        # Add a memory in creator_profile (NOT youtube_channel)
        c_add, r_add = self.app.memory.add_memory("creator_profile", "My favorite biome is Cherry Grove")
        self.assertEqual(c_add, 201)
        profile_id = r_add["item"]["id"]

        # DELETE via /api/aux/youtube/pin-idea/<id> must refuse (404) and keep creator_profile intact!
        c_del, _, r_del = self._req("DELETE", f"/api/aux/youtube/pin-idea/{profile_id}?confirm=true", headers=hdrs)
        self.assertEqual(c_del, 404)
        self.assertEqual(json.loads(r_del)["error"], "not_found")

        # Confirm creator_profile item is still active
        mem_list = self.app.memory.list_memories(layer_filter="creator_profile")["items"]
        self.assertTrue(any(m["id"] == profile_id for m in mem_list))

        # Confirm isolated Thaladex URL never points to operator :18640
        self.assertNotIn("18640", self.app.cfg.thaladex_url)

    def test_04_r9f_kid_safe_length_cap_and_scrubbing(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"X-Aux-Session": sid, "X-CSRF-Token": csrf}

        # Over 280 chars -> 400 invalid_text
        c_long, _, r_long = self._req("POST", "/api/aux/youtube/pin-idea", {"text": "A" * 281}, headers=hdrs)
        self.assertEqual(c_long, 400)
        self.assertEqual(json.loads(r_long)["error"], "invalid_text")

        # Too short -> 400
        c_short, _, r_short = self._req("POST", "/api/aux/youtube/pin-idea", {"text": "x"}, headers=hdrs)
        self.assertEqual(c_short, 400)
        self.assertEqual(json.loads(r_short)["error"], "invalid_text")

        # Unsafe profanity -> 400 blocked=True
        c_bad, _, r_bad = self._req("POST", "/api/aux/youtube/pin-idea", {"text": "fucking insane boss fight"}, headers=hdrs)
        self.assertEqual(c_bad, 400)
        self.assertTrue(json.loads(r_bad)["blocked"])

        # Scrubs CR/LF, dashes, private IP, MAC, and Unix paths
        dirty = "Episode\r\nNote\u2014check 10.255.0.250 aa:bb:cc:dd:ee:ff /opt/app/aux-studio/secret win!"
        c_sc, _, r_sc = self._req("POST", "/api/aux/youtube/pin-idea", {"text": dirty}, headers=hdrs)
        self.assertEqual(c_sc, 201)
        stmt = json.loads(r_sc)["item"]["statement"]
        for forbidden in ("\r", "\n", "\u2014", "\u2013", "10.255.0.250", "aa:bb:cc:dd:ee:ff", "/opt/app/"):
            self.assertNotIn(forbidden, stmt)
        self.assertIn("Episode", stmt)
        self.assertIn("win!", stmt)


if __name__ == "__main__":
    unittest.main()
