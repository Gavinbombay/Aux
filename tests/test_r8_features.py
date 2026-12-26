"""Round 8 feature & security tests: R8-C Voice Intro Preset FX Studio."""

from __future__ import annotations

import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error
import urllib.request
import zlib

from aux_app import VERSION
from aux_app.auth import hash_pin
from aux_app.config import load_config
from aux_app.server import create_server
from aux_app.studio import VOICE_FX_FILTER_GRAPHS
from aux_app.youtube import probe_mp4_audio_valid


def make_1280x720_png() -> bytes:
    def chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    row = b"\x00" + (b"\x1c\x16\x30" * 1280)
    ihdr = struct.pack(">IIBBBBB", 1280, 720, 8, 2, 0, 0, 0)
    idat = zlib.compress(row * 720, level=1)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def make_test_wav_and_mp3(dest_dir: Path, freq_hz: int = 440, dur: float = 1.0) -> None:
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
            f"sine=frequency={freq_hz}:duration={dur}",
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


class Round8FeaturesTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.media_dir = self.root / "media"
        self.static_dir = self.root / "static"
        self.static_dir.mkdir(parents=True)
        (self.static_dir / "index.html").write_text("<html><body>AUX R8 Test</body></html>", encoding="utf-8")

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
            with urllib.request.urlopen(req, timeout=30.0) as resp:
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

    def test_01_r8_unauth_csrf_and_presets_catalog(self) -> None:
        code, _, raw = self._req("GET", "/api/health")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw)["version"], VERSION)

        # Unauth -> 401 0-byte body
        for method, path in (
            ("GET", "/api/aux/voice-fx/presets"),
            ("POST", "/api/aux/vault/item_1234567890/voice-fx"),
        ):
            c, _, b = self._req(method, path, {"preset": "epic_announcer"} if method == "POST" else None)
            self.assertEqual(c, 401)
            self.assertEqual(b, b"")

        sid, csrf = self._unlock()
        hdrs = {"X-Aux-Session": sid, "X-CSRF-Token": csrf}

        cp, _, rp = self._req("GET", "/api/aux/voice-fx/presets", headers=hdrs)
        self.assertEqual(cp, 200)
        dp = json.loads(rp)
        self.assertTrue(dp["ok"])
        self.assertEqual(dp["audition_secs"], 8)
        self.assertEqual(dp["max_secs"], 60)
        ids = [p["id"] for p in dp["presets"]]
        self.assertEqual(ids, ["epic_announcer", "cave_echo", "robot_8bit", "stadium"])
        self.assertNotIn("\u2014", rp.decode("utf-8"))
        self.assertNotIn("\u2013", rp.decode("utf-8"))

        # Cookie-only POST without X-CSRF-Token -> 403 csrf_required
        s1, d1 = self.app.vault.create_item_dir()
        make_test_wav_and_mp3(d1)
        self.app.vault.register_item(item_id=s1, kind="voice_intro", title="Intro", formats=["wav", "mp3"])

        c_nocsrf, _, r_nocsrf = self._req(
            "POST",
            f"/api/aux/vault/{s1}/voice-fx",
            {"preset": "epic_announcer", "audition": True},
            headers={"Cookie": f"aux_session={sid}"},
        )
        self.assertEqual(c_nocsrf, 403)
        self.assertEqual(json.loads(r_nocsrf)["error"], "csrf_required")

        # Wrong CSRF token -> 403 invalid_csrf
        c_badcsrf, _, r_badcsrf = self._req(
            "POST",
            f"/api/aux/vault/{s1}/voice-fx",
            {"preset": "epic_announcer", "audition": True},
            headers={"Cookie": f"aux_session={sid}", "X-CSRF-Token": "wrong_token"},
        )
        self.assertEqual(c_badcsrf, 403)
        self.assertEqual(json.loads(r_badcsrf)["error"], "invalid_csrf")

        # Valid Cookie + valid X-CSRF-Token -> 200 audio/mpeg
        c_ok, h_ok, b_ok = self._req(
            "POST",
            f"/api/aux/vault/{s1}/voice-fx",
            {"preset": "epic_announcer", "audition": True},
            headers={"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf},
        )
        self.assertEqual(c_ok, 200)
        self.assertEqual({k.lower(): v for k, v in h_ok.items()}.get("content-type"), "audio/mpeg")
        self.assertGreater(len(b_ok), 1000)

    def test_02_r8c_audition_all_4_presets_and_zero_temp_or_vault_clutter(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"X-Aux-Session": sid, "X-CSRF-Token": csrf}

        s1, d1 = self.app.vault.create_item_dir()
        make_test_wav_and_mp3(d1, freq_hz=440, dur=1.0)
        self.app.vault.register_item(item_id=s1, kind="voice_intro", title="Welcome Back", formats=["wav", "mp3"])

        before_count = len(self.app.vault.list_items()["items"])

        for preset in ("epic_announcer", "cave_echo", "robot_8bit", "stadium"):
            c, h, b = self._req(
                "POST",
                f"/api/aux/vault/{s1}/voice-fx",
                {"preset": preset, "audition": True},
                headers=hdrs,
            )
            self.assertEqual(c, 200, f"Preset {preset} audition failed: {b[:200]}")
            hl = {k.lower(): v for k, v in h.items()}
            self.assertEqual(hl.get("content-type"), "audio/mpeg")
            self.assertEqual(hl.get("x-content-type-options"), "nosniff")
            self.assertEqual(hl.get("cache-control"), "no-store")
            self.assertEqual(hl.get("x-voice-fx-preset"), preset)
            self.assertEqual(hl.get("x-voice-fx-audition-secs"), "8")

            probe_mp3 = self.root / f"aud_{preset}.mp3"
            probe_mp3.write_bytes(b)
            ok_audio, dur, perr = probe_mp4_audio_valid("/usr/bin/ffprobe", probe_mp3)
            self.assertTrue(ok_audio, f"ffprobe failed on {preset}: {perr}")
            if preset in ("cave_echo", "stadium"):
                # apad=pad_dur=1.0 preserves reverb tail beyond original 1.0s clip
                self.assertGreater(dur, 1.5, f"{preset} reverb tail cut off: {dur}")

        # Audition never creates Vault items and leaves 0 temp files
        self.assertEqual(len(self.app.vault.list_items()["items"]), before_count)
        tmp_dir = self.media_dir.parent / "tmp"
        leftover = list(tmp_dir.glob("aux_vfx_*.mp3")) if tmp_dir.exists() else []
        self.assertEqual(leftover, [])

    def test_03_r8c_save_fx_clip_inherits_source_expiry_and_playable_in_vault(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"X-Aux-Session": sid, "X-CSRF-Token": csrf}

        now_ts = int(time.time())
        short_exp = now_ts + 7200  # 2h remaining (< 10d retention)
        s1, d1 = self.app.vault.create_item_dir()
        make_test_wav_and_mp3(d1, freq_hz=440, dur=1.0)
        self.app.vault.register_item(
            item_id=s1,
            kind="voice_intro",
            title="Deep Dark Intro",
            formats=["wav", "mp3"],
            expires_at=short_exp,
        )

        c, _, raw = self._req(
            "POST",
            f"/api/aux/vault/{s1}/voice-fx",
            {"preset": "cave_echo", "title": "Spooky Cave Intro", "audition": False},
            headers=hdrs,
        )
        self.assertEqual(c, 201)
        data = json.loads(raw)
        self.assertTrue(data["ok"])
        item = data["item"]
        self.assertNotEqual(item["id"], s1)
        self.assertEqual(item["title"], "Spooky Cave Intro")
        self.assertIn("mp3", item["formats"])
        self.assertIn("wav", item["formats"])
        self.assertEqual(data["fx_meta"]["preset"], "cave_echo")
        self.assertGreater(data["fx_meta"]["duration_secs"], 1.5)

        # Strictly inherits expires_at <= source.expires_at
        src_row = self.app.vault.get_item_row(s1)
        new_row = self.app.vault.get_item_row(item["id"])
        self.assertIsNotNone(new_row)
        self.assertLessEqual(int(new_row["expires_at"]), int(src_row["expires_at"]))
        self.assertEqual(int(new_row["expires_at"]), short_exp)

        # Saved item streams cleanly
        cd, hd, bd = self._req("GET", f"/api/aux/vault/{item['id']}/download?fmt=mp3&inline=1", headers=hdrs)
        self.assertEqual(cd, 200)
        self.assertEqual({k.lower(): v for k, v in hd.items()}.get("content-type"), "audio/mpeg")
        self.assertGreater(len(bd), 2000)

    def test_04_r8c_validation_kid_safe_symlink_and_atomic_rollback(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"X-Aux-Session": sid, "X-CSRF-Token": csrf}

        s1, d1 = self.app.vault.create_item_dir()
        make_test_wav_and_mp3(d1)
        self.app.vault.register_item(item_id=s1, kind="voice_intro", title="Base Clip", formats=["wav", "mp3"])

        t1, td1 = self.app.vault.create_item_dir()
        (td1 / "thumb.png").write_bytes(make_1280x720_png())
        self.app.vault.register_item(item_id=t1, kind="thumbnail", title="Thumb", formats=["png"])

        # Reject unknown preset / command injection attempt
        c_inj, _, r_inj = self._req(
            "POST",
            f"/api/aux/vault/{s1}/voice-fx",
            {"preset": "cave_echo;rm -rf /"},
            headers=hdrs,
        )
        self.assertEqual(c_inj, 400)
        self.assertEqual(json.loads(r_inj)["error"], "invalid_preset")

        # Reject non-bool audition
        c_aud, _, r_aud = self._req(
            "POST",
            f"/api/aux/vault/{s1}/voice-fx",
            {"preset": "epic_announcer", "audition": "yes"},
            headers=hdrs,
        )
        self.assertEqual(c_aud, 400)
        self.assertEqual(json.loads(r_aud)["error"], "invalid_audition")

        # Reject thumbnail source
        c_th, _, r_th = self._req(
            "POST",
            f"/api/aux/vault/{t1}/voice-fx",
            {"preset": "stadium"},
            headers=hdrs,
        )
        self.assertEqual(c_th, 400)
        self.assertEqual(json.loads(r_th)["error"], "audio_required")

        # Block unsafe title
        c_prof, _, r_prof = self._req(
            "POST",
            f"/api/aux/vault/{s1}/voice-fx",
            {"preset": "robot_8bit", "title": "fucking loud intro"},
            headers=hdrs,
        )
        self.assertEqual(c_prof, 400)
        self.assertTrue(json.loads(r_prof)["blocked"])

        # Symlink source audio rejected via O_NOFOLLOW
        s_sym, d_sym = self.app.vault.create_item_dir()
        os.symlink(str(d1 / "track.wav"), str(d_sym / "track.wav"))
        self.app.vault.register_item(item_id=s_sym, kind="voice_intro", title="Symlink Clip", formats=["wav"])
        c_sym, _, r_sym = self._req(
            "POST",
            f"/api/aux/vault/{s_sym}/voice-fx",
            {"preset": "epic_announcer", "audition": True},
            headers=hdrs,
        )
        self.assertEqual(c_sym, 404)
        self.assertEqual(json.loads(r_sym)["error"], "audio_missing")

        # Atomic rollback on os.replace failure cleans up temp files & orphan dir
        before_dirs = sorted(p.name for p in self.media_dir.iterdir())
        with mock.patch("os.replace", side_effect=OSError("disk full simulated")):
            c_fail, _, r_fail = self._req(
                "POST",
                f"/api/aux/vault/{s1}/voice-fx",
                {"preset": "epic_announcer", "title": "Rollback Test", "audition": False},
                headers=hdrs,
            )
        self.assertEqual(c_fail, 500)
        self.assertEqual(sorted(p.name for p in self.media_dir.iterdir()), before_dirs)

        # Verify all 4 static filtergraphs terminate with loudnorm and contain zero user placeholders
        self.assertEqual(set(VOICE_FX_FILTER_GRAPHS.keys()), {"epic_announcer", "cave_echo", "robot_8bit", "stadium"})
        for fg in VOICE_FX_FILTER_GRAPHS.values():
            self.assertIn("loudnorm=I=-14:TP=-1.5:LRA=11[aout]", fg)
            self.assertNotIn("{", fg)


if __name__ == "__main__":
    unittest.main()
