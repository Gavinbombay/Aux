"""Round 2 feature & security tests: Codex 256 KiB cap, R2-A Loop Workbench, R2-D Intro Ducking Mixer & 3-SFX Packs."""

from __future__ import annotations

import base64
import io
import json
import math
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

from aux_app.auth import hash_pin
from aux_app.config import load_config
from aux_app.server import create_server

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def make_tone_wav(duration_secs: float = 2.5, freq_hz: float = 440.0, sample_rate: int = 22050) -> bytes:
    num_samples = int(duration_secs * sample_rate)
    pcm = bytearray()
    for i in range(num_samples):
        val = int(11000 * math.sin(2.0 * math.pi * freq_hz * (i / sample_rate)))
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


class Round2FeaturesTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.media_dir = root / "media"
        self.static_dir = root / "static"
        self.static_dir.mkdir(parents=True)
        (self.static_dir / "index.html").write_text("<html><body>AUX R2 Test</body></html>", encoding="utf-8")

        self.sandbox_dir = root / "empty-sandbox"
        self.sandbox_dir.mkdir(parents=True)
        os.chmod(self.sandbox_dir, 0o500)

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
                "AUX_CODEX_BIN": str(root / "no_codex"),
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

    # --- 1. Codex 256 KiB Aggregate Byte Cap + Prompt Fix ---
    def test_01_codex_luna_kills_process_exceeding_256kib_and_releases_semaphore(self) -> None:
        flood_script = Path(self.tmp.name) / "flood_codex.py"
        flood_script.write_text(
            "#!/usr/bin/env python3\nimport sys, time\n"
            "chunk = 'A' * 16384\n"
            "for _ in range(25):\n"
            "    sys.stdout.write(chunk)\n"
            "    sys.stdout.flush()\n"
            "time.sleep(10)\n",
            encoding="utf-8",
        )
        os.chmod(flood_script, 0o700)

        old_cfg = self.app.brain.cfg
        self.app.brain.cfg = load_config(
            {
                "AUX_ENV_FILE": str(self.env_file),
                "AUX_CODEX_BIN": str(flood_script),
                "AUX_CODEX_HOME": str(self.fake_codex_home),
                "AUX_CODEX_SANDBOX_DIR": str(self.sandbox_dir),
                "AUX_CODEX_TIMEOUT_SECS": "5",
            }
        )
        try:
            t0 = time.monotonic()
            out = self.app.brain._call_codex_luna("You are AUX.", "Hello!", timeout=5.0)
            elapsed = time.monotonic() - t0
        finally:
            self.app.brain.cfg = old_cfg

        self.assertIsNone(out)
        self.assertEqual(self.app.brain.last_error_class, "codex_error:OutputLimitExceeded")
        self.assertLess(elapsed, 3.0)
        # Semaphore(2) must be fully released
        self.assertTrue(self.app.brain._codex_sem.acquire(blocking=False))
        self.assertTrue(self.app.brain._codex_sem.acquire(blocking=False))
        self.app.brain._codex_sem.release()
        self.app.brain._codex_sem.release()

    def test_02_chat_system_prompt_prohibits_fake_audio_claim(self) -> None:
        seen_sys = []

        def fake_best(sys_p, usr_p):
            seen_sys.append(sys_p)
            return "I put together a track idea below - tap Open in Song Lab to create it!", "gpt-6-luna"

        self.app.brain.call_best_llm = fake_best
        sid = self._unlock()
        code, _, raw = self._req(
            "POST",
            "/api/aux/chat",
            {"message": "Make a chiptune song about escaping the Warden"},
            headers={"X-Aux-Session": sid},
        )
        self.assertEqual(code, 200)
        self.assertTrue(seen_sys)
        self.assertIn("NEVER claim you already made it", seen_sys[0])
        self.assertIn("Song Lab", json.loads(raw)["reply"])

    # --- 2. R2-A Sample-Continuous Loop Workbench ---
    def test_03_r2a_loop_workbench_creates_new_item_inheriting_expires_at(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        t_created = int(time.time()) - 3 * 86400
        expected_exp = t_created + 864000

        src_id, src_dir = self.app.vault.create_item_dir()
        (src_dir / "track.wav").write_bytes(make_tone_wav(2.8, 440.0))
        self.app.vault.register_item(
            item_id=src_id,
            kind="instrumental_beat",
            title="Cave Beat",
            duration_secs=2.8,
            formats=["wav"],
            created_at=t_created,
            expires_at=expected_exp,
        )

        code, _, raw = self._req(
            "POST",
            f"/api/aux/vault/{src_id}/loop",
            {"start": 0.2, "end": 2.4, "crossfade": 0.4, "title": "Cave Beat Seamless"},
            headers=hdrs,
        )
        self.assertEqual(code, 201, f"Loop failed: {raw}")
        data = json.loads(raw)
        new_item = data["item"]
        self.assertNotEqual(new_item["id"], src_id)
        self.assertEqual(new_item["title"], "Cave Beat Seamless")
        self.assertIn("mp3", new_item["formats"])
        self.assertIn("wav", new_item["formats"])
        # Must inherit exact source expires_at (never reset 10-day clock)
        src_item = self.app.vault.get_item(src_id)
        self.assertIsNotNone(src_item)
        self.assertEqual(new_item["expires_at"], src_item["expires_at"])
        # Original file untouched
        self.assertTrue((src_dir / "track.wav").is_file())
        # New loop files exist
        new_dir = self.media_dir / new_item["id"]
        self.assertTrue((new_dir / "track.mp3").is_file())
        self.assertTrue((new_dir / "track.wav").is_file())

    def test_04_r2a_loop_rejects_invalid_bounds_and_non_finite_values(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        src_id, src_dir = self.app.vault.create_item_dir()
        (src_dir / "track.wav").write_bytes(make_tone_wav(2.5, 330.0))
        self.app.vault.register_item(item_id=src_id, kind="vocal_song", title="Bounds Test", duration_secs=2.5, formats=["wav"])

        for bad in (
            {"start": -1.0, "end": 2.0, "crossfade": 0.3},
            {"start": 2.0, "end": 1.0, "crossfade": 0.2},
            {"start": 0.0, "end": 0.5, "crossfade": 0.1},
            {"start": 0.0, "end": 2.0, "crossfade": 0.9},
            {"start": 0.0, "end": 2.0, "crossfade": 0.01},
            {"start": 0.0, "end": 9.0, "crossfade": 0.3},
            {"start": "nan", "end": 2.0, "crossfade": 0.3},
            {"start": "inf", "end": 2.0, "crossfade": 0.3},
        ):
            c, _, _ = self._req("POST", f"/api/aux/vault/{src_id}/loop", bad, headers=hdrs)
            self.assertEqual(c, 400, f"Expected 400 for {bad}")

    # --- 3. R2-D Intro Ducking Mixer (Vault-Only CPU FFmpeg) ---
    def test_05_r2d_mix_intro_inherits_min_expires_at(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        now = int(time.time())
        exp_short = now + 4 * 86400
        exp_long = now + 9 * 86400

        v_id, v_dir = self.app.vault.create_item_dir()
        (v_dir / "track.wav").write_bytes(make_tone_wav(1.5, 520.0))
        self.app.vault.register_item(
            item_id=v_id, kind="voice_intro", title="Hey Welcome Back", duration_secs=1.5, formats=["wav"], expires_at=exp_short
        )

        b_id, b_dir = self.app.vault.create_item_dir()
        (b_dir / "track.wav").write_bytes(make_tone_wav(2.5, 220.0))
        self.app.vault.register_item(
            item_id=b_id, kind="instrumental_beat", title="Chiptune Bed", duration_secs=2.5, formats=["wav"], expires_at=exp_long
        )

        code, _, raw = self._req(
            "POST",
            "/api/aux/vault/mix-intro",
            {"voice_id": v_id, "bed_id": b_id, "title": "Official Channel Intro"},
            headers=hdrs,
        )
        self.assertEqual(code, 201, f"Mix failed: {raw}")
        data = json.loads(raw)
        item = data["item"]
        self.assertEqual(item["title"], "Official Channel Intro")
        self.assertIn("mp3", item["formats"])
        self.assertIn("wav", item["formats"])
        # Must inherit min(voice.expires_at, bed.expires_at) == exp_short
        v_item = self.app.vault.get_item(v_id)
        self.assertEqual(item["expires_at"], v_item["expires_at"])

    def test_06_r2d_mix_intro_rejects_missing_or_thumbnail(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        t_id, t_dir = self.app.vault.create_item_dir()
        (t_dir / "thumb.png").write_bytes(TINY_PNG)
        self.app.vault.register_item(item_id=t_id, kind="thumbnail", title="Thumb", formats=["png"])

        c1, _, _ = self._req("POST", "/api/aux/vault/mix-intro", {"voice_id": t_id, "bed_id": t_id}, headers=hdrs)
        self.assertEqual(c1, 400)
        c2, _, _ = self._req("POST", "/api/aux/vault/mix-intro", {"voice_id": "item_missing1", "bed_id": t_id}, headers=hdrs)
        self.assertEqual(c2, 404)

    # --- 4. R2-D Dual-Key 3-SFX Minecraft Pack Exporter ---
    def test_07_r2d_sfx_pack_java_zip_and_bedrock_mcpack_all_3_slots(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}

        ids = {}
        for slot, title in (
            ("level_up", "Coin Ding\r\nSparkle"),
            ("boss_entrance", "Warden Roar \u2014 Deep"),
            ("victory_fanfare", "Victory Horns"),
        ):
            iid, idir = self.app.vault.create_item_dir()
            (idir / "track.wav").write_bytes(make_tone_wav(0.4, 600.0))
            self.app.vault.register_item(item_id=iid, kind="sfx", title=title, duration_secs=0.4, formats=["wav"])
            ids[slot] = iid

        qs = f"level_up={ids['level_up']}&boss_entrance={ids['boss_entrance']}&victory_fanfare={ids['victory_fanfare']}"

        # Java .zip
        cj, hj, raw_j = self._req("GET", f"/api/aux/vault/sfx-pack.zip?{qs}", headers=hdrs)
        self.assertEqual(cj, 200)
        self.assertEqual(hj.get("Content-Type"), "application/zip")
        with zipfile.ZipFile(io.BytesIO(raw_j), "r") as zf:
            names = zf.namelist()
            self.assertIn("pack.mcmeta", names)
            self.assertIn("pack.png", names)
            self.assertIn("assets/minecraft/sounds.json", names)
            self.assertIn("assets/minecraft/lang/en_us.json", names)
            for s in ("level_up", "boss_entrance", "victory_fanfare"):
                self.assertIn(f"assets/minecraft/sounds/aux_sfx/{s}.ogg", names)

            mcmeta = json.loads(zf.read("pack.mcmeta"))
            self.assertEqual(mcmeta["pack"]["supported_formats"], {"min_inclusive": 34, "max_inclusive": 64})
            sounds = json.loads(zf.read("assets/minecraft/sounds.json"))
            self.assertIn("entity.player.levelup", sounds)
            self.assertIn("entity.ender_dragon.growl", sounds)
            self.assertIn("ui.toast.challenge_complete", sounds)
            self.assertFalse(sounds["entity.player.levelup"]["sounds"][0]["stream"])
            lang = json.loads(zf.read("assets/minecraft/lang/en_us.json"))
            self.assertNotIn("\n", lang["aux.sfx.level_up.name"])
            self.assertNotIn("\u2014", lang["aux.sfx.boss_entrance.name"])

        # Bedrock .mcpack
        cb, hb, raw_b = self._req("GET", f"/api/aux/vault/sfx-pack.mcpack?{qs}", headers=hdrs)
        self.assertEqual(cb, 200)
        self.assertIn("mycraft-sfx-pack.mcpack", hb.get("Content-Disposition", ""))
        self.assertEqual(hb.get("X-Content-Type-Options"), "nosniff")
        with zipfile.ZipFile(io.BytesIO(raw_b), "r") as zf:
            names = zf.namelist()
            self.assertIn("manifest.json", names)
            self.assertIn("pack_icon.png", names)
            self.assertIn("sounds/sound_definitions.json", names)
            self.assertIn("texts/languages.json", names)
            self.assertIn("texts/en_US.lang", names)
            for s in ("level_up", "boss_entrance", "victory_fanfare"):
                self.assertIn(f"sounds/aux_sfx/{s}.ogg", names)

            man = json.loads(zf.read("manifest.json"))
            self.assertEqual(man["format_version"], 2)
            self.assertNotEqual(man["header"]["uuid"], man["modules"][0]["uuid"])

            sdefs = json.loads(zf.read("sounds/sound_definitions.json"))["sound_definitions"]
            self.assertEqual(sdefs["random.levelup"]["category"], "player")
            self.assertEqual(sdefs["mob.enderdragon.growl"]["category"], "hostile")
            self.assertEqual(sdefs["random.totem"]["category"], "player")
            for k in ("random.levelup", "mob.enderdragon.growl", "random.totem"):
                self.assertFalse(sdefs[k]["sounds"][0]["stream"])
                self.assertFalse(sdefs[k]["sounds"][0]["name"].endswith(".ogg"))

            lang_txt = zf.read("texts/en_US.lang").decode("utf-8")
            self.assertEqual(len(lang_txt.splitlines()), 3)
            self.assertNotIn("\u2014", lang_txt)

            icon = zf.read("pack_icon.png")
            self.assertTrue(icon.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(struct.unpack(">II", icon[16:24]), (256, 256))

    def test_08_r2d_sfx_pack_rejects_empty_and_unknown_slots_and_exposes_sfx_slots(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        c_empty, _, _ = self._req("GET", "/api/aux/vault/sfx-pack.zip", headers=hdrs)
        self.assertEqual(c_empty, 400)
        c_bad, _, _ = self._req("GET", "/api/aux/vault/sfx-pack.mcpack?evil_slot=item_1234", headers=hdrs)
        self.assertEqual(c_bad, 400)

        c_v, _, raw_v = self._req("GET", "/api/aux/vault", headers=hdrs)
        self.assertEqual(c_v, 200)
        slots = json.loads(raw_v)["sfx_slots"]
        self.assertEqual([s["id"] for s in slots], ["level_up", "boss_entrance", "victory_fanfare"])
        self.assertIn("/playsound", slots[0]["java_cmd"])
        self.assertIn("/playsound", slots[0]["bedrock_cmd"])



    def test_09_codex_luna_nonblocking_stdin_times_out_when_child_ignores_large_prompt(self) -> None:
        # Child never reads stdin and sleeps 30s; prompt > 256 KiB exceeds OS pipe buffer (64 KiB).
        # Non-blocking EVENT_WRITE inside selector loop must time out cleanly without hanging.
        ignore_stdin_script = Path(self.tmp.name) / "ignore_stdin_codex.py"
        ignore_stdin_script.write_text(
            "#!/usr/bin/env python3\nimport time\ntime.sleep(30)\n",
            encoding="utf-8",
        )
        os.chmod(ignore_stdin_script, 0o700)

        old_cfg = self.app.brain.cfg
        self.app.brain.cfg = load_config(
            {
                "AUX_ENV_FILE": str(self.env_file),
                "AUX_CODEX_BIN": str(ignore_stdin_script),
                "AUX_CODEX_HOME": str(self.fake_codex_home),
                "AUX_CODEX_SANDBOX_DIR": str(self.sandbox_dir),
                "AUX_CODEX_TIMEOUT_SECS": "1",
            }
        )
        spawned_procs = []
        orig_spawn = self.app.brain._spawn_codex

        def spy_spawn(cmd, env):
            p = orig_spawn(cmd, env)
            spawned_procs.append(p)
            return p

        huge_prompt = "Hello Creator! " * 20000
        self.app.brain._spawn_codex = spy_spawn
        try:
            t0 = time.monotonic()
            out = self.app.brain._call_codex_luna("You are AUX.", huge_prompt, timeout=0.35)
            elapsed = time.monotonic() - t0
        finally:
            self.app.brain._spawn_codex = orig_spawn
            self.app.brain.cfg = old_cfg

        self.assertIsNone(out)
        self.assertEqual(self.app.brain.last_error_class, "codex_error:TimeoutExpired")
        self.assertLess(elapsed, 3.0)
        self.assertEqual(len(spawned_procs), 1)
        child_proc = spawned_procs[0]
        self.assertIsNotNone(child_proc.poll())
        with self.assertRaises(ProcessLookupError):
            os.kill(child_proc.pid, 0)
        self.assertTrue(self.app.brain._codex_sem.acquire(blocking=False))
        self.assertTrue(self.app.brain._codex_sem.acquire(blocking=False))
        self.app.brain._codex_sem.release()
        self.app.brain._codex_sem.release()


if __name__ == "__main__":
    unittest.main()
