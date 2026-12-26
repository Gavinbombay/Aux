"""Round 34 tests: Built-In 6-Pad Arcade Starter SFX Soundboard (pure stdlib 48kHz WAV, Range stream, render mix)."""

from __future__ import annotations

import http.client
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import threading
import unittest
import wave

from aux_app import VERSION
from aux_app.auth import hash_pin
import aux_app.clips as clips_mod
from aux_app.config import load_config
from aux_app.server import create_server
from aux_app.vault import FILENAME_BY_FORMAT


def _make_synthetic_mp4(dst: Path, duration: float = 2.0) -> None:
    cmd = [
        "/usr/bin/ffmpeg",
        "-y",
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"color=c=navy:s=320x180:r=30:d={duration}",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=440:duration={duration}:sample_rate=48000",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-movflags",
        "+faststart",
        str(dst),
    ]
    res = subprocess.run(cmd, capture_output=True, shell=False, check=False, timeout=20)
    assert res.returncode == 0 and dst.exists() and dst.stat().st_size > 1500, f"synth mp4 failed: {res.stderr!r}"


class Round34BuiltinSfxTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.media_dir = self.root / "media"
        self.static_dir = self.root / "static"
        self.static_dir.mkdir(parents=True, exist_ok=True)
        (self.static_dir / "index.html").write_text("<!doctype html><title>AUX R34</title>", encoding="utf-8")

        self.pin_file = self.root / "pin.json"
        self.pin_file.write_text(json.dumps(hash_pin("3434", iterations=10000)), encoding="utf-8")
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
                "AUX_LOCAL_LLM_URL": "http://127.0.0.1:19998/v1/chat/completions",
                "DIFFUSER_URL": "http://127.0.0.1:19997",
                "AUX_CODEX_BIN": str(self.root / "no-codex"),
                "AUX_NOD_TOKEN_FILE": str(self.root / "no-nod-token"),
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

    def _http(
        self,
        method: str,
        path: str,
        body: bytes | dict | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        hdrs = dict(headers or {})
        raw_body: bytes | None = None
        if isinstance(body, bytes):
            raw_body = body
        elif isinstance(body, dict):
            raw_body = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30.0)
        try:
            conn.request(method, path, body=raw_body, headers=hdrs)
            resp = conn.getresponse()
            data = resp.read()
            resp_hdrs = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, resp_hdrs, data
        finally:
            conn.close()

    def _unlock(self) -> tuple[str, str]:
        _, _, ch_raw = self._http("GET", "/api/aux/auth/challenge")
        ch = json.loads(ch_raw.decode("utf-8"))
        st, _, raw = self._http(
            "POST",
            "/api/aux/auth/unlock",
            {"pin": "3434", "nonce": ch["nonce"], "csrf_token": ch["csrf_token"]},
        )
        self.assertEqual(st, 200)
        d = json.loads(raw.decode("utf-8"))
        return str(d["session_id"]), str(d["csrf_token"])

    def test_01_builtin_sfx_synth_wav_headers_permissions_and_capabilities(self) -> None:
        st_h, _, raw_h = self._http("GET", "/api/health")
        self.assertEqual(st_h, 200)
        self.assertEqual(json.loads(raw_h)["version"], VERSION)

        # Unauth -> 401 0-byte body
        st_u, _, raw_u = self._http("GET", "/api/aux/clips/builtin-sfx/boom_drop")
        self.assertEqual(st_u, 401)
        self.assertEqual(len(raw_u), 0)

        sid, _ = self._unlock()
        hdrs = {"Cookie": f"aux_session={sid}"}

        # Capabilities exposes all 6 starter pads
        st_c, _, raw_c = self._http("GET", "/api/aux/clips/capabilities", headers=hdrs)
        self.assertEqual(st_c, 200)
        caps = json.loads(raw_c)
        pads = caps["builtin_sfx"]
        self.assertEqual(len(pads), 6)
        expected_ids = ["boom_drop", "level_up", "clutch_whoosh", "coin_ding", "oof_hit", "victory_fanfare"]
        self.assertEqual([p["preset_id"] for p in pads], expected_ids)

        # Fetch all 6 WAVs, validate 48kHz 16-bit mono PCM & < 140 KB & 0600 file perms
        self.assertEqual(stat.S_IMODE(os.lstat(str(self.app.clips.builtin_sfx_dir)).st_mode), 0o700)
        for pid in expected_ids:
            st_w, w_hdrs, wav_bytes = self._http("GET", f"/api/aux/clips/builtin-sfx/{pid}", headers=hdrs)
            self.assertEqual(st_w, 200, f"Failed preset {pid}")
            self.assertEqual(w_hdrs.get("content-type"), "audio/wav")
            self.assertGreater(len(wav_bytes), 4000)
            self.assertLess(len(wav_bytes), 140 * 1024)
            with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
                self.assertEqual(wf.getframerate(), 48000)
                self.assertEqual(wf.getnchannels(), 1)
                self.assertEqual(wf.getsampwidth(), 2)
                self.assertGreater(wf.getnframes(), 4000)
            cached = self.app.clips.builtin_sfx_dir / f"{pid}.wav"
            self.assertEqual(stat.S_IMODE(os.lstat(str(cached)).st_mode), 0o600)

        # HTTP 206 Range request works on built-in SFX
        st_rng, r_hdrs, r_bytes = self._http(
            "GET",
            "/api/aux/clips/builtin-sfx/level_up",
            headers={**hdrs, "Range": "bytes=0-1023"},
        )
        self.assertEqual(st_rng, 206)
        self.assertEqual(len(r_bytes), 1024)
        self.assertTrue(r_bytes.startswith(b"RIFF"))
        self.assertIn("bytes 0-1023/", r_hdrs.get("content-range", ""))

        # Unknown preset and path traversal attempts -> 404
        for bad in (
            "/api/aux/clips/builtin-sfx/unknown_sound",
            "/api/aux/clips/builtin-sfx/../pin.json",
            "/api/aux/clips/builtin-sfx/%2e%2e",
            "/api/aux/clips/builtin-sfx/boom_drop.wav",
        ):
            st_b, _, _ = self._http("GET", bad, headers=hdrs)
            self.assertEqual(st_b, 404, f"Expected 404 for {bad}, got {st_b}")

    def test_02_render_with_builtin_sfx_hits_and_reject_unknown_preset(self) -> None:
        clips_src = Path(clips_mod.__file__).read_text(encoding="utf-8")
        self.assertNotIn("drawtext", clips_src.lower())

        sid, csrf = self._unlock()
        auth_h = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}

        clip_id, clip_dir = self.app.vault.create_item_dir()
        _make_synthetic_mp4(clip_dir / FILENAME_BY_FORMAT["mp4"], duration=2.0)
        self.app.vault.register_item(
            item_id=clip_id,
            kind="video_clip",
            title="Arcade Clip",
            duration_secs=2.0,
            formats=["mp4"],
        )

        # Unknown preset_id rejected 400
        st_bad, _, raw_bad = self._http(
            "POST",
            "/api/aux/clips/render",
            {
                "segments": [{"vault_id": clip_id, "in_sec": 0.0, "out_sec": 1.6}],
                "sfx_hits": [{"preset_id": "../etc/passwd", "at_sec": 0.3}],
            },
            headers=auth_h,
        )
        self.assertEqual(st_bad, 400)
        self.assertEqual(json.loads(raw_bad)["error"], "invalid_sfx_preset")

        # Real ffmpeg render mixing 2 built-in arcade SFX hits (boom_drop + victory_fanfare)
        st_ok, _, raw_ok = self._http(
            "POST",
            "/api/aux/clips/render",
            {
                "title": "Arcade SFX Render",
                "aspect": "16:9",
                "segments": [{"vault_id": clip_id, "in_sec": 0.0, "out_sec": 1.8}],
                "sfx_hits": [
                    {"preset_id": "boom_drop", "at_sec": 0.2, "volume": 0.9},
                    {"preset_id": "victory_fanfare", "at_sec": 0.8, "volume": 0.85},
                ],
            },
            headers=auth_h,
        )
        self.assertEqual(st_ok, 201, f"builtin sfx render failed: {raw_ok!r}")
        rd = json.loads(raw_ok)
        self.assertEqual(rd["sfx_hits_count"], 2)
        out_row = self.app.vault.get_item_row(rd["item"]["id"])
        assert out_row is not None
        ok_p, probe, err_p = self.app.clips._probe_video_file(
            self.media_dir / str(out_row["rel_dir"]) / FILENAME_BY_FORMAT["mp4"]
        )
        self.assertTrue(ok_p, f"probe failed: {err_p}")
        self.assertEqual((probe["width"], probe["height"]), (1280, 720))
        self.assertTrue(probe["has_audio"])


if __name__ == "__main__":
    unittest.main()
