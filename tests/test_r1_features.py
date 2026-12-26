"""Round 1 feature & security tests: 4-tier gpt-6-luna brain, R1-A Visualizer MP4, R1-B 12-slot Java & Bedrock packs."""

from __future__ import annotations

import base64
import io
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
import zipfile

from aux_app.auth import hash_pin
from aux_app.brain import (
    _aux_nod_models_has_luna,
    build_codex_clean_env,
    scrub_model_output,
    verify_empty_sandbox_dir,
)
from aux_app.config import load_config
from aux_app.server import create_server
from aux_app.studio import VISUALIZER_FILTER_GRAPHS
from aux_app.vault import DISC_SLOT_ORDER, purge_expired_media

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def make_sine_wav(duration_secs: float = 0.6, sample_rate: int = 22050) -> bytes:
    """Create a valid short mono PCM WAV byte stream with an audible tone."""
    import math

    num_samples = int(duration_secs * sample_rate)
    pcm = bytearray()
    for i in range(num_samples):
        val = int(12000 * math.sin(2.0 * math.pi * 440.0 * (i / sample_rate)))
        pcm.extend(struct.pack("<h", val))
    data = bytes(pcm)
    byte_rate = sample_rate * 2
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + len(data),
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        sample_rate,
        byte_rate,
        2,
        16,
        b"data",
        len(data),
    )
    return header + data


class Round1FeaturesTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.media_dir = root / "media"
        self.static_dir = root / "static"
        self.static_dir.mkdir(parents=True)
        (self.static_dir / "index.html").write_text("<html><body>AUX R1 Test</body></html>", encoding="utf-8")

        self.sandbox_dir = root / "empty-sandbox"
        self.sandbox_dir.mkdir(parents=True)
        os.chmod(self.sandbox_dir, 0o500)

        self.fake_codex = root / "fake-codex"
        self.fake_codex.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        os.chmod(self.fake_codex, 0o700)

        self.fake_codex_home = root / "codex-home"
        self.fake_codex_home.mkdir(parents=True)
        (self.fake_codex_home / "auth.json").write_text("{}", encoding="utf-8")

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
                "AUX_CODEX_BIN": str(self.fake_codex),
                "AUX_CODEX_HOME": str(self.fake_codex_home),
                "AUX_CODEX_SANDBOX_DIR": str(self.sandbox_dir),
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
        try:
            os.chmod(self.sandbox_dir, 0o700)
        except OSError:
            pass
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

    # --- 1. 4-Tier gpt-6-luna Brain & Truthful Telemetry ---
    def test_01_telemetry_endpoints_health_and_status(self) -> None:
        c_h, _, raw_h = self._req("GET", "/api/health")
        self.assertEqual(c_h, 200)
        dh = json.loads(raw_h)
        self.assertEqual(dh["brain_engine"], "gpt-6-luna")
        self.assertFalse(dh["aux_nod_reachable"])
        self.assertFalse(dh["aux_nod_oauth_ready"])
        self.assertIs(dh["zai_enabled"], False)

        # /api/status and /api/aux/status require auth (401 0-byte body unauth)
        for p in ("/api/status", "/api/aux/status"):
            c_u, _, r_u = self._req("GET", p)
            self.assertEqual(c_u, 401)
            self.assertEqual(r_u, b"")

        sid = self._unlock()
        c_s, _, raw_s = self._req("GET", "/api/status", headers={"X-Aux-Session": sid})
        self.assertEqual(c_s, 200)
        ds = json.loads(raw_s)
        self.assertEqual(ds["brain_engine"], "gpt-6-luna")
        self.assertEqual(ds["brain_label"], "gpt-6-luna")
        self.assertIs(ds["zai_enabled"], False)

    def test_02_aux_nod_tier1_detection_and_routing(self) -> None:
        self.assertTrue(
            _aux_nod_models_has_luna(
                {
                    "connections": [{"id": "c1", "provider": "openai", "status": "connected"}],
                    "selection": {"modelId": "gpt-6-luna", "connectionId": "c1"},
                }
            )
        )
        self.assertFalse(
            _aux_nod_models_has_luna({"connections": [], "models": []})
        )

        # Simulate reachable + connected aux-nod
        self.app.brain._probe_aux_nod = lambda: (True, True)
        self.app.brain._call_aux_nod = lambda sys_p, usr_p, timeout=20.0: "Hey Creator, let us build an epic castle!"
        telem = self.app.brain.get_brain_telemetry(force_refresh=True)
        self.assertEqual(telem["brain_engine"], "aux-nod")
        self.assertTrue(telem["aux_nod_reachable"])
        self.assertTrue(telem["aux_nod_oauth_ready"])

        reply, src = self.app.brain.call_best_llm("sys", "hi")
        self.assertEqual(src, "aux-nod")
        self.assertIn("epic castle", reply)

    def test_03_codex_luna_tier2_argv_env_stdin_close_and_scrubbing(self) -> None:
        captured = {}

        class FakeStdin:
            def __init__(self):
                self.buf = bytearray()
                self.closed = False

            def write(self, b):
                self.buf.extend(b)

            def flush(self):
                pass

            def close(self):
                self.closed = True

        class FakeStdout:
            def read(self):
                return (
                    (
                        "<think>secret thought</think>"
                        "Awesome idea \u2014 let us check /home/operator/secret.txt and 10.99.99.250 with Bearer abcdefghijklmnopqrstuvwxyz123456!"
                    ).encode("utf-8")
                )

            def close(self):
                pass

        class FakeProc:
            pid = 99999
            returncode = 0

            def __init__(self):
                self.stdin = FakeStdin()
                self.stdout = FakeStdout()
                self.stderr = io.BytesIO(b"")

            def communicate(self, input=None, timeout=None):
                if input is not None:
                    self.stdin.write(input)
                self.stdin.close()
                captured["stdin_closed_before_wait"] = self.stdin.closed
                captured["timeout"] = timeout
                return self.stdout.read(), b""

            def wait(self, timeout=None):
                captured["stdin_closed_before_wait"] = self.stdin.closed
                return 0

            def poll(self):
                return 0

        def fake_spawn(cmd, env):
            captured["cmd"] = list(cmd)
            captured["env"] = dict(env)
            return FakeProc()

        os.environ["AUX_SESSION_SECRET"] = "TOP_SECRET_DO_NOT_LEAK"
        os.environ["AUX_PLUGIN_KEY"] = "PLUGIN_SECRET_999"
        try:
            self.app.brain._spawn_codex = fake_spawn
            out = self.app.brain._call_codex_luna("You are AUX.", "Let us plan a Minecraft quest!")
        finally:
            os.environ.pop("AUX_SESSION_SECRET", None)
            os.environ.pop("AUX_PLUGIN_KEY", None)

        self.assertIsNotNone(out)
        self.assertTrue(captured["stdin_closed_before_wait"])
        self.assertEqual(
            captured["cmd"],
            [
                str(self.fake_codex),
                "exec",
                "--skip-git-repo-check",
                "-C",
                str(self.sandbox_dir),
                "-m",
                "gpt-6-luna",
                "-c",
                'model_reasoning_effort="low"',
                "-s",
                "read-only",
                "-",
            ],
        )
        self.assertEqual(captured["env"]["CODEX_HOME"], str(self.fake_codex_home))
        self.assertNotIn("AUX_SESSION_SECRET", captured["env"])
        self.assertNotIn("AUX_PLUGIN_KEY", captured["env"])
        self.assertNotIn("\u2014", out)
        self.assertNotIn("secret thought", out)
        self.assertNotIn("/home/operator/secret.txt", out)
        self.assertNotIn("10.99.99.250", out)
        self.assertNotIn("abcdefghijklmnopqrstuvwxyz123456", out)

    def test_04_codex_sandbox_rejects_symlink_and_nonempty_dir(self) -> None:
        self.assertTrue(verify_empty_sandbox_dir(self.sandbox_dir))
        nonempty = Path(self.tmp.name) / "nonempty"
        nonempty.mkdir()
        (nonempty / "file.txt").write_text("hi", encoding="utf-8")
        self.assertFalse(verify_empty_sandbox_dir(nonempty))

        sym = Path(self.tmp.name) / "sym-sandbox"
        os.symlink(str(self.sandbox_dir), str(sym))
        self.assertFalse(verify_empty_sandbox_dir(sym))

    def test_05_codex_unsafe_output_blocked_and_falls_back(self) -> None:
        self.app.brain._probe_aux_nod = lambda: (False, False)
        self.app.brain._call_codex_luna = lambda s, u: None
        self.app.brain.call_local_llm = lambda s, u: None
        sid = self._unlock()
        code, _, raw = self._req(
            "POST",
            "/api/aux/chat",
            {"message": "I want a song that sounds like chiptune about escaping the Warden"},
            headers={"X-Aux-Session": sid},
        )
        self.assertEqual(code, 200)
        d = json.loads(raw)
        self.assertEqual(d["source"], "starter")
        self.assertTrue(any(c["type"] == "produce_song" for c in d["action_cards"]))

    # --- 2. R1-A Visualizer MP4 (16:9 & 9:16 Shorts) ---
    def test_06_visualizer_16x9_bars_real_ffmpeg_and_http_range_206(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        item_id, item_dir = self.app.vault.create_item_dir()
        (item_dir / "track.wav").write_bytes(make_sine_wav(0.6))
        self.app.vault.register_item(item_id=item_id, kind="vocal_song", title="Boss Theme", formats=["wav"])

        code, res = self.app.studio.start_visualizer_job(
            item_id,
            {"aspect": "16:9", "mode": "bars"},
            async_run=False,
        )
        self.assertEqual(code, 202)
        job = res["job"]
        self.assertEqual(job["status"], "READY", f"Visualizer failed: {job}")
        self.assertEqual(job["kind"], "visualizer_16x9")
        self.assertIn("mp4", job["vault_item"]["formats"])
        self.assertIn("mp4", job["vault_item"]["urls"])

        mp4_path = item_dir / "visualizer_16x9.mp4"
        self.assertTrue(mp4_path.is_file())
        self.assertGreater(mp4_path.stat().st_size, 1000)

        # Download with HTTP Range 206 + video/mp4 + nosniff
        c_r, h_r, b_r = self._req(
            "GET",
            f"/api/aux/vault/{item_id}/download?fmt=mp4",
            headers={**hdrs, "Range": "bytes=0-127"},
        )
        self.assertEqual(c_r, 206)
        self.assertEqual(len(b_r), 128)
        self.assertEqual(h_r.get("Content-Type"), "video/mp4")
        self.assertEqual(h_r.get("X-Content-Type-Options"), "nosniff")
        self.assertIn(b"ftyp", b_r[:32])

    def test_07_visualizer_9x16_wave_shorts_real_ffmpeg_with_cover(self) -> None:
        item_id, item_dir = self.app.vault.create_item_dir()
        (item_dir / "track.wav").write_bytes(make_sine_wav(0.5))
        self.app.vault.register_item(item_id=item_id, kind="instrumental_beat", title="Shorts Beat", formats=["wav"])

        cov_id, cov_dir = self.app.vault.create_item_dir()
        (cov_dir / "thumb.png").write_bytes(TINY_PNG)
        self.app.vault.register_item(item_id=cov_id, kind="thumbnail", title="Cover Art", formats=["png"])

        code, res = self.app.studio.start_visualizer_job(
            item_id,
            {"aspect": "9:16", "mode": "wave", "cover_item_id": cov_id},
            async_run=False,
        )
        self.assertEqual(code, 202)
        job = res["job"]
        self.assertEqual(job["status"], "READY", f"Shorts visualizer failed: {job}")
        self.assertEqual(job["kind"], "visualizer_9x16")
        self.assertIn("shorts_mp4", job["vault_item"]["formats"])
        self.assertIn("shorts_mp4_stream", job["vault_item"]["urls"])
        self.assertTrue((item_dir / "visualizer_9x16.mp4").is_file())

    def test_08_visualizer_validation_and_zero_user_strings_in_filters(self) -> None:
        item_id, item_dir = self.app.vault.create_item_dir()
        (item_dir / "track.wav").write_bytes(make_sine_wav(0.3))
        self.app.vault.register_item(item_id=item_id, kind="vocal_song", title="Safe;rm -rf /", formats=["wav"])

        c1, _ = self.app.studio.start_visualizer_job(item_id, {"aspect": "4:3", "mode": "bars"}, async_run=False)
        self.assertEqual(c1, 400)
        c2, _ = self.app.studio.start_visualizer_job(item_id, {"aspect": "16:9", "mode": "drawtext=evil"}, async_run=False)
        self.assertEqual(c2, 400)
        self.assertEqual(set(VISUALIZER_FILTER_GRAPHS.keys()), {("16:9", "bars"), ("16:9", "wave"), ("9:16", "bars"), ("9:16", "wave")})
        for fg in VISUALIZER_FILTER_GRAPHS.values():
            self.assertNotIn("drawtext", fg)

    def test_09_visualizer_cleans_partial_temp_on_ffmpeg_failure(self) -> None:
        item_id, item_dir = self.app.vault.create_item_dir()
        (item_dir / "track.wav").write_bytes(make_sine_wav(0.3))
        self.app.vault.register_item(item_id=item_id, kind="vocal_song", title="Fail Test", formats=["wav"])

        def fail_run(cmd, timeout=60):
            # Simulate partial output file created before crash
            Path(cmd[-1]).write_bytes(b"partial_junk")
            return subprocess.CompletedProcess(cmd, 1, b"", b"internal secret stderr")

        self.app.studio._run_subprocess = fail_run
        _, res = self.app.studio.start_visualizer_job(item_id, {"aspect": "16:9", "mode": "bars"}, async_run=False)
        job = res["job"]
        self.assertEqual(job["status"], "FAILED")
        self.assertEqual(job["error"], "ffmpeg_failed:rc_1")
        self.assertNotIn("secret stderr", job["error"])
        self.assertEqual(list(item_dir.glob("tmp_*")), [])
        self.assertFalse((item_dir / "visualizer_16x9.mp4").exists())

    def test_10_youtube_kit_zip_stores_mp4_uncompressed_and_reaper_purges_mp4(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        _, _, r_p = self._req("POST", "/api/aux/youtube/projects", {"title": "Visualizer Kit Test"}, headers=hdrs)
        pid = json.loads(r_p)["project"]["id"]

        t0 = 1700000000
        item_id, item_dir = self.app.vault.create_item_dir()
        (item_dir / "track.mp3").write_bytes(b"MP3BYTES")
        (item_dir / "visualizer_16x9.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"A" * 512)
        self.app.vault.register_item(
            item_id=item_id,
            kind="vocal_song",
            title="Kit Video",
            formats=["mp3", "mp4"],
            project_id=pid,
            created_at=int(time.time()),
        )

        code, _, raw = self._req("GET", f"/api/aux/youtube/projects/{pid}/kit.zip", headers=hdrs)
        self.assertEqual(code, 200)
        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            mp4_info = zf.getinfo("video/kit_video_16x9.mp4")
            self.assertEqual(mp4_info.compress_type, zipfile.ZIP_STORED)

        # Backdate item and verify 10-day reaper deletes the MP4 too
        with self.app.db.transaction() as conn:
            conn.execute("UPDATE vault_items SET created_at = ?, expires_at = ? WHERE id = ?", (t0, t0 + 864000, item_id))
        purge = purge_expired_media(self.app.db, self.media_dir, now_ts=t0 + 864000)
        self.assertEqual(purge["purged_count"], 1)
        self.assertFalse(item_dir.exists())

    # --- 3. R1-B 12-Slot Dual Minecraft Pack Exporter (Java .zip & Bedrock .mcpack) ---
    def test_11_java_pack_12_slots_supported_formats_lang_icon_and_400_invalid(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        item_id, item_dir = self.app.vault.create_item_dir()
        (item_dir / "track.wav").write_bytes(make_sine_wav(0.3))
        self.app.vault.register_item(item_id=item_id, kind="vocal_song", title="Nether\r\nBoss \u2014 Track", formats=["wav"])

        self.assertEqual(len(DISC_SLOT_ORDER), 12)
        # Invalid disc -> 400
        c_bad, _, r_bad = self._req(
            "GET",
            f"/api/aux/vault/{item_id}/minecraft-pack.zip?disc=not_a_disc",
            headers=hdrs,
        )
        self.assertEqual(c_bad, 400)
        self.assertEqual(json.loads(r_bad)["error"], "invalid_disc")

        # Valid disc: pigstep
        c_ok, _, raw = self._req(
            "GET",
            f"/api/aux/vault/{item_id}/minecraft-pack.zip?disc=pigstep",
            headers=hdrs,
        )
        self.assertEqual(c_ok, 200)
        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            names = zf.namelist()
            self.assertIn("pack.mcmeta", names)
            self.assertIn("pack.png", names)
            self.assertIn("assets/minecraft/sounds.json", names)
            self.assertIn("assets/minecraft/lang/en_us.json", names)

            mcmeta = json.loads(zf.read("pack.mcmeta"))
            self.assertEqual(mcmeta["pack"]["supported_formats"], {"min_inclusive": 34, "max_inclusive": 64})

            sounds = json.loads(zf.read("assets/minecraft/sounds.json"))
            self.assertIn("music_disc.pigstep", sounds)

            lang = json.loads(zf.read("assets/minecraft/lang/en_us.json"))
            desc = lang["item.minecraft.music_disc_pigstep.desc"]
            self.assertNotIn("\n", desc)
            self.assertNotIn("\r", desc)
            self.assertNotIn("\u2014", desc)

            icon = zf.read("pack.png")
            self.assertTrue(icon.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(struct.unpack(">II", icon[16:24]), (256, 256))

    def test_12_bedrock_mcpack_manifest_uuids_sound_definitions_and_lang(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        item_id, item_dir = self.app.vault.create_item_dir()
        (item_dir / "track.wav").write_bytes(make_sine_wav(0.3))
        self.app.vault.register_item(item_id=item_id, kind="vocal_song", title="Deep Dark\nRun", formats=["wav"])

        # Invalid disc -> 400
        c_bad, _, _ = self._req(
            "GET",
            f"/api/aux/vault/{item_id}/minecraft-pack.mcpack?disc=evil;id",
            headers=hdrs,
        )
        self.assertEqual(c_bad, 400)

        c1, h1, raw1 = self._req(
            "GET",
            f"/api/aux/vault/{item_id}/minecraft-pack.mcpack?disc=otherside",
            headers=hdrs,
        )
        c2, _, raw2 = self._req(
            "GET",
            f"/api/aux/vault/{item_id}/minecraft-pack.mcpack?disc=cat",
            headers=hdrs,
        )
        self.assertEqual(c1, 200)
        self.assertEqual(c2, 200)
        self.assertIn(".mcpack", h1.get("Content-Disposition", ""))
        self.assertEqual(h1.get("X-Content-Type-Options"), "nosniff")

        with zipfile.ZipFile(io.BytesIO(raw1), "r") as zf1, zipfile.ZipFile(io.BytesIO(raw2), "r") as zf2:
            names = zf1.namelist()
            self.assertIn("manifest.json", names)
            self.assertIn("pack_icon.png", names)
            self.assertIn("sounds/sound_definitions.json", names)
            self.assertIn("texts/languages.json", names)
            self.assertIn("texts/en_US.lang", names)
            ogg_entries = [n for n in names if n.startswith("sounds/music/") and n.endswith(".ogg")]
            self.assertEqual(len(ogg_entries), 1)

            m1 = json.loads(zf1.read("manifest.json"))
            m2 = json.loads(zf2.read("manifest.json"))
            self.assertEqual(m1["format_version"], 2)
            # Header UUID != Module UUID, and otherside UUID != cat UUID
            self.assertNotEqual(m1["header"]["uuid"], m1["modules"][0]["uuid"])
            self.assertNotEqual(m1["header"]["uuid"], m2["header"]["uuid"])

            sd = json.loads(zf1.read("sounds/sound_definitions.json"))
            rec = sd["sound_definitions"]["record.otherside"]
            self.assertEqual(rec["category"], "record")
            self.assertTrue(rec["sounds"][0]["stream"])
            self.assertTrue(rec["sounds"][0]["name"].startswith("sounds/music/"))
            self.assertFalse(rec["sounds"][0]["name"].endswith(".ogg"))

            lang_txt = zf1.read("texts/en_US.lang").decode("utf-8")
            self.assertEqual(len(lang_txt.splitlines()), 1)
            self.assertTrue(lang_txt.startswith("item.record_otherside.desc=Creator - Deep Dark"))

            icon = zf1.read("pack_icon.png")
            self.assertTrue(icon.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(struct.unpack(">II", icon[16:24]), (256, 256))

    def test_13_vault_lists_12_disc_slots_and_bedrock_url(self) -> None:
        sid = self._unlock()
        item_id, item_dir = self.app.vault.create_item_dir()
        (item_dir / "track.mp3").write_bytes(b"MP3")
        self.app.vault.register_item(item_id=item_id, kind="vocal_song", title="Slot Check", formats=["mp3"])

        code, _, raw = self._req("GET", "/api/aux/vault", headers={"X-Aux-Session": sid})
        self.assertEqual(code, 200)
        data = json.loads(raw)
        self.assertEqual(len(data["disc_slots"]), 12)
        self.assertEqual(data["items"][0]["urls"]["minecraft_bedrock_pack"], f"/api/aux/vault/{item_id}/minecraft-pack.mcpack")



    def test_14_codex_luna_timeout_kills_stalled_child_and_releases_semaphore(self) -> None:
        # Real child process that sleeps while holding stdout open must be killed on timeout without blocking
        stall_script = Path(self.tmp.name) / "stall_codex.py"
        stall_script.write_text(
            "#!/usr/bin/env python3\nimport sys, time\nsys.stdout.write('partial')\nsys.stdout.flush()\ntime.sleep(30)\n",
            encoding="utf-8",
        )
        os.chmod(stall_script, 0o700)

        old_cfg = self.app.brain.cfg
        self.app.brain.cfg = load_config(
            {
                "AUX_ENV_FILE": str(self.env_file),
                "AUX_CODEX_BIN": str(stall_script),
                "AUX_CODEX_HOME": str(self.fake_codex_home),
                "AUX_CODEX_SANDBOX_DIR": str(self.sandbox_dir),
                "AUX_CODEX_TIMEOUT_SECS": "1",
            }
        )
        try:
            t0 = time.monotonic()
            out = self.app.brain._call_codex_luna("You are AUX.", "Hello!", timeout=0.35)
            elapsed = time.monotonic() - t0
        finally:
            self.app.brain.cfg = old_cfg

        self.assertIsNone(out)
        self.assertEqual(self.app.brain.last_error_class, "codex_error:TimeoutExpired")
        self.assertLess(elapsed, 3.0)
        # Semaphore(2) must be cleanly released (able to acquire both slots immediately)
        self.assertTrue(self.app.brain._codex_sem.acquire(blocking=False))
        self.assertTrue(self.app.brain._codex_sem.acquire(blocking=False))
        self.app.brain._codex_sem.release()
        self.app.brain._codex_sem.release()


if __name__ == "__main__":
    unittest.main()
