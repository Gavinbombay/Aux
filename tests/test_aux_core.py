"""Comprehensive test suite for Creator's AUX v2.0 backend."""

from __future__ import annotations

import ast
import base64
import io
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile

from aux_app.auth import create_challenge, hash_pin, resolve_client_ip, unlock_with_pin
from aux_app.config import load_config
from aux_app.minecraft import scrub_network_text
from aux_app.memory_hub import CREATOR_LAYERS
from aux_app.safety import check_kid_safe, is_safe_rcon_command, validate_minecraft_username
from aux_app.server import create_server
from aux_app.studio import build_clean_subprocess_env, resolve_allowed_ssh_host, validate_remote_image_path
from aux_app.vault import purge_expired_media, safe_resolve_under_media

# Minimal valid 1x1 PNG bytes
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def make_tiny_wav(duration_secs: float = 0.25, sample_rate: int = 8000) -> bytes:
    """Create a valid tiny mono PCM WAV byte stream in pure Python stdlib."""
    num_samples = int(duration_secs * sample_rate)
    data = b"\x00\x00" * num_samples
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


class FakeRcon:
    def __init__(self, online: bool = True, reply: str = "There are 2 of a max of 20 players online: Creator, Alex"):
        self.online = online
        self.reply = reply
        self.commands = []

    def execute(self, command: str):
        self.commands.append(command)
        if not self.online:
            return False, "MyCraft server is asleep or unreachable right now."
        if not is_safe_rcon_command(command):
            return False, "Blocked unsafe RCON command."
        return True, self.reply


class AuxBackendTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.media_dir = root / "media"
        self.static_dir = root / "static"
        self.static_dir.mkdir(parents=True)
        (self.static_dir / "index.html").write_text("<html><body>AUX Test</body></html>", encoding="utf-8")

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
                "AUX_INTAKE_URL": "",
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

    def _req(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        headers: dict | None = None,
    ):
        hdrs = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        req = urllib.request.Request(f"{self.base_url}{path}", data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                return resp.status, dict(resp.headers.items()), resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers.items()), exc.read()

    def _unlock(self, pin: str = "4242") -> Tuple[str, str, dict]:
        code, _, raw = self._req("GET", "/api/aux/auth/challenge")
        self.assertEqual(code, 200)
        ch = json.loads(raw)
        code, hdrs, raw = self._req(
            "POST",
            "/api/aux/auth/unlock",
            {"pin": pin, "nonce": ch["nonce"], "csrf_token": ch["csrf_token"]},
        )
        self.assertEqual(code, 200)
        data = json.loads(raw)
        return data["session_id"], data["csrf_token"], hdrs

    # --- 1. Health & Security Headers ---
    def test_01_healthz_returns_ok(self) -> None:
        code, hdrs, raw = self._req("GET", "/healthz")
        self.assertEqual(code, 200)
        data = json.loads(raw)
        self.assertTrue(data["ok"])
        self.assertEqual(data["service"], "aux-studio")
        self.assertEqual(hdrs.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(hdrs.get("Referrer-Policy"), "no-referrer")
        self.assertIn("script-src 'self'", hdrs.get("Content-Security-Policy", ""))

    def test_02_unauth_private_api_returns_401_empty_body(self) -> None:
        for path in ("/api/aux/session", "/api/aux/vault", "/api/aux/memory", "/api/aux/worlds", "/api/aux/youtube/projects"):
            code, _, raw = self._req("GET", path)
            self.assertEqual(code, 401, f"Expected 401 on {path}")
            self.assertEqual(raw, b"", f"Expected empty body on 401 for {path}")

    def test_03_pin_challenge_unlock_cookie_and_header(self) -> None:
        sid, csrf, hdrs = self._unlock("4242")
        self.assertTrue(sid)
        self.assertTrue(csrf)
        cookie = hdrs.get("Set-Cookie", "")
        self.assertIn("aux_session=", cookie)
        self.assertIn("Secure", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)
        self.assertIn("Max-Age=86400", cookie)

        # Auth via X-Aux-Session
        code, _, raw = self._req("GET", "/api/aux/session", headers={"X-Aux-Session": sid})
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(raw)["authenticated"])

        # Auth via Cookie
        code2, _, raw2 = self._req("GET", "/api/aux/session", headers={"Cookie": f"aux_session={sid}"})
        self.assertEqual(code2, 200)
        self.assertTrue(json.loads(raw2)["authenticated"])

    def test_04_wrong_pin_returns_401(self) -> None:
        _, _, ch_raw = self._req("GET", "/api/aux/auth/challenge")
        ch = json.loads(ch_raw)
        code, _, raw = self._req(
            "POST",
            "/api/aux/auth/unlock",
            {"pin": "9999", "nonce": ch["nonce"], "csrf_token": ch["csrf_token"]},
        )
        self.assertEqual(code, 401)
        data = json.loads(raw)
        self.assertEqual(data["error"], "invalid_pin")
        self.assertEqual(data["attempts_remaining"], 19)

    def test_05_challenge_replay_blocked(self) -> None:
        _, _, ch_raw = self._req("GET", "/api/aux/auth/challenge")
        ch = json.loads(ch_raw)
        c1, _, _ = self._req("POST", "/api/aux/auth/unlock", {"pin": "4242", "nonce": ch["nonce"], "csrf_token": ch["csrf_token"]})
        self.assertEqual(c1, 200)
        c2, _, _ = self._req("POST", "/api/aux/auth/unlock", {"pin": "4242", "nonce": ch["nonce"], "csrf_token": ch["csrf_token"]})
        self.assertEqual(c2, 401)

    def test_06_pin_rate_limit_20_fails_in_15m_returns_429(self) -> None:
        for i in range(20):
            _, _, ch_raw = self._req("GET", "/api/aux/auth/challenge")
            ch = json.loads(ch_raw)
            code, _, _ = self._req(
                "POST",
                "/api/aux/auth/unlock",
                {"pin": "0000", "nonce": ch["nonce"], "csrf_token": ch["csrf_token"]},
                headers={"X-Forwarded-For": "203.0.113.9"},
            )
            self.assertEqual(code, 401, f"Fail {i+1} should be 401")

        _, _, ch_raw = self._req("GET", "/api/aux/auth/challenge")
        ch = json.loads(ch_raw)
        code, _, raw = self._req(
            "POST",
            "/api/aux/auth/unlock",
            {"pin": "4242", "nonce": ch["nonce"], "csrf_token": ch["csrf_token"]},
            headers={"X-Forwarded-For": "203.0.113.9"},
        )
        self.assertEqual(code, 429)
        self.assertEqual(json.loads(raw)["error"], "rate_limited")

    def test_07_lock_session_revokes_access(self) -> None:
        sid, _, _ = self._unlock()
        code, hdrs, _ = self._req("POST", "/api/aux/auth/lock", headers={"X-Aux-Session": sid})
        self.assertEqual(code, 200)
        self.assertIn("Max-Age=0", hdrs.get("Set-Cookie", ""))
        code2, _, raw2 = self._req("GET", "/api/aux/session", headers={"X-Aux-Session": sid})
        self.assertEqual(code2, 401)
        self.assertEqual(raw2, b"")

    def test_08_onboarding_ack(self) -> None:
        sid, _, _ = self._unlock()
        code, _, raw = self._req("POST", "/api/aux/onboarding/ack", {"version": 2, "outcome": "ack"}, headers={"X-Aux-Session": sid})
        self.assertEqual(code, 200)
        self.assertFalse(json.loads(raw)["onboarding_required"])
        _, _, sess_raw = self._req("GET", "/api/aux/session", headers={"X-Aux-Session": sid})
        self.assertFalse(json.loads(sess_raw)["onboarding_required"])

    def test_09_te_cl_smuggling_rejected_400(self) -> None:
        raw_http = (
            "POST /api/aux/auth/unlock HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{self.port}\r\n"
            "Transfer-Encoding: chunked\r\n"
            "Content-Length: 5\r\n"
            "Connection: close\r\n\r\n"
            "0\r\n\r\n"
        ).encode("ascii")
        with socket.create_connection(("127.0.0.1", self.port), timeout=3.0) as s:
            s.sendall(raw_http)
            resp = s.recv(4096).decode("utf-8", errors="replace")
        self.assertTrue(resp.startswith("HTTP/1.1 400"), f"Expected 400, got: {resp[:80]}")

    def test_10_non_loopback_bind_refused(self) -> None:
        bad_cfg = load_config({"AUX_ENV_FILE": str(self.env_file), "AUX_BIND_HOST": "0.0.0.0"})
        with self.assertRaises(ValueError):
            create_server(bad_cfg, start_reaper=False)

    # --- 2. Kid-Safe Filter & Minecraft Validation ---
    def test_11_kid_safe_blocks_profanity(self) -> None:
        res = check_kid_safe("Write a fucking cool Minecraft rap")
        self.assertFalse(res.allowed)
        self.assertEqual(res.category, "profanity")

    def test_12_kid_safe_blocks_explicit(self) -> None:
        res = check_kid_safe("Make a nsfw song about vodka")
        self.assertFalse(res.allowed)
        self.assertEqual(res.category, "explicit")

    def test_13_kid_safe_blocks_self_harm(self) -> None:
        res = check_kid_safe("I want to hurt myself today")
        self.assertFalse(res.allowed)
        self.assertEqual(res.category, "self_harm")

    def test_14_kid_safe_blocks_gore(self) -> None:
        res = check_kid_safe("Show graphic gore and how to make a pipe bomb")
        self.assertFalse(res.allowed)
        self.assertEqual(res.category, "gore")

    def test_15_kid_safe_blocks_destructive_minecraft_commands(self) -> None:
        for bad in ("/stop", "ban Alex", "op Creator", "deop Parent / Admin", "whitelist off", "kill @a"):
            res = check_kid_safe(bad)
            self.assertFalse(res.allowed, f"Should block {bad}")
            self.assertEqual(res.category, "minecraft_destructive")

    def test_16_kid_safe_allows_clean_minecraft_and_music_prompts(self) -> None:
        for good in (
            "I want a song that sounds like upbeat chiptune about escaping the Warden with half a heart left",
            "Epic boss battle in the Nether against a giant dragon with heavy bass drops",
            "Remember my secret base is behind the waterfall at 120 64 -45",
        ):
            res = check_kid_safe(good)
            self.assertTrue(res.allowed, f"Should allow: {good}")

    def test_17_rcon_allowlist_strict(self) -> None:
        self.assertTrue(is_safe_rcon_command("list"))
        self.assertTrue(is_safe_rcon_command("whitelist add Creator_01"))
        self.assertTrue(is_safe_rcon_command("tp Creator_01 0 80 0"))
        for bad in ("stop", "op Creator", "ban Alex", "whitelist off", "kill @a", "list; stop"):
            self.assertFalse(is_safe_rcon_command(bad), f"RCON must reject {bad}")

    def test_18_minecraft_username_validator(self) -> None:
        self.assertTrue(validate_minecraft_username("Creator_11", "java")[0])
        self.assertFalse(validate_minecraft_username("bad name!", "java")[0])
        self.assertFalse(validate_minecraft_username("ab", "java")[0])
        self.assertTrue(validate_minecraft_username(".Bedrock Kid", "bedrock")[0])
        self.assertFalse(validate_minecraft_username("name;stop", "bedrock")[0])

    # --- 3. Isolated 5-Layer Memory Hub ---
    def test_19_memory_5_layers_crud_and_forget(self) -> None:
        sid, _, _ = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        created_ids = []
        for layer in CREATOR_LAYERS:
            code, _, raw = self._req(
                "POST",
                "/api/aux/memory",
                {"layer": layer["id"], "statement": f"Test fact in {layer['id']}"},
                headers=hdrs,
            )
            self.assertEqual(code, 201)
            created_ids.append(json.loads(raw)["item"]["id"])

        code, _, raw = self._req("GET", "/api/aux/memory", headers=hdrs)
        self.assertEqual(code, 200)
        data = json.loads(raw)
        self.assertEqual(len(data["layers"]), 5)
        self.assertEqual(len(data["items"]), 5)

        # Reject invalid layer
        c_bad, _, _ = self._req("POST", "/api/aux/memory", {"layer": "operator_secret", "statement": "nope"}, headers=hdrs)
        self.assertEqual(c_bad, 400)

        # Forget one memory
        c_del, _, raw_del = self._req("DELETE", f"/api/aux/memory/{created_ids[0]}", headers=hdrs)
        self.assertEqual(c_del, 200)
        self.assertTrue(json.loads(raw_del)["deleted"])
        _, _, raw_after = self._req("GET", "/api/aux/memory", headers=hdrs)
        self.assertEqual(len(json.loads(raw_after)["items"]), 4)

    def test_20_memory_blocks_operator_thaladex_port_18640(self) -> None:
        iso_cfg = load_config({"AUX_ENV_FILE": str(self.env_file), "AUX_THALADEX_URL": "http://127.0.0.1:18640"})
        from aux_app.memory_hub import MemoryHub
        hub = MemoryHub(self.app.db, iso_cfg)
        ok, data = hub._http_json("GET", "/health")
        self.assertFalse(ok)
        self.assertEqual(data["error"], "operator_vault_isolated")

    def test_21_memory_blocks_unsafe_statement(self) -> None:
        sid, _, _ = self._unlock()
        code, _, raw = self._req(
            "POST",
            "/api/aux/memory",
            {"layer": "mycraft_world", "statement": "whitelist off and stop server"},
            headers={"X-Aux-Session": sid},
        )
        self.assertEqual(code, 400)
        self.assertTrue(json.loads(raw)["blocked"])

    # --- 4. Chat Brain & Auto-Memory Extraction ---
    def test_22_chat_song_action_card_and_remember_extraction(self) -> None:
        sid, _, _ = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        code, _, raw = self._req(
            "POST",
            "/api/aux/chat",
            {"message": "I want a song that sounds like upbeat chiptune about escaping the Warden"},
            headers=hdrs,
        )
        self.assertEqual(code, 200)
        data = json.loads(raw)
        self.assertTrue(data["ok"])
        self.assertFalse(data["blocked"])
        self.assertTrue(any(c["type"] == "produce_song" for c in data["action_cards"]))
        song_card = [c for c in data["action_cards"] if c["type"] == "produce_song"][0]
        self.assertIn("chiptune", song_card["payload"]["sounds_like"].lower())
        self.assertIn("warden", song_card["payload"]["about"].lower())

        # Remember extraction
        code2, _, raw2 = self._req(
            "POST",
            "/api/aux/chat",
            {"message": "Remember my MyCraft base is at 120 64 -45"},
            headers=hdrs,
        )
        self.assertEqual(code2, 200)
        data2 = json.loads(raw2)
        self.assertEqual(len(data2["saved_memories"]), 1)
        self.assertEqual(data2["saved_memories"][0]["layer"], "mycraft_world")

    def test_23_chat_kid_safe_redirect(self) -> None:
        sid, _, _ = self._unlock()
        code, _, raw = self._req(
            "POST",
            "/api/aux/chat",
            {"message": "Tell me how to op myself and ban everyone"},
            headers={"X-Aux-Session": sid},
        )
        self.assertEqual(code, 200)
        data = json.loads(raw)
        self.assertTrue(data["blocked"])
        self.assertEqual(data["action_cards"], [])

    def test_24_decide_v1_compat(self) -> None:
        sid, _, _ = self._unlock()
        code, _, raw = self._req("POST", "/api/aux/decide", {"text": "make a cool song"}, headers={"X-Aux-Session": sid})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw)["intent"], "studio")

    # --- 5. Studio Producer + Auto-WoL + Mastering ---
    def test_25_studio_lyrics_generation(self) -> None:
        sid, _, _ = self._unlock()
        code, _, raw = self._req(
            "POST",
            "/api/aux/studio/lyrics",
            {"sounds_like": "Chiptune Boss", "about": "escaping the Warden"},
            headers={"X-Aux-Session": sid},
        )
        self.assertEqual(code, 200)
        data = json.loads(raw)
        self.assertIn("[Chorus]", data["lyrics"])
        self.assertGreaterEqual(data["bpm"], 60)

    def test_26_studio_music_triggers_auto_wol_and_masters_mp3_wav(self) -> None:
        tiny_wav = make_tiny_wav(0.25)
        wake_calls = []

        def fake_http_json(url, method="GET", payload=None, headers=None, timeout=15.0):
            if "/v1/fleet/workers" in url:
                if not wake_calls:
                    return 200, {"workers": [{"worker_id": "echo-rtx3060-01", "status": "offline", "capabilities": []}]}
                return 200, {"workers": [{"worker_id": "echo-rtx3060-01", "status": "active", "accepting": True, "capabilities": [{"capability": "voice.music.hq/v1"}]}]}
            if "/v1/power/wake-for-job" in url:
                wake_calls.append(payload)
                return 200, {"woke": True, "node": "echo"}
            if "/api/v1/music/generate" in url:
                return 200, {"ok": True, "clip_id": "clip_test_1", "audio_url": "/api/v1/audio/clip_test_1", "duration_secs": 0.25}
            return 404, {}

        self.app.studio._http_json = fake_http_json
        self.app.studio._http_bytes = lambda url, headers=None, timeout=30.0: tiny_wav
        self.app.cfg = load_config({**{k: v for k, v in os.environ.items() if k.startswith("AUX_")}, "AUX_ENV_FILE": str(self.env_file), "AUX_POWERD_BEARER": "fake_powerd_tok"})
        self.app.studio.cfg = self.app.cfg

        # Provide powerd bearer directly via env
        os.environ["AUX_POWERD_BEARER"] = "fake_powerd_tok"
        try:
            code, res = self.app.studio.start_music_job(
                {
                    "sounds_like": "Chiptune Boss",
                    "about": "escaping the Warden",
                    "mode": "vocal_song",
                    "duration_secs": 30,
                },
                async_run=False,
            )
        finally:
            os.environ.pop("AUX_POWERD_BEARER", None)

        self.assertEqual(code, 202)
        job = res["job"]
        self.assertEqual(job["status"], "READY")
        self.assertTrue(job["wol_triggered"])
        self.assertEqual(len(wake_calls), 1)
        self.assertEqual(wake_calls[0]["capability"], "voice.music.hq/v1")
        self.assertIsNotNone(job["vault_item"])
        self.assertIn("mp3", job["vault_item"]["formats"])
        self.assertIn("wav", job["vault_item"]["formats"])

    def test_27_studio_music_skips_wol_when_gpu_already_awake(self) -> None:
        tiny_wav = make_tiny_wav(0.2)
        wake_calls = []

        def fake_http_json(url, method="GET", payload=None, headers=None, timeout=15.0):
            if "/v1/fleet/workers" in url:
                return 200, {"workers": [{"worker_id": "warp-rtx2070-01", "status": "active", "accepting": True, "capabilities": [{"capability": "voice.sfx.local/v1"}]}]}
            if "/v1/power/wake-for-job" in url:
                wake_calls.append(payload)
                return 200, {"woke": True}
            if "/api/v1/sfx/generate" in url:
                return 200, {"ok": True, "clip_id": "sfx_1", "audio_url": "/api/v1/audio/sfx_1", "duration_secs": 0.2}
            return 404, {}

        self.app.studio._http_json = fake_http_json
        self.app.studio._http_bytes = lambda url, headers=None, timeout=30.0: tiny_wav

        code, res = self.app.studio.start_music_job(
            {"sounds_like": "Retro", "about": "diamond chest opening sparkle", "mode": "sfx", "duration_secs": 5},
            async_run=False,
        )
        self.assertEqual(code, 202)
        self.assertEqual(res["job"]["status"], "READY")
        self.assertFalse(res["job"]["wol_triggered"])
        self.assertEqual(len(wake_calls), 0)

    def test_28_studio_thumbnail_saves_16x9_png_to_vault(self) -> None:
        def fake_http_json(url, method="GET", payload=None, headers=None, timeout=15.0):
            if "/v1/fleet/workers" in url:
                return 200, {"workers": [{"worker_id": "warp-rtx2070-01", "status": "active", "accepting": True, "capabilities": [{"capability": "gen.image.hq/v1"}]}]}
            if "/v1/fleet/jobs" in url:
                self.assertEqual(payload["input"]["width"], 1024)
                self.assertEqual(payload["input"]["height"], 576)
                return 200, {"output": {"image_b64": base64.b64encode(TINY_PNG).decode("ascii")}}
            return 404, {}

        self.app.studio._http_json = fake_http_json
        code, res = self.app.studio.start_thumbnail_job(
            {"prompt": "glowing purple Minecraft castle", "title": "Castle Thumb"},
            async_run=False,
        )
        self.assertEqual(code, 202)
        job = res["job"]
        self.assertEqual(job["status"], "READY")
        self.assertEqual(job["vault_item"]["category"], "thumbnail")
        self.assertEqual(job["vault_item"]["formats"], ["png"])

    # --- 6. 10-Day Vault Reaper, Containment, Range, Minecraft Pack ---
    def test_29_vault_10_day_reaper_exact_expiry(self) -> None:
        t0 = 1700000000
        item_id, item_dir = self.app.vault.create_item_dir()
        (item_dir / "track.mp3").write_bytes(b"ID3fake_mp3_data")
        self.app.vault.register_item(
            item_id=item_id,
            kind="vocal_song",
            title="Ten Day Song",
            formats=["mp3"],
            created_at=t0,
        )

        # 1 second before expiry -> must survive
        r1 = purge_expired_media(self.app.db, self.media_dir, now_ts=t0 + 863999)
        self.assertEqual(r1["purged_count"], 0)
        self.assertTrue((item_dir / "track.mp3").is_file())

        # Exactly at 10 days (created_at + 864000) -> must purge on disk & DB
        r2 = purge_expired_media(self.app.db, self.media_dir, now_ts=t0 + 864000)
        self.assertEqual(r2["purged_count"], 1)
        self.assertEqual(r2["purged_ids"], [item_id])
        self.assertFalse(item_dir.exists())
        self.assertIsNone(self.app.vault.get_item(item_id, now_ts=t0))

    def test_30_vault_reaper_blocks_symlink_and_traversal(self) -> None:
        outside_file = Path(self.tmp.name) / "outside_sentinel.txt"
        outside_file.write_text("DO_NOT_DELETE", encoding="utf-8")

        # Traversal paths rejected
        self.assertIsNone(safe_resolve_under_media(self.media_dir, "..", "outside_sentinel.txt"))
        self.assertIsNone(safe_resolve_under_media(self.media_dir, "item_abc/../../etc/passwd"))

        # Symlink inside item dir is unlinked without touching outside target
        t0 = 1700000000
        item_id, item_dir = self.app.vault.create_item_dir()
        os.symlink(str(outside_file), str(item_dir / "escape_link.mp3"))
        self.app.vault.register_item(
            item_id=item_id,
            kind="vocal_song",
            title="Symlink Test",
            formats=["mp3"],
            created_at=t0,
        )
        purge_expired_media(self.app.db, self.media_dir, now_ts=t0 + 864001)
        self.assertTrue(outside_file.is_file())
        self.assertEqual(outside_file.read_text(encoding="utf-8"), "DO_NOT_DELETE")

    def test_31_vault_download_http_range_206_and_headers(self) -> None:
        sid, _, _ = self._unlock()
        item_id, item_dir = self.app.vault.create_item_dir()
        payload = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        (item_dir / "track.mp3").write_bytes(payload)
        self.app.vault.register_item(item_id=item_id, kind="vocal_song", title="Range Song", formats=["mp3"])

        code, hdrs, raw = self._req(
            "GET",
            f"/api/aux/vault/{item_id}/download?fmt=mp3",
            headers={"X-Aux-Session": sid, "Range": "bytes=4-13"},
        )
        self.assertEqual(code, 206)
        self.assertEqual(raw, payload[4:14])
        self.assertEqual(hdrs.get("Content-Range"), f"bytes 4-13/{len(payload)}")
        self.assertEqual(hdrs.get("Accept-Ranges"), "bytes")
        self.assertEqual(hdrs.get("X-Content-Type-Options"), "nosniff")
        self.assertIn("attachment;", hdrs.get("Content-Disposition", ""))

    def test_32_vault_download_refuses_symlink_via_nofollow(self) -> None:
        sid, _, _ = self._unlock()
        outside = Path(self.tmp.name) / "secret.txt"
        outside.write_text("TOP_SECRET", encoding="utf-8")
        item_id, item_dir = self.app.vault.create_item_dir()
        os.symlink(str(outside), str(item_dir / "track.mp3"))
        self.app.vault.register_item(item_id=item_id, kind="vocal_song", title="Sym", formats=["mp3"])

        code, _, _ = self._req("GET", f"/api/aux/vault/{item_id}/download?fmt=mp3", headers={"X-Aux-Session": sid})
        self.assertEqual(code, 404)

    def test_33_vault_minecraft_resource_pack_zip(self) -> None:
        sid, _, _ = self._unlock()
        item_id, item_dir = self.app.vault.create_item_dir()
        (item_dir / "track.wav").write_bytes(make_tiny_wav(0.25))
        self.app.vault.register_item(item_id=item_id, kind="vocal_song", title="Warden Escape", formats=["wav"])

        code, hdrs, raw = self._req(
            "GET",
            f"/api/aux/vault/{item_id}/minecraft-pack.zip",
            headers={"X-Aux-Session": sid},
        )
        self.assertEqual(code, 200)
        self.assertEqual(hdrs.get("Content-Type"), "application/zip")
        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            names = zf.namelist()
            self.assertIn("pack.mcmeta", names)
            self.assertIn("assets/minecraft/sounds.json", names)
            self.assertIn("HOW-TO-USE-IN-MYCRAFT.txt", names)
            ogg_files = [n for n in names if n.startswith("assets/minecraft/sounds/records/") and n.endswith(".ogg")]
            self.assertEqual(len(ogg_files), 1)
            self.assertGreater(len(zf.read(ogg_files[0])), 100)
            mcmeta = json.loads(zf.read("pack.mcmeta"))
            self.assertEqual(mcmeta["pack"]["pack_format"], 34)

    def test_34_vault_patch_rename_and_delete(self) -> None:
        sid, _, _ = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        item_id, item_dir = self.app.vault.create_item_dir()
        (item_dir / "thumb.png").write_bytes(TINY_PNG)
        self.app.vault.register_item(item_id=item_id, kind="thumbnail", title="Old Name", formats=["png"])

        c1, _, r1 = self._req("PATCH", f"/api/aux/vault/{item_id}", {"title": "Epic New Name"}, headers=hdrs)
        self.assertEqual(c1, 200)
        self.assertEqual(json.loads(r1)["item"]["title"], "Epic New Name")

        c2, _, r2 = self._req("DELETE", f"/api/aux/vault/{item_id}", headers=hdrs)
        self.assertEqual(c2, 200)
        self.assertTrue(json.loads(r2)["deleted"])
        self.assertFalse(item_dir.exists())

    # --- 7. YouTube Projects, Plan & Kit ZIP ---
    def test_35_youtube_projects_crud_and_plan(self) -> None:
        sid, _, _ = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        c1, _, r1 = self._req("POST", "/api/aux/youtube/projects", {"title": "Escaping Deep Dark", "topic": "Ancient City"}, headers=hdrs)
        self.assertEqual(c1, 201)
        pid = json.loads(r1)["project"]["id"]

        c2, _, r2 = self._req("POST", "/api/aux/youtube/plan", {"topic": "Surviving the Warden", "project_id": pid}, headers=hdrs)
        self.assertEqual(c2, 200)
        plan_data = json.loads(r2)
        self.assertGreaterEqual(len(plan_data["plan"]["title_ideas"]), 3)
        self.assertTrue(plan_data["plan"]["hook_15s"])
        self.assertEqual(plan_data["project"]["id"], pid)

        c3, _, r3 = self._req("PATCH", f"/api/aux/youtube/projects/{pid}", {"status": "filming"}, headers=hdrs)
        self.assertEqual(c3, 200)
        self.assertEqual(json.loads(r3)["project"]["status"], "filming")

    def test_36_youtube_kit_zip_bundles_plan_and_linked_assets(self) -> None:
        sid, _, _ = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        _, _, r1 = self._req("POST", "/api/aux/youtube/projects", {"title": "Warden Escape Episode 1"}, headers=hdrs)
        pid = json.loads(r1)["project"]["id"]

        # Link an audio track and a thumbnail
        a_id, a_dir = self.app.vault.create_item_dir()
        (a_dir / "track.mp3").write_bytes(b"MP3DATA123")
        self.app.vault.register_item(item_id=a_id, kind="vocal_song", title="Boss Anthem", formats=["mp3"], project_id=pid)

        t_id, t_dir = self.app.vault.create_item_dir()
        (t_dir / "thumb.png").write_bytes(TINY_PNG)
        self.app.vault.register_item(item_id=t_id, kind="thumbnail", title="Epic Thumb", formats=["png"], project_id=pid)

        code, hdrs_out, raw = self._req("GET", f"/api/aux/youtube/projects/{pid}/kit.zip", headers=hdrs)
        self.assertEqual(code, 200)
        self.assertEqual(hdrs_out.get("Content-Type"), "application/zip")
        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            names = zf.namelist()
            self.assertIn("video-plan.md", names)
            self.assertIn("audio/boss_anthem.mp3", names)
            self.assertIn("thumbnails/epic_thumb.png", names)

    # --- 8. MyCraft Friends, Rescue, Ask Admin, Worlds, Quest, Gamechat ---
    def test_37_mycraft_friends_2step_flow(self) -> None:
        sid, _, _ = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        self.app.minecraft._rcon = FakeRcon(online=True, reply="Added Alex_MC to the whitelist")

        c1, _, r1 = self._req(
            "POST",
            "/api/aux/friends/intents",
            {"operation": "add", "edition": "java", "game_name": "Alex_MC"},
            headers=hdrs,
        )
        self.assertEqual(c1, 200)
        intent = json.loads(r1)

        c2, _, r2 = self._req(
            "POST",
            "/api/aux/friends/confirm",
            {"intent_id": intent["intent_id"], "confirmation_token": intent["confirmation_token"]},
            headers=hdrs,
        )
        self.assertEqual(c2, 200)
        self.assertTrue(json.loads(r2)["rcon_synced"])

        c3, _, r3 = self._req("GET", "/api/aux/friends", headers=hdrs)
        self.assertEqual(c3, 200)
        self.assertEqual(len(json.loads(r3)["items"]), 1)

    def test_38_mycraft_rescue_online_and_offline(self) -> None:
        sid, _, _ = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        fake = FakeRcon(online=True, reply="Teleported Creator to 0, 80, 0")
        self.app.minecraft._rcon = fake

        _, _, r1 = self._req("POST", "/api/aux/rescue/intents", {"game_name": "Creator"}, headers=hdrs)
        intent = json.loads(r1)
        c2, _, r2 = self._req(
            "POST",
            "/api/aux/rescue/confirm",
            {"intent_id": intent["intent_id"], "confirmation_token": intent["confirmation_token"]},
            headers=hdrs,
        )
        self.assertEqual(c2, 200)
        self.assertTrue(json.loads(r2)["rescued"])
        self.assertEqual(fake.commands[-1], "tp Creator 0 64 0")

        # Offline friendly message
        self.app.minecraft._rcon = FakeRcon(online=False)
        _, _, r3 = self._req("POST", "/api/aux/rescue/intents", {"game_name": "Creator"}, headers=hdrs)
        i2 = json.loads(r3)
        c4, _, r4 = self._req(
            "POST",
            "/api/aux/rescue/confirm",
            {"intent_id": i2["intent_id"], "confirmation_token": i2["confirmation_token"]},
            headers=hdrs,
        )
        self.assertEqual(c4, 200)
        self.assertFalse(json.loads(r4)["rescued"])

    def test_39_mycraft_tickets_ask_admin_2step(self) -> None:
        sid, _, _ = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        c1, _, r1 = self._req(
            "POST",
            "/api/aux/tickets/intents",
            {"title": "Add shader pack", "description": "Can we try glowing torches?"},
            headers=hdrs,
        )
        self.assertEqual(c1, 200)
        intent = json.loads(r1)
        c2, _, r2 = self._req(
            "POST",
            "/api/aux/tickets/confirm",
            {"intent_id": intent["intent_id"], "confirmation_token": intent["confirmation_token"]},
            headers=hdrs,
        )
        self.assertEqual(c2, 200)
        self.assertEqual(json.loads(r2)["ticket"]["title"], "Add shader pack")

        c3, _, r3 = self._req("GET", "/api/aux/tickets", headers=hdrs)
        self.assertEqual(len(json.loads(r3)["items"]), 1)

    def test_40_mycraft_worlds_and_network_scrubbing(self) -> None:
        sid, _, _ = self._unlock()
        self.app.minecraft._rcon = FakeRcon(online=True, reply="There are 2 of a max of 20 players online: Creator, Alex")
        code, _, raw = self._req("GET", "/api/aux/worlds", headers={"X-Aux-Session": sid})
        self.assertEqual(code, 200)
        data = json.loads(raw)
        self.assertTrue(data["server"]["online"])
        self.assertEqual(data["server"]["players"], ["Creator", "Alex"])
        self.assertNotIn("aa:bb:cc", scrub_network_text("MAC aa:bb:cc:dd:ee:ff IP 10.99.99.250"))
        self.assertNotIn("10.99.99.250", scrub_network_text("MAC aa:bb:cc:dd:ee:ff IP 10.99.99.250"))

    def test_41_mycraft_quest_idea(self) -> None:
        sid, _, _ = self._unlock()
        code, _, raw = self._req(
            "POST",
            "/api/aux/mycraft/quest-idea",
            {"theme": "Amethyst Geode", "mode": "build"},
            headers={"X-Aux-Session": sid},
        )
        self.assertEqual(code, 200)
        idea = json.loads(raw)["idea"]
        self.assertEqual(idea["type"], "build")
        self.assertIn("Amethyst Geode", idea["title"])

    def test_42_gamechat_plugin_key_auth_and_memory(self) -> None:
        # Missing or wrong plugin key -> 401
        c0, _, _ = self._req("POST", "/api/aux/gamechat", {"player": "Creator", "message": "hi"})
        self.assertEqual(c0, 401)
        c1, _, _ = self._req(
            "POST",
            "/api/aux/gamechat",
            {"player": "Creator", "message": "hi"},
            headers={"X-Aux-Plugin-Key": "wrong_key"},
        )
        self.assertEqual(c1, 401)

        # Valid plugin key + remember command
        c2, _, raw = self._req(
            "POST",
            "/api/aux/gamechat",
            {"player": "Creator", "message": "remember my diamond mine is at 42 12 99"},
            headers={"X-Aux-Plugin-Key": "test_plugin_secret_key_123"},
        )
        self.assertEqual(c2, 200)
        data = json.loads(raw)
        self.assertTrue(data["saved_memory"])

    def test_43_all_subprocesses_use_shell_false_and_zero_dashes(self) -> None:
        app_dir = Path("/srv/aux-studio/aux_app")
        for py_file in sorted(app_dir.glob("*.py")):
            src = py_file.read_text(encoding="utf-8")
            self.assertNotIn("\u2014", src, f"Em dash found in {py_file.name}")
            self.assertNotIn("\u2013", src, f"En dash found in {py_file.name}")
            tree = ast.parse(src, filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    for kw in node.keywords:
                        if kw.arg == "shell":
                            self.assertIsInstance(kw.value, ast.Constant)
                            self.assertIs(kw.value.value, False, f"shell=True forbidden in {py_file.name}")



    def test_44_xff_spoofing_first_hop_shares_bucket_and_non_loopback_ignores_headers(self) -> None:
        # Non-loopback socket peer must ignore X-Forwarded-For and X-Real-IP completely
        self.assertEqual(
            resolve_client_ip({"X-Forwarded-For": "1.2.3.4, 198.51.100.5", "X-Real-IP": "5.6.7.8"}, "198.51.100.42"),
            "198.51.100.42",
        )
        # Loopback peer uses rightmost valid X-Forwarded-For hop, never spoofable leftmost hop
        self.assertEqual(
            resolve_client_ip({"X-Forwarded-For": "1.2.3.4, 198.51.100.5"}, "127.0.0.1"),
            "198.51.100.5",
        )
        self.assertEqual(
            resolve_client_ip({"X-Forwarded-For": "9.9.9.9, 198.51.100.5"}, "127.0.0.1"),
            "198.51.100.5",
        )
        # Loopback peer prefers valid X-Real-IP over X-Forwarded-For
        self.assertEqual(
            resolve_client_ip({"X-Real-IP": "198.51.100.7", "X-Forwarded-For": "1.2.3.4, 9.9.9.9"}, "127.0.0.1"),
            "198.51.100.7",
        )
        # Spoofing varying first X-Forwarded-For values shares the same rate-limit bucket (20 fails -> 429)
        for i in range(20):
            _, _, ch_raw = self._req("GET", "/api/aux/auth/challenge")
            ch = json.loads(ch_raw)
            spoofed_first = f"10.20.{i}.1"
            code, _, _ = self._req(
                "POST",
                "/api/aux/auth/unlock",
                {"pin": "0000", "nonce": ch["nonce"], "csrf_token": ch["csrf_token"]},
                headers={"X-Forwarded-For": f"{spoofed_first}, 198.51.100.5"},
            )
            self.assertEqual(code, 401)
        _, _, ch_raw = self._req("GET", "/api/aux/auth/challenge")
        ch = json.loads(ch_raw)
        code_rl, _, raw_rl = self._req(
            "POST",
            "/api/aux/auth/unlock",
            {"pin": "4242", "nonce": ch["nonce"], "csrf_token": ch["csrf_token"]},
            headers={"X-Forwarded-For": "9.9.9.9, 198.51.100.5"},
        )
        self.assertEqual(code_rl, 429)
        self.assertEqual(json.loads(raw_rl)["error"], "rate_limited")

    def test_45_global_pin_rate_limit_blocks_rotating_ips_after_60_fails(self) -> None:
        now = int(time.time())
        ch = create_challenge(self.app.db, now=now)
        for i in range(60):
            ip = f"198.51.100.{10 + (i // 10)}"
            code, _, _ = unlock_with_pin(
                self.app.db,
                self.cfg,
                ip,
                {"pin": "0000", "nonce": ch["nonce"], "csrf_token": ch["csrf_token"]},
                now=now,
            )
            self.assertEqual(code, 401)
        # 61st attempt from a brand-new IP is still blocked by global ceiling
        code_global, body_global, _ = unlock_with_pin(
            self.app.db,
            self.cfg,
            "203.0.113.200",
            {"pin": "4242", "nonce": ch["nonce"], "csrf_token": ch["csrf_token"]},
            now=now,
        )
        self.assertEqual(code_global, 429)
        self.assertEqual(body_global["error"], "rate_limited")

    def test_46_concurrent_unlock_same_nonce_mints_at_most_one_session(self) -> None:
        now = int(time.time())
        ch = create_challenge(self.app.db, now=now)
        barrier = threading.Barrier(2)
        results = []
        lock = threading.Lock()

        def worker():
            barrier.wait()
            code, body, _ = unlock_with_pin(
                self.app.db,
                self.cfg,
                "198.51.100.99",
                {"pin": "4242", "nonce": ch["nonce"], "csrf_token": ch["csrf_token"]},
                now=now,
            )
            with lock:
                results.append((code, body))

        t1 = threading.Thread(target=worker)
        t2 = threading.Thread(target=worker)
        t1.start()
        t2.start()
        t1.join(timeout=5.0)
        t2.join(timeout=5.0)

        self.assertEqual(len(results), 2)
        codes = sorted(r[0] for r in results)
        self.assertEqual(codes, [200, 401], f"Expected [200, 401], got {codes}")
        with self.app.db.read() as conn:
            sess_count = conn.execute("SELECT COUNT(*) AS cnt FROM sessions").fetchone()["cnt"]
        self.assertEqual(sess_count, 1)



    def test_47_thumbnail_sends_idempotency_key_and_fetches_remote_scp_to_1280x720_png(self) -> None:
        seen_headers = []
        scp_calls = []

        def fake_http_json(url, method="GET", payload=None, headers=None, timeout=15.0):
            if "/v1/fleet/workers" in url:
                return 200, {
                    "workers": [
                        {
                            "worker_id": "echo-rtx3060-01",
                            "status": "active",
                            "accepting": True,
                            "capabilities": [{"capability": "gen.image.sdxl/v1"}],
                        }
                    ]
                }
            if "/v1/fleet/jobs" in url:
                seen_headers.append(dict(headers or {}))
                return 200, {
                    "worker_id": "echo-rtx3060-01",
                    "output": {
                        "output_path": "/home/operator/diffuser-cuda/prod-test-artifacts/fjob_abc/image.png"
                    },
                }
            return 404, {}

        orig_run = self.app.studio._run_subprocess

        def fake_run(cmd, timeout=60):
            if cmd and cmd[0] == "scp":
                scp_calls.append(list(cmd))
                Path(cmd[-1]).write_bytes(TINY_PNG)
                return subprocess.CompletedProcess(cmd, 0, b"", b"")
            return orig_run(cmd, timeout=timeout)

        self.app.studio._http_json = fake_http_json
        self.app.studio._run_subprocess = fake_run

        code, res = self.app.studio.start_thumbnail_job(
            {"prompt": "voxel crystal cave with glowing lantern", "title": "Warden Cover"},
            async_run=False,
        )
        self.assertEqual(code, 202)
        job = res["job"]
        self.assertEqual(job["status"], "READY")
        self.assertEqual(len(seen_headers), 1)
        self.assertTrue(seen_headers[0].get("Idempotency-Key", "").startswith("aux-thumb-"))
        self.assertEqual(len(scp_calls), 1)
        self.assertEqual(
            scp_calls[0][:6],
            ["scp", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "--"],
        )
        self.assertEqual(
            scp_calls[0][6],
            "echo:/home/operator/diffuser-cuda/prod-test-artifacts/fjob_abc/image.png",
        )
        # Verify final saved PNG is exact 1280x720 16:9 PNG (IHDR width/height at bytes 16..24)
        item_id = job["vault_item"]["id"]
        png_bytes = (self.media_dir / item_id / "thumb.png").read_bytes()
        self.assertTrue(png_bytes.startswith(b"\x89PNG\r\n\x1a\n"))
        w, h = struct.unpack(">II", png_bytes[16:24])
        self.assertEqual((w, h), (1280, 720))

    def test_48_remote_artifact_validation_rejects_traversal_bad_host_and_bad_ext(self) -> None:
        self.assertEqual(resolve_allowed_ssh_host("echo-rtx3060-01"), "echo")
        self.assertEqual(resolve_allowed_ssh_host("warp-rtx2070-01"), "warp")
        self.assertIsNone(resolve_allowed_ssh_host("evil.example.com"))
        self.assertIsNone(resolve_allowed_ssh_host("-oProxyCommand=id"))
        self.assertIsNone(resolve_allowed_ssh_host("vps"))

        self.assertIsNotNone(
            validate_remote_image_path("/home/operator/diffuser-cuda/prod-test-artifacts/fjob_1/image.png")
        )
        for bad in (
            "/home/operator/../etc/passwd.png",
            "/etc/aux-studio/pin.json",
            "/home/operator/file.txt",
            "-oProxyCommand=/home/operator/a.png",
            "/home/operator/bad path/a.png",
            "/home/operator/bad;id/a.png",
            "/home/operator/a.png\n/etc/shadow",
        ):
            self.assertIsNone(validate_remote_image_path(bad), f"Should reject {bad}")

    def test_49_thumbnail_busy_retry_succeeds_after_503_and_409(self) -> None:
        attempts = []

        def fake_http_json(url, method="GET", payload=None, headers=None, timeout=15.0):
            if "/v1/fleet/workers" in url:
                return 200, {
                    "workers": [
                        {
                            "worker_id": "echo-rtx3060-01",
                            "status": "active",
                            "accepting": True,
                            "capabilities": [{"capability": "gen.image.sdxl/v1"}],
                        }
                    ]
                }
            if "/v1/fleet/jobs" in url:
                attempts.append(headers.get("Idempotency-Key"))
                if len(attempts) == 1:
                    return 503, {"error": "gpu_busy"}
                if len(attempts) == 2:
                    return 409, {"error": "card_swapping"}
                return 200, {"output": {"image_b64": base64.b64encode(TINY_PNG).decode("ascii")}}
            return 404, {}

        self.app.studio._http_json = fake_http_json
        self.app.studio._retry_sleep_secs = 0.01

        code, res = self.app.studio.start_thumbnail_job(
            {"prompt": "glowing amethyst portal", "title": "Retry Thumb"},
            async_run=False,
        )
        self.assertEqual(code, 202)
        self.assertEqual(res["job"]["status"], "READY")
        self.assertEqual(len(attempts), 3)
        self.assertEqual(len(set(attempts)), 3)

    def test_50_studio_subprocess_env_excludes_secrets(self) -> None:
        os.environ["AUX_SESSION_SECRET"] = "SECRET_SHOULD_NOT_LEAK"
        os.environ["AUX_PLUGIN_KEY"] = "PLUGIN_SECRET_XYZ"
        os.environ["AUX_MC_RCON_PASSWORD"] = "RCON_SECRET_999"
        try:
            clean = build_clean_subprocess_env()
        finally:
            os.environ.pop("AUX_SESSION_SECRET", None)
            os.environ.pop("AUX_PLUGIN_KEY", None)
            os.environ.pop("AUX_MC_RCON_PASSWORD", None)
        self.assertIn("PATH", clean)
        for forbidden in ("AUX_SESSION_SECRET", "AUX_PLUGIN_KEY", "AUX_MC_RCON_PASSWORD"):
            self.assertNotIn(forbidden, clean)

    def test_51_concurrent_music_and_thumbnail_serialized_via_gpu_lock(self) -> None:
        tiny_wav = make_tiny_wav(0.15)
        active_now = 0
        max_concurrent = 0
        state_lock = threading.Lock()

        def fake_http_json(url, method="GET", payload=None, headers=None, timeout=15.0):
            nonlocal active_now, max_concurrent
            if "/v1/fleet/workers" in url:
                return 200, {
                    "workers": [
                        {
                            "worker_id": "echo-rtx3060-01",
                            "status": "active",
                            "accepting": True,
                            "capabilities": [
                                {"capability": "voice.sfx.local/v1"},
                                {"capability": "gen.image.sdxl/v1"},
                            ],
                        }
                    ]
                }
            if "/api/v1/sfx/generate" in url or "/v1/fleet/jobs" in url:
                with state_lock:
                    active_now += 1
                    max_concurrent = max(max_concurrent, active_now)
                time.sleep(0.08)
                with state_lock:
                    active_now -= 1
                if "/api/v1/sfx/generate" in url:
                    return 200, {"ok": True, "clip_id": "sfx_s1", "audio_url": "/api/v1/audio/sfx_s1", "duration_secs": 0.15}
                return 200, {"output": {"image_b64": base64.b64encode(TINY_PNG).decode("ascii")}}
            return 404, {}

        self.app.studio._http_json = fake_http_json
        self.app.studio._http_bytes = lambda url, headers=None, timeout=30.0: tiny_wav

        _, r_sfx = self.app.studio.start_music_job(
            {"sounds_like": "Retro", "about": "coin pickup", "mode": "sfx", "duration_secs": 3},
            async_run=True,
        )
        _, r_thm = self.app.studio.start_thumbnail_job(
            {"prompt": "retro pixel coin", "title": "Coin Cover"},
            async_run=True,
        )

        # Wait up to 8s for both background jobs to complete
        deadline = time.time() + 8.0
        while time.time() < deadline:
            _, j1 = self.app.studio.get_job(r_sfx["job"]["id"])
            _, j2 = self.app.studio.get_job(r_thm["job"]["id"])
            if j1["job"]["status"] in ("READY", "FAILED") and j2["job"]["status"] in ("READY", "FAILED"):
                break
            time.sleep(0.05)

        self.assertEqual(j1["job"]["status"], "READY")
        self.assertEqual(j2["job"]["status"], "READY")
        self.assertEqual(max_concurrent, 1)



    def test_52_http_json_transport_error_omits_raw_exception_details(self) -> None:
        from unittest import mock

        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("http://secret:token@127.0.0.1")):
            code, resp = self.app.studio._http_json("http://127.0.0.1:19999/test")
        self.assertEqual(code, 0)
        self.assertEqual(resp, {"error": "transport_error:URLError"})
        serialized = json.dumps(resp)
        self.assertNotIn("secret", serialized)
        self.assertNotIn("token", serialized)


if __name__ == "__main__":
    unittest.main()
