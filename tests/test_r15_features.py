"""Round 15 tests: R15-C Cache-Control + Pragma no-cache headers on /, /index.html, /sw.js, /manifest.json."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from aux_app import VERSION
from aux_app.auth import hash_pin
from aux_app.config import load_config
from aux_app.server import create_server


class Round15FeaturesTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.media_dir = self.root / "media"
        self.static_dir = self.root / "static"
        self.static_dir.mkdir(parents=True)
        (self.static_dir / "index.html").write_text("<html><body>AUX R15 Test</body></html>", encoding="utf-8")
        (self.static_dir / "sw.js").write_text("const CACHE = 'aux-studio-35';\n", encoding="utf-8")
        (self.static_dir / "manifest.json").write_text('{"name":"AUX"}\n', encoding="utf-8")
        (self.static_dir / "styles.css").write_text("body { color: white; }\n", encoding="utf-8")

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

    def _req(self, method: str, path: str, headers: dict | None = None):
        req = urllib.request.Request(f"{self.base_url}{path}", headers=dict(headers or {}), method=method)
        try:
            with urllib.request.urlopen(req, timeout=15.0) as resp:
                return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()

    def test_01_r15c_nocache_headers_on_shell_sw_manifest_and_version(self) -> None:
        ch, _, rh = self._req("GET", "/api/health")
        self.assertEqual(ch, 200)
        self.assertEqual(json.loads(rh)["version"], VERSION)

        for route in ("/", "/index.html", "/sw.js", "/manifest.json"):
            for method in ("GET", "HEAD"):
                code, hdrs, _ = self._req(method, route)
                self.assertEqual(code, 200, f"{method} {route} failed")
                self.assertEqual(
                    hdrs.get("cache-control"),
                    "no-cache, no-store, must-revalidate",
                    f"{method} {route} missing strict Cache-Control",
                )
                self.assertEqual(
                    hdrs.get("pragma"),
                    "no-cache",
                    f"{method} {route} missing Pragma: no-cache",
                )

        # Range 206 on /sw.js also carries no-cache headers
        cr, hr, br = self._req("GET", "/sw.js", headers={"Range": "bytes=0-10"})
        self.assertEqual(cr, 206)
        self.assertEqual(len(br), 11)
        self.assertEqual(hr.get("cache-control"), "no-cache, no-store, must-revalidate")
        self.assertEqual(hr.get("pragma"), "no-cache")

        # Versioned asset continues serving cleanly without no-store override
        cs, hs, bs = self._req("GET", "/styles.css?v=35")
        self.assertEqual(cs, 200)
        self.assertIn(b"color: white", bs)
        self.assertIsNone(hs.get("cache-control"))
        self.assertIsNone(hs.get("pragma"))


if __name__ == "__main__":
    unittest.main()
