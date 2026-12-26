"""Tests for public-safe first-boot PIN bootstrap and 3-step Studio Onboarding Wizard."""

from __future__ import annotations

import http.client
import json
from pathlib import Path
import stat
import tempfile
import threading
import unittest

from aux_app.config import load_config
from aux_app.onboarding import setup_token_path
from aux_app.server import create_server


class TestOnboardingPublic(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="aux-pub-ob-")
        base = Path(self.tmp.name)
        self.cfg = load_config(
            {
                "AUX_ENV_FILE": str(base / "missing.env"),
                "AUX_BIND_HOST": "127.0.0.1",
                "AUX_BIND_PORT": "0",
                "AUX_DB_PATH": str(base / "aux.db"),
                "AUX_MEDIA_DIR": str(base / "media"),
                "AUX_STATIC_DIR": str(Path(__file__).resolve().parent.parent / "static"),
                "AUX_PIN_FILE": str(base / "etc" / "pin.json"),
                "AUX_ALLOW_INSECURE_COOKIE": "1",
                "AUX_SESSION_SECRET": "test-onboarding-secret-123456",
            }
        )
        self.server, self.app = create_server(self.cfg, start_reaper=False)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.app.close()
        self.tmp.cleanup()

    def _req(self, method: str, path: str, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        hdrs = dict(headers or {})
        payload = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=payload, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read()
        resp_hdrs = {k.lower(): v for k, v in resp.getheaders()}
        conn.close()
        return resp.status, resp_hdrs, raw

    def _challenge(self):
        code, _, raw = self._req("GET", "/api/aux/auth/challenge")
        self.assertEqual(code, 200)
        return json.loads(raw.decode("utf-8"))

    def test_first_boot_requires_setup_token_when_proxied(self) -> None:
        ch = self._challenge()
        self.assertTrue(ch["setup_required"])
        tok_path = setup_token_path(self.cfg)
        self.assertTrue(tok_path.is_file())
        self.assertEqual(stat.S_IMODE(tok_path.stat().st_mode), 0o600)

        code, _, raw = self._req(
            "POST",
            "/api/aux/auth/bootstrap-pin",
            body={
                "pin": "4321",
                "confirm_pin": "4321",
                "nonce": ch["nonce"],
                "csrf_token": ch["csrf_token"],
            },
            headers={"CF-Connecting-IP": "198.51.100.42"},
        )
        self.assertEqual(code, 403)
        data = json.loads(raw.decode("utf-8"))
        self.assertEqual(data["error"], "setup_token_required")
        self.assertFalse(self.cfg.pin_file.exists())

    def test_bootstrap_with_token_creates_0600_pin_and_blocks_replay(self) -> None:
        ch = self._challenge()
        tok = setup_token_path(self.cfg).read_text(encoding="utf-8").strip()
        code, hdrs, raw = self._req(
            "POST",
            "/api/aux/auth/bootstrap-pin",
            body={
                "pin": "2468",
                "confirm_pin": "2468",
                "nonce": ch["nonce"],
                "csrf_token": ch["csrf_token"],
                "setup_token": tok,
            },
            headers={"CF-Connecting-IP": "198.51.100.43"},
        )
        self.assertEqual(code, 200)
        data = json.loads(raw.decode("utf-8"))
        self.assertTrue(data["authenticated"])
        self.assertTrue(data["onboarding_required"])
        self.assertIn("set-cookie", hdrs)
        self.assertTrue(self.cfg.pin_file.is_file())
        self.assertEqual(stat.S_IMODE(self.cfg.pin_file.stat().st_mode), 0o600)
        self.assertFalse(setup_token_path(self.cfg).exists())

        ch2 = self._challenge()
        self.assertFalse(ch2["setup_required"])
        code2, _, raw2 = self._req(
            "POST",
            "/api/aux/auth/bootstrap-pin",
            body={
                "pin": "9999",
                "confirm_pin": "9999",
                "nonce": ch2["nonce"],
                "csrf_token": ch2["csrf_token"],
            },
        )
        self.assertEqual(code2, 409)
        self.assertEqual(json.loads(raw2.decode("utf-8"))["error"], "already_initialized")

    def test_default_loopback_requires_token_and_csrf_onboarding_profile(self) -> None:
        ch0 = self._challenge()
        self.assertTrue(ch0["setup_token_required"])
        code0, _, raw0 = self._req(
            "POST",
            "/api/aux/auth/bootstrap-pin",
            body={
                "pin": "1357",
                "confirm_pin": "1357",
                "nonce": ch0["nonce"],
                "csrf_token": ch0["csrf_token"],
            },
        )
        self.assertEqual(code0, 403)
        self.assertEqual(json.loads(raw0.decode("utf-8"))["error"], "setup_token_required")

        ch = self._challenge()
        tok = setup_token_path(self.cfg).read_text(encoding="utf-8").strip()
        code, _, raw = self._req(
            "POST",
            "/api/aux/auth/bootstrap-pin",
            body={
                "pin": "1357",
                "confirm_pin": "1357",
                "nonce": ch["nonce"],
                "csrf_token": ch["csrf_token"],
                "setup_token": tok,
            },
        )
        self.assertEqual(code, 200)
        auth = json.loads(raw.decode("utf-8"))
        sid = auth["session_id"]
        csrf = auth["csrf_token"]

        # Cookie-authenticated without CSRF -> 403
        code_no_csrf, _, _ = self._req(
            "POST",
            "/api/aux/onboarding/profile",
            body={"creator_name": "Alex"},
            headers={"Cookie": f"aux_session={sid}"},
        )
        self.assertEqual(code_no_csrf, 403)

        # Wrong CSRF -> 403
        code_bad_csrf, _, _ = self._req(
            "POST",
            "/api/aux/onboarding/profile",
            body={"creator_name": "Alex"},
            headers={"Cookie": f"aux_session={sid}", "X-CSRF-Token": "wrong-token"},
        )
        self.assertEqual(code_bad_csrf, 403)

        # With CSRF -> saves sanitized profile, ignores spoofed allow_public, clamps bad ports
        code_ok, _, raw_ok = self._req(
            "POST",
            "/api/aux/onboarding/profile",
            body={
                "creator_name": "Alex\n\t",
                "channel_name": "Alex Plays",
                "guardian_label": "Coach",
                "world_name": "SkyRealm SMP",
                "mc_host": "sky.example.test",
                "mc_java_port": 99999,
                "mc_bedrock_port": 19133,
                "spawn_coords": "12, 72, -8",
                "retention_days": 14,
                "allow_public": True,
            },
            headers={"X-Aux-Session": sid, "X-CSRF-Token": csrf},
        )
        self.assertEqual(code_ok, 200)
        saved = json.loads(raw_ok.decode("utf-8"))
        self.assertFalse(saved["onboarding_required"])
        p = saved["profile"]
        self.assertEqual(p["creator_name"], "Alex")
        self.assertEqual(p["channel_name"], "Alex Plays")
        self.assertEqual(p["world_name"], "SkyRealm SMP")
        self.assertEqual(p["mc_host"], "sky.example.test")
        self.assertEqual(p["mc_java_port"], 25565)
        self.assertEqual(p["mc_bedrock_port"], 19133)
        self.assertEqual(p["retention_days"], 14)
        self.assertNotIn("allow_public", p)

        # Session hydrates profile cleanly
        code_s, _, raw_s = self._req("GET", "/api/aux/session", headers={"X-Aux-Session": sid})
        self.assertEqual(code_s, 200)
        sess = json.loads(raw_s.decode("utf-8"))
        self.assertFalse(sess["onboarding_required"])
        self.assertEqual(sess["profile"]["world_name"], "SkyRealm SMP")

        # Reject invalid host containing URL scheme
        code_h, _, raw_h = self._req(
            "POST",
            "/api/aux/onboarding/profile",
            body={"mc_host": "https://evil.example.test/x"},
            headers={"X-Aux-Session": sid, "X-CSRF-Token": csrf},
        )
        self.assertEqual(code_h, 200)
        self.assertEqual(json.loads(raw_h.decode("utf-8"))["profile"]["mc_host"], "sky.example.test")
