"""Round 5 feature & security tests: R5-POLISH atomic O_NOFOLLOW overlay rollback & R5-C cowrite-lyrics."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import struct
import tempfile
import threading
import unittest
from unittest import mock
import urllib.error
import urllib.request
import zlib

from aux_app import VERSION
from aux_app.auth import hash_pin
from aux_app.config import load_config
from aux_app.server import create_server


def make_1280x720_png() -> bytes:
    def chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    row = b"\x00" + (b"\x1c\x16\x30" * 1280)
    ihdr = struct.pack(">IIBBBBB", 1280, 720, 8, 2, 0, 0, 0)
    idat = zlib.compress(row * 720, level=1)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


class Round5FeaturesTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.media_dir = root / "media"
        self.static_dir = root / "static"
        self.static_dir.mkdir(parents=True)
        (self.static_dir / "index.html").write_text("<html><body>AUX R5 Test</body></html>", encoding="utf-8")

        self.pin_file = root / "pin.json"
        self.pin_file.write_text(json.dumps(hash_pin("4242", iterations=10000)), encoding="utf-8")
        self.env_file = root / "empty.env"
        self.env_file.write_text("", encoding="utf-8")

        self.cfg = load_config(
            {
                "AUX_ENV_FILE": str(self.env_file),
                "AUX_BIND_HOST": "127.0.0.1",
                "AUX_BIND_PORT": "0",
                "AUX_DB_PATH": str(root / "aux.db"),
                "AUX_MEDIA_DIR": str(self.media_dir),
                "AUX_STATIC_DIR": str(self.static_dir),
                "AUX_PIN_FILE": str(self.pin_file),
                "AUX_THALADEX_URL": "http://127.0.0.1:19999",
                "AUX_NOD_URL": "http://127.0.0.1:19994",
                "AUX_NOD_TOKEN_FILE": str(root / "no_nod_tok"),
                "AUX_CODEX_BIN": str(root / "no_codex"),
                "AUX_LOCAL_LLM_URL": "http://127.0.0.1:19998/v1/chat/completions",
                "AUX_LOCAL_LLM_KEY_FILE": str(root / "no_llm_key"),
                "DIFFUSER_URL": "http://127.0.0.1:19997",
                "DIFFUSER_POWERD_URL": "http://127.0.0.1:19996",
                "DIFFUSER_POWERD_BEARER_FILE": str(root / "no_powerd_key"),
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

    def _unlock(self) -> str:
        _, _, raw = self._req("GET", "/api/aux/auth/challenge")
        ch = json.loads(raw)
        code, _, u_raw = self._req(
            "POST",
            "/api/aux/auth/unlock",
            {"pin": "4242", "nonce": ch["nonce"], "csrf_token": ch["csrf_token"]},
        )
        self.assertEqual(code, 200)
        return json.loads(u_raw)["session_id"]

    def test_01_health_reports_version_2_5_0(self) -> None:
        code, _, raw = self._req("GET", "/api/health")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw)["version"], VERSION)

    def test_02_r5polish_overlay_write_failure_rolls_back_temp_and_keeps_original(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        cover_id, cover_dir = self.app.vault.create_item_dir()
        orig = make_1280x720_png()
        (cover_dir / "thumb.png").write_bytes(orig)
        self.app.vault.register_item(item_id=cover_id, kind="thumbnail", title="Original Cover", formats=["png"])

        b64 = base64.b64encode(orig).decode("ascii")
        with mock.patch("os.replace", side_effect=OSError("disk full simulated")):
            code, _, raw = self._req(
                "POST",
                f"/api/aux/vault/{cover_id}/overlay-thumb",
                {"png_base64": b64, "overlay_text": "BOSS FIGHT!"},
                headers=hdrs,
            )
        self.assertEqual(code, 500)
        self.assertEqual(json.loads(raw)["error"], "write_failed")
        # Original intact, zero leftover tmp_overlay files or orphan directories
        self.assertEqual((cover_dir / "thumb.png").read_bytes(), orig)
        self.assertEqual([p.name for p in self.media_dir.iterdir()], [cover_id])

    def test_03_r5c_cowrite_lyrics_auth_gpt6_luna_and_fallback(self) -> None:
        # Unauth -> 401 0-byte body
        cu, _, ru = self._req("POST", "/api/aux/studio/cowrite-lyrics", {"about": "test", "vibe": "rock"})
        self.assertEqual(cu, 401)
        self.assertEqual(ru, b"")

        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}

        # Mocked gpt-6-luna reply with ACE-Step tags (never dispatches GPU!)
        self.app.brain.call_best_llm = lambda s, u: (
            "[Verse 1]\nSneaking past the Warden in the dark\n\n[Chorus]\nMyCraft legend spark!",
            "gpt-6-luna",
        )
        c1, _, r1 = self._req(
            "POST",
            "/api/aux/studio/cowrite-lyrics",
            {"about": "escaping the Warden", "vibe": "Chiptune Boss"},
            headers=hdrs,
        )
        self.assertEqual(c1, 200)
        d1 = json.loads(r1)
        self.assertEqual(d1["source"], "gpt-6-luna")
        self.assertIn("[Verse 1]", d1["lyrics"])
        self.assertIn("[Chorus]", d1["lyrics"])
        self.assertNotIn("\u2014", d1["lyrics"])
        # Confirm zero studio jobs were auto-dispatched
        self.assertEqual(self.app.studio.list_jobs()["jobs"], [])

        # Fallback when LLM unavailable
        self.app.brain.call_best_llm = lambda s, u: (None, "starter")
        c2, _, r2 = self._req(
            "POST",
            "/api/aux/studio/cowrite-lyrics",
            {"about": "building a sky base", "vibe": "Chill Lo-Fi"},
            headers=hdrs,
        )
        self.assertEqual(c2, 200)
        d2 = json.loads(r2)
        self.assertEqual(d2["source"], "starter")
        self.assertIn("[Verse 1]", d2["lyrics"])
        self.assertIn("[Chorus]", d2["lyrics"])

    def test_04_r5c_cowrite_lyrics_remix_of_id_and_kid_safe_block(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        item_id, item_dir = self.app.vault.create_item_dir()
        (item_dir / "track.mp3").write_bytes(b"MP3")
        self.app.vault.register_item(
            item_id=item_id,
            kind="vocal_song",
            title="Warden Escape",
            sounds_like="Chiptune Boss",
            about="escaping the Warden",
            formats=["mp3"],
        )

        self.app.brain.call_best_llm = lambda s, u: (None, "starter")
        c_rmx, _, r_rmx = self._req(
            "POST",
            "/api/aux/studio/cowrite-lyrics",
            {"about": "victory sprint", "vibe": "Arcade Synthwave", "remix_of_id": item_id},
            headers=hdrs,
        )
        self.assertEqual(c_rmx, 200)
        d_rmx = json.loads(r_rmx)
        self.assertIn("Warden Escape", d_rmx["remix_prompt"])
        self.assertIn("Arcade Synthwave", d_rmx["remix_prompt"])

        # Kid-safe block on unsafe input
        c_bad, _, r_bad = self._req(
            "POST",
            "/api/aux/studio/cowrite-lyrics",
            {"about": "fucking crazy song", "vibe": "Rock"},
            headers=hdrs,
        )
        self.assertEqual(c_bad, 400)
        self.assertTrue(json.loads(r_bad)["blocked"])


if __name__ == "__main__":
    unittest.main()
