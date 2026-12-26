"""Round 11 feature & security tests: R11-A MyCraft World Journal & R11-D YouTube Chapters Validator."""

from __future__ import annotations

import io
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
import zlib

from aux_app import VERSION
from aux_app.auth import hash_pin
from aux_app.config import load_config
from aux_app.server import create_server


def make_png(width: int, height: int) -> bytes:
    def chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    row = b"\x00" + (b"\x1c\x16\x30" * width)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(row * height, level=1)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def make_test_wav_and_mp3(dest_dir: Path, dur: float = 1.0) -> None:
    wav_path = dest_dir / "track.wav"
    mp3_path = dest_dir / "track.mp3"
    subprocess.run(
        [
            "/usr/bin/ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={dur}",
            "-ar",
            "44100",
            "-ac",
            "2",
            str(wav_path),
        ],
        shell=False,
        check=True,
        timeout=20,
    )
    subprocess.run(
        [
            "/usr/bin/ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(wav_path),
            "-c:a",
            "libmp3lame",
            "-b:a",
            "128k",
            str(mp3_path),
        ],
        shell=False,
        check=True,
        timeout=20,
    )


class Round11FeaturesTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.media_dir = self.root / "media"
        self.static_dir = self.root / "static"
        self.static_dir.mkdir(parents=True)
        (self.static_dir / "index.html").write_text("<html><body>AUX R11 Test</body></html>", encoding="utf-8")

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
            with urllib.request.urlopen(req, timeout=25.0) as resp:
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

    def test_01_r11_unauth_csrf_and_version(self) -> None:
        code, _, raw = self._req("GET", "/api/health")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw)["version"], VERSION)

        for method, path, body in (
            ("GET", "/api/aux/world/coords", None),
            ("POST", "/api/aux/world/coords", {"label": "Base", "dimension": "overworld", "x": 0, "y": 64, "z": 0}),
            ("PUT", "/api/aux/world/coords/wg_1234567890", {"expected_revision": 1}),
            ("POST", "/api/aux/youtube/projects/yt_1234567890/chapters", {"chapters": []}),
        ):
            c, _, b = self._req(method, path, body)
            self.assertEqual(c, 401)
            self.assertEqual(b, b"")

        sid, csrf = self._unlock()
        # Cookie-only without CSRF -> 403
        c1, _, r1 = self._req(
            "POST",
            "/api/aux/world/coords",
            {"label": "Base", "dimension": "overworld", "x": 100, "y": 70, "z": -200},
            headers={"Cookie": f"aux_session={sid}"},
        )
        self.assertEqual(c1, 403)
        self.assertEqual(json.loads(r1)["error"], "csrf_required")

        c2, _, r2 = self._req(
            "POST",
            "/api/aux/youtube/projects/yt_1234567890/chapters",
            {"chapters": []},
            headers={"Cookie": f"aux_session={sid}", "X-CSRF-Token": "wrong"},
        )
        self.assertEqual(c2, 403)
        self.assertEqual(json.loads(r2)["error"], "invalid_csrf")

    def test_02_r11a_world_coords_crud_portal_twin_history_and_409_cas(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}

        # Create Overworld base (verify floor division portal twin for negative coords!)
        c1, _, r1 = self._req(
            "POST",
            "/api/aux/world/coords",
            {
                "label": "Cherry Blossom Castle",
                "dimension": "overworld",
                "x": 160,
                "y": 82,
                "z": -9,
                "tag": "base",
                "notes": "Main\r\nstorage\u2014safe 10.255.0.250 /opt/app/secret",
            },
            headers=hdrs,
        )
        self.assertEqual(c1, 201)
        e1 = json.loads(r1)["entry"]
        gid = e1["entry_group_id"]
        self.assertEqual(e1["revision"], 1)
        self.assertEqual(e1["portal_twin"], {"dimension": "nether", "x": 20, "z": -2})
        self.assertNotIn("10.255.0.250", e1["notes"])
        self.assertNotIn("/opt/app/", e1["notes"])
        self.assertNotIn("\u2014", e1["notes"])

        # Create Nether portal (verify x8 twin) and End island (twin is None)
        c_n, _, r_n = self._req(
            "POST",
            "/api/aux/world/coords",
            {"label": "Blaze Highway Hub", "dimension": "nether", "x": 12, "y": 115, "z": -4, "tag": "portal"},
            headers=hdrs,
        )
        self.assertEqual(c_n, 201)
        self.assertEqual(json.loads(r_n)["entry"]["portal_twin"], {"dimension": "overworld", "x": 96, "z": -32})

        c_e, _, r_e = self._req(
            "POST",
            "/api/aux/world/coords",
            {"label": "End City Ship", "dimension": "end", "x": 1200, "y": 90, "z": -850, "tag": "boss"},
            headers=hdrs,
        )
        self.assertEqual(c_e, 201)
        self.assertIsNone(json.loads(r_e)["entry"]["portal_twin"])

        # Move base using valid expected_updated_at -> revision 2, revision 1 preserved in history!
        old_ts = e1["updated_at_ts"]
        c2, _, r2 = self._req(
            "PUT",
            f"/api/aux/world/coords/{gid}",
            {"expected_updated_at": old_ts, "x": 240, "y": 95, "z": -16, "notes": "Moved up the mountain"},
            headers=hdrs,
        )
        self.assertEqual(c2, 200)
        e2 = json.loads(r2)["entry"]
        self.assertEqual(e2["revision"], 2)
        self.assertEqual((e2["x"], e2["y"], e2["z"]), (240, 95, -16))
        self.assertEqual(len(e2["history"]), 1)
        self.assertEqual(e2["history"][0]["revision"], 1)
        self.assertEqual((e2["history"][0]["x"], e2["history"][0]["z"]), (160, -9))

        # Stale CAS update with old_ts -> 409 conflict returning current head!
        c_conf, _, r_conf = self._req(
            "PUT",
            f"/api/aux/world/coords/{gid}",
            {"expected_updated_at": old_ts, "x": 999, "y": 70, "z": 999},
            headers=hdrs,
        )
        self.assertEqual(c_conf, 409)
        d_conf = json.loads(r_conf)
        self.assertEqual(d_conf["error"], "conflict")
        self.assertEqual(d_conf["current"]["revision"], 2)
        self.assertEqual(d_conf["current"]["x"], 240)

        # GET with dimension/tag filter + include_history=1
        cg, _, rg = self._req("GET", "/api/aux/world/coords?dimension=overworld&tag=base&include_history=1", headers=hdrs)
        self.assertEqual(cg, 200)
        dg = json.loads(rg)
        self.assertEqual(len(dg["entries"]), 1)
        self.assertEqual(dg["entries"][0]["revision"], 2)
        self.assertEqual(len(dg["entries"][0]["history"]), 1)

    def test_03_r11a_world_coords_strict_bounds_and_kid_safe(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"X-Aux-Session": sid, "X-CSRF-Token": csrf}

        for bad_body, expected_err in (
            ({"label": "Too Far", "dimension": "overworld", "x": 30000001, "y": 64, "z": 0}, "invalid_coords"),
            ({"label": "Too Low", "dimension": "overworld", "x": 0, "y": -65, "z": 0}, "invalid_coords"),
            ({"label": "Too High", "dimension": "overworld", "x": 0, "y": 321, "z": 0}, "invalid_coords"),
            ({"label": "Float X", "dimension": "overworld", "x": 12.5, "y": 64, "z": 0}, "invalid_coords"),
            ({"label": "Bool Y", "dimension": "overworld", "x": 0, "y": True, "z": 0}, "invalid_coords"),
            ({"label": "Bad Dim", "dimension": "aether", "x": 0, "y": 64, "z": 0}, "invalid_dimension"),
            ({"label": "Bad Tag", "dimension": "overworld", "x": 0, "y": 64, "z": 0, "tag": "hack"}, "invalid_tag"),
        ):
            c, _, r = self._req("POST", "/api/aux/world/coords", bad_body, headers=hdrs)
            self.assertEqual(c, 400, f"Payload {bad_body} got {c}: {r}")
            self.assertEqual(json.loads(r)["error"], expected_err)

        # Kid-safe block
        c_prof, _, r_prof = self._req(
            "POST",
            "/api/aux/world/coords",
            {"label": "fucking secret base", "dimension": "overworld", "x": 10, "y": 64, "z": 10},
            headers=hdrs,
        )
        self.assertEqual(c_prof, 400)
        self.assertTrue(json.loads(r_prof)["blocked"])

    def test_04_r11d_youtube_chapters_validation_and_drop_kit_readme(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}

        cp, _, rp = self._req("POST", "/api/aux/youtube/projects", {"title": "Warden Speedrun"}, headers=hdrs)
        self.assertEqual(cp, 201)
        pid = json.loads(rp)["project"]["id"]

        # Reject < 3 chapters
        c_lt3, _, _ = self._req(
            "POST",
            f"/api/aux/youtube/projects/{pid}/chapters",
            {"chapters": ["00:00 Intro", "00:15 Boss"]},
            headers=hdrs,
        )
        self.assertEqual(c_lt3, 400)

        # Reject first chapter != 00:00
        c_nz, _, _ = self._req(
            "POST",
            f"/api/aux/youtube/projects/{pid}/chapters",
            {"chapters": ["00:05 Intro", "00:20 Mid", "00:40 End"]},
            headers=hdrs,
        )
        self.assertEqual(c_nz, 400)

        # Reject < 10s gap
        c_gap, _, _ = self._req(
            "POST",
            f"/api/aux/youtube/projects/{pid}/chapters",
            {"chapters": ["00:00 Intro", "00:09 Too Soon", "00:30 End"]},
            headers=hdrs,
        )
        self.assertEqual(c_gap, 400)

        # Reject final chapter < 10s before known duration_secs
        c_end, _, r_end = self._req(
            "POST",
            f"/api/aux/youtube/projects/{pid}/chapters",
            {"chapters": ["00:00 Intro", "00:15 Cave", "00:35 Finale"], "duration_secs": 40},
            headers=hdrs,
        )
        self.assertEqual(c_end, 400)
        self.assertEqual(json.loads(r_end)["rules"]["end_gap_status"], "failed")

        # Reject unsafe chapter title
        c_bad, _, r_bad = self._req(
            "POST",
            f"/api/aux/youtube/projects/{pid}/chapters",
            {"chapters": ["00:00 Intro", "00:15 fucking trap", "00:30 Escape"]},
            headers=hdrs,
        )
        self.assertEqual(c_bad, 400)
        self.assertTrue(json.loads(r_bad)["blocked"])

        # Valid chapters with unknown duration -> 200, end_gap_status="unverified"
        c_unv, _, r_unv = self._req(
            "POST",
            f"/api/aux/youtube/projects/{pid}/chapters",
            {
                "chapters": [
                    {"time": "00:00", "title": "Intro\u2014Start"},
                    {"seconds": 15, "title": "Deep Dark Portal"},
                    {"time": "00:35", "title": "Warden Escape"},
                ]
            },
            headers=hdrs,
        )
        self.assertEqual(c_unv, 200)
        d_unv = json.loads(r_unv)
        self.assertEqual(d_unv["end_gap_status"], "unverified")
        self.assertEqual(d_unv["chapters"], ["00:00 Intro - Start", "00:15 Deep Dark Portal", "00:35 Warden Escape"])

        # Valid chapters with known duration_secs=60 -> 200, end_gap_status="verified"
        c_ver, _, r_ver = self._req(
            "POST",
            f"/api/aux/youtube/projects/{pid}/chapters",
            {"chapters": ["00:00 Intro", "00:15 Deep Dark", "00:40 Boss Victory"], "duration_secs": 60},
            headers=hdrs,
        )
        self.assertEqual(c_ver, 200)
        d_ver = json.loads(r_ver)
        self.assertEqual(d_ver["end_gap_status"], "verified")

        # Verify saved chapters appear cleanly inside Drop Kit README.txt!
        s1, d1 = self.app.vault.create_item_dir()
        make_test_wav_and_mp3(d1, dur=1.0)
        self.app.vault.register_item(item_id=s1, kind="vocal_song", title="Boss Theme", formats=["wav", "mp3"], project_id=pid)
        cov_id, cov_dir = self.app.vault.create_item_dir()
        (cov_dir / "thumb.png").write_bytes(make_png(1280, 720))
        self.app.vault.register_item(item_id=cov_id, kind="thumbnail", title="Cover", formats=["png"], project_id=pid)

        c_prep, d_prep = self.app.youtube.prepare_drop_kit(pid, {}, async_run=False)
        self.assertEqual(c_prep, 202)
        c_zip, _, zbytes = self._req("GET", d_prep["download_url"], headers=hdrs)
        self.assertEqual(c_zip, 200)
        with zipfile.ZipFile(io.BytesIO(zbytes), "r") as zf:
            readme = zf.read("README.txt").decode("utf-8")
            self.assertIn("- 00:00 Intro", readme)
            self.assertIn("- 00:15 Deep Dark", readme)
            self.assertIn("- 00:40 Boss Victory", readme)
            self.assertNotIn("\u2014", readme)


if __name__ == "__main__":
    unittest.main()
