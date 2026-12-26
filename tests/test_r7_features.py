"""Round 7 feature & security tests: R7-A Append-Only Creator Milestones & R7-D 9-Pad Soundboard."""

from __future__ import annotations

import base64
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zlib

from aux_app import VERSION
from aux_app.auth import hash_pin
from aux_app.config import load_config
from aux_app.milestones import backfill_milestones
from aux_app.server import create_server


def make_1280x720_png() -> bytes:
    def chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    row = b"\x00" + (b"\x1c\x16\x30" * 1280)
    ihdr = struct.pack(">IIBBBBB", 1280, 720, 8, 2, 0, 0, 0)
    idat = zlib.compress(row * 720, level=1)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def make_test_wav_and_mp3(dest_dir: Path, freq_hz: int = 440, dur: float = 1.5) -> None:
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


class Round7FeaturesTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.media_dir = self.root / "media"
        self.static_dir = self.root / "static"
        self.static_dir.mkdir(parents=True)
        (self.static_dir / "index.html").write_text("<html><body>AUX R7 Test</body></html>", encoding="utf-8")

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

    def test_01_r7_unauth_empty_401_and_version_270(self) -> None:
        code, _, raw = self._req("GET", "/api/health")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw)["version"], VERSION)

        for method, path in (
            ("GET", "/api/aux/milestones"),
            ("GET", "/api/aux/soundboard"),
            ("PUT", "/api/aux/soundboard"),
        ):
            c, _, b = self._req(method, path, {"pads": []} if method == "PUT" else None)
            self.assertEqual(c, 401, f"{method} {path} must require auth")
            self.assertEqual(b, b"", f"{method} {path} must return 0-byte 401 body")

    def test_02_r7a_milestones_survive_10d_purge_and_manual_delete_with_fk_on(self) -> None:
        # Prove PRAGMA foreign_keys=ON AND creator_milestones has ZERO foreign keys
        with self.app.db.read() as conn:
            fk_on = conn.execute("PRAGMA foreign_keys").fetchone()[0]
            fk_list = conn.execute("PRAGMA foreign_key_list(creator_milestones)").fetchall()
        self.assertEqual(fk_on, 1)
        self.assertEqual(fk_list, [])

        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        now_ts = int(time.time())

        # Register song 1 -> awards first_song
        s1, d1 = self.app.vault.create_item_dir()
        make_test_wav_and_mp3(d1, freq_hz=440)
        self.app.vault.register_item(
            item_id=s1,
            kind="vocal_song",
            title="Sky Castle Anthem",
            prompt="SECRET_PROMPT_NEVER_IN_MILESTONES",
            formats=["wav", "mp3"],
            expires_at=now_ts + 300,
        )

        c1, _, r1 = self._req("GET", "/api/aux/milestones", headers=hdrs)
        self.assertEqual(c1, 200)
        m1 = {m["code"]: m for m in json.loads(r1)["milestones"]}
        self.assertTrue(m1["first_song"]["earned"])
        self.assertEqual(m1["first_song"]["state"], "active")
        self.assertTrue(m1["first_song"]["available"])
        self.assertNotIn("SECRET_PROMPT_NEVER_IN_MILESTONES", r1.decode("utf-8"))

        # Purge after 10 days -> song deleted from vault_items, milestone SURVIVES with archived_10d!
        purge_res = self.app.vault.purge_expired(now_ts=now_ts + 600)
        self.assertEqual(purge_res["purged_count"], 1)

        c2, _, r2 = self._req("GET", "/api/aux/milestones", headers=hdrs)
        self.assertEqual(c2, 200)
        m2 = {m["code"]: m for m in json.loads(r2)["milestones"]}
        self.assertTrue(m2["first_song"]["earned"])
        self.assertEqual(m2["first_song"]["state"], "archived_10d")
        self.assertFalse(m2["first_song"]["available"])
        self.assertIn("10 days", m2["first_song"]["archive_message"])

        # Register song 2 -> export Bedrock disc (awards mc_disc_creator) -> manual delete -> state='deleted'
        s2, d2 = self.app.vault.create_item_dir()
        make_test_wav_and_mp3(d2, freq_hz=520)
        self.app.vault.register_item(item_id=s2, kind="beat", title="Diamond Mine", formats=["wav", "mp3"])
        c_mc, _, _ = self._req("GET", f"/api/aux/vault/{s2}/minecraft-pack.mcpack?disc=cat", headers=hdrs)
        self.assertEqual(c_mc, 200)

        c_del, _, _ = self._req("DELETE", f"/api/aux/vault/{s2}", headers=hdrs)
        self.assertEqual(c_del, 200)

        c3, _, r3 = self._req("GET", "/api/aux/milestones", headers=hdrs)
        m3 = {m["code"]: m for m in json.loads(r3)["milestones"]}
        self.assertTrue(m3["mc_disc_creator"]["earned"])
        self.assertEqual(m3["mc_disc_creator"]["state"], "deleted")
        self.assertFalse(m3["mc_disc_creator"]["available"])

    def test_03_r7a_all_8_milestones_award_and_idempotent_backfill(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}

        # Create YouTube project
        cp, _, rp = self._req("POST", "/api/aux/youtube/projects", {"title": "Boss Raid Finale", "topic": "MyCraft"}, headers=hdrs)
        self.assertEqual(cp, 201)
        pid = json.loads(rp)["project"]["id"]

        # 1. first_song + second song
        s1, d1 = self.app.vault.create_item_dir()
        make_test_wav_and_mp3(d1, freq_hz=440, dur=1.6)
        self.app.vault.register_item(item_id=s1, kind="vocal_song", title="Boss Raid Song", formats=["wav", "mp3"], project_id=pid)

        s2, d2 = self.app.vault.create_item_dir()
        make_test_wav_and_mp3(d2, freq_hz=600, dur=1.6)
        self.app.vault.register_item(item_id=s2, kind="beat", title="Victory Fanfare", formats=["wav", "mp3"])

        # Base cover thumbnail
        cov_id, cov_dir = self.app.vault.create_item_dir()
        png_bytes = make_1280x720_png()
        (cov_dir / "thumb.png").write_bytes(png_bytes)
        self.app.vault.register_item(item_id=cov_id, kind="thumbnail", title="Boss Base Thumb", formats=["png"], project_id=pid)

        # 2. seamless_looper
        c_loop, _, _ = self._req("POST", f"/api/aux/vault/{s1}/loop", {"start": 0.1, "end": 1.3, "crossfade": 0.2}, headers=hdrs)
        self.assertEqual(c_loop, 201)

        # 3. thumb_stamper
        b64 = base64.b64encode(png_bytes).decode("ascii")
        c_st, _, _ = self._req("POST", f"/api/aux/vault/{cov_id}/overlay-thumb", {"png_base64": b64, "overlay_text": "EPIC WIN!"}, headers=hdrs)
        self.assertEqual(c_st, 201)

        # 4. mc_disc_creator
        c_disc, _, _ = self._req("GET", f"/api/aux/vault/{s1}/minecraft-pack.zip?disc=cat", headers=hdrs)
        self.assertEqual(c_disc, 200)

        # 5. album_producer
        c_alb, _, _ = self._req("GET", f"/api/aux/vault/album-pack.mcpack?tracks={s1}:cat,{s2}:pigstep", headers=hdrs)
        self.assertEqual(c_alb, 200)

        # 6. video_ready + 7. drop_kit_ready
        c_prep, d_prep = self.app.youtube.prepare_drop_kit(pid, {}, async_run=False)
        self.assertEqual(c_prep, 202)
        c_dk, _, _ = self._req("GET", d_prep["download_url"], headers=hdrs)
        self.assertEqual(c_dk, 200)

        # 8. lyric_cowriter
        self.app.brain.call_best_llm = lambda s, u: (None, "starter")
        c_cw, _, _ = self._req("POST", "/api/aux/studio/cowrite-lyrics", {"about": "boss raid", "vibe": "Chiptune"}, headers=hdrs)
        self.assertEqual(c_cw, 200)

        cm, _, rm = self._req("GET", "/api/aux/milestones", headers=hdrs)
        self.assertEqual(cm, 200)
        dm = json.loads(rm)
        self.assertEqual(dm["earned_count"], 8)
        self.assertEqual(dm["total_count"], 8)
        for m in dm["milestones"]:
            self.assertTrue(m["earned"], f"Expected {m['code']} to be earned")
            self.assertNotIn("\u2014", m["title"] + m["ref_title"])

        # Idempotent backfill adds 0 duplicates
        self.assertEqual(backfill_milestones(self.app.db), 0)

    def test_04_r7d_soundboard_get_put_persistence_and_10d_purge_graceful_state(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        now_ts = int(time.time())

        # Initially 9 empty pads
        c0, _, r0 = self._req("GET", "/api/aux/soundboard", headers=hdrs)
        self.assertEqual(c0, 200)
        d0 = json.loads(r0)
        self.assertEqual(d0["max_pads"], 9)
        self.assertEqual(len(d0["pads"]), 9)
        self.assertTrue(all(p["state"] == "empty" and not p["available"] for p in d0["pads"]))

        # Add 2 audio clips
        s1, d1 = self.app.vault.create_item_dir()
        make_test_wav_and_mp3(d1, freq_hz=440)
        self.app.vault.register_item(item_id=s1, kind="sfx", title="Boss Horn", duration_secs=1.5, formats=["wav", "mp3"], expires_at=now_ts + 200)

        s2, d2 = self.app.vault.create_item_dir()
        make_test_wav_and_mp3(d2, freq_hz=880)
        self.app.vault.register_item(item_id=s2, kind="sfx", title="Level Up", duration_secs=1.5, formats=["wav", "mp3"], expires_at=now_ts + 864000)

        # PUT pads at slots 0 and 4 (with em dash & CR/LF scrubbed cleanly)
        cp, _, rp = self._req(
            "PUT",
            "/api/aux/soundboard",
            {
                "pads": [
                    {"slot": 0, "item_id": s1, "label": "Boss\r\nHorn\u2014FX"},
                    {"slot": 4, "item_id": s2, "label": ""},
                ]
            },
            headers=hdrs,
        )
        self.assertEqual(cp, 200)
        dp = json.loads(rp)
        self.assertTrue(dp["pads"][0]["available"])
        self.assertEqual(dp["pads"][0]["state"], "active")
        self.assertEqual(dp["pads"][0]["label"], "Boss Horn - FX")
        self.assertEqual(dp["pads"][0]["stream_url"], f"/api/aux/vault/{s1}/download?fmt=mp3&inline=1")
        self.assertTrue(dp["pads"][4]["available"])
        self.assertEqual(dp["pads"][4]["label"], "Level Up")
        self.assertEqual(dp["pads"][1]["state"], "empty")

        # Verify persisted across fresh GET
        cg, _, rg = self._req("GET", "/api/aux/soundboard", headers=hdrs)
        self.assertEqual(cg, 200)
        self.assertEqual(json.loads(rg)["pads"][0]["item_id"], s1)

        # Purge expired clip s1 -> soundboard gracefully marks slot 0 archived_10d while slot 4 stays active!
        self.app.vault.purge_expired(now_ts=now_ts + 500)
        cg2, _, rg2 = self._req("GET", "/api/aux/soundboard", headers=hdrs)
        self.assertEqual(cg2, 200)
        dg2 = json.loads(rg2)
        self.assertFalse(dg2["pads"][0]["available"])
        self.assertEqual(dg2["pads"][0]["state"], "archived_10d")
        self.assertEqual(dg2["pads"][0]["stream_url"], "")
        self.assertEqual(dg2["pads"][0]["label"], "Boss Horn - FX")
        self.assertTrue(dg2["pads"][4]["available"])
        self.assertEqual(dg2["pads"][4]["state"], "active")

    def test_05_r7d_soundboard_validation_and_kid_safe_block(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}

        s1, d1 = self.app.vault.create_item_dir()
        make_test_wav_and_mp3(d1, freq_hz=440)
        self.app.vault.register_item(item_id=s1, kind="sfx", title="Ding", formats=["mp3"])

        t1, td1 = self.app.vault.create_item_dir()
        (td1 / "thumb.png").write_bytes(make_1280x720_png())
        self.app.vault.register_item(item_id=t1, kind="thumbnail", title="Thumb", formats=["png"])

        # Bad slot (out of range, bool, duplicate)
        for bad_payload, expected_code, expected_err in (
            ({"pads": [{"slot": 9, "item_id": s1, "label": "Hi"}]}, 400, "invalid_slot"),
            ({"pads": [{"slot": True, "item_id": s1, "label": "Hi"}]}, 400, "invalid_slot"),
            ({"pads": [{"slot": 0, "item_id": s1}, {"slot": 0, "item_id": s1}]}, 400, "duplicate_slot"),
            ({"pads": [{"slot": 0, "item_id": "../evil"}]}, 400, "invalid_item_id"),
            ({"pads": [{"slot": 0, "item_id": "item_missing_999"}]}, 404, "item_not_found"),
            ({"pads": [{"slot": 0, "item_id": t1}]}, 400, "audio_required"),
        ):
            c, _, r = self._req("PUT", "/api/aux/soundboard", bad_payload, headers=hdrs)
            self.assertEqual(c, expected_code, f"Payload {bad_payload} got {c}: {r}")
            self.assertEqual(json.loads(r)["error"], expected_err)

        # Kid-safe block on profane label
        c_prof, _, r_prof = self._req(
            "PUT",
            "/api/aux/soundboard",
            {"pads": [{"slot": 0, "item_id": s1, "label": "fucking boom"}]},
            headers=hdrs,
        )
        self.assertEqual(c_prof, 400)
        self.assertTrue(json.loads(r_prof)["blocked"])


if __name__ == "__main__":
    unittest.main()
