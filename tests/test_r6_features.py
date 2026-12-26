"""Round 6 feature & security tests: R6-C YouTube Drop Kit Builder & R6-F Album Manifest Inspector."""

from __future__ import annotations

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
import urllib.error
import urllib.request
import zipfile
import zlib

from aux_app import VERSION
from aux_app.auth import hash_pin
from aux_app.config import load_config
from aux_app.server import create_server
from aux_app.vault import extract_cue_ogg_from_archive, inspect_bedrock_album_mcpack
from aux_app.youtube import probe_mp4_audio_valid


def make_1280x720_png() -> bytes:
    def chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    row = b"\x00" + (b"\x1c\x16\x30" * 1280)
    ihdr = struct.pack(">IIBBBBB", 1280, 720, 8, 2, 0, 0, 0)
    idat = zlib.compress(row * 720, level=1)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def make_test_wav_and_mp3(dest_dir: Path, freq_hz: int = 440) -> None:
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
            f"sine=frequency={freq_hz}:duration=1.2",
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


class Round6FeaturesTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.media_dir = self.root / "media"
        self.static_dir = self.root / "static"
        self.static_dir.mkdir(parents=True)
        (self.static_dir / "index.html").write_text("<html><body>AUX R6 Test</body></html>", encoding="utf-8")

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

    def _create_project_with_assets(self, hdrs: dict, *, with_thumb: bool = True, cover_ttl: int = 864000):
        c_p, _, r_p = self._req(
            "POST",
            "/api/aux/youtube/projects",
            {
                "title": "Warden Boss Escape",
                "topic": "Surviving Deep Dark in MyCraft",
                "hook": "Watch me dodge the Warden with one heart left!",
                "title_ideas": ["I Survived the Warden on 1 Heart!", "Deep Dark Chase Soundtrack"],
                "shots": ["Record intro in base", "Capture Ancient City sprint"],
                "chapters": ["0:00 Intro", "0:20 Deep Dark Descent", "0:45 Boss Chorus Drop"],
                "notes": "Link custom Bedrock disc in pinned comment.",
            },
            headers=hdrs,
        )
        self.assertEqual(c_p, 201)
        proj = json.loads(r_p)["project"]
        pid = proj["id"]
        self.assertEqual(proj["drop_kit_url"], f"/api/aux/youtube/projects/{pid}/drop-kit")
        self.assertEqual(proj["drop_kit_zip_url"], f"/api/aux/youtube/projects/{pid}/drop-kit.zip")

        now_ts = int(time.time())
        song_id, song_dir = self.app.vault.create_item_dir()
        make_test_wav_and_mp3(song_dir, freq_hz=440)
        self.app.vault.register_item(
            item_id=song_id,
            kind="vocal_song",
            title="Warden Chase Theme",
            formats=["wav", "mp3"],
            project_id=pid,
            expires_at=now_ts + 864000,
        )

        cover_id = None
        cover_dir = None
        if with_thumb:
            cover_id, cover_dir = self.app.vault.create_item_dir()
            (cover_dir / "thumb.png").write_bytes(make_1280x720_png())
            self.app.vault.register_item(
                item_id=cover_id,
                kind="thumbnail",
                title="Warden Boss Thumbnail",
                formats=["png"],
                project_id=pid,
                expires_at=now_ts + cover_ttl,
            )
        return pid, song_id, song_dir, cover_id, cover_dir

    def test_01_r6_unauth_empty_401_and_version_260(self) -> None:
        code, _, raw = self._req("GET", "/api/health")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw)["version"], VERSION)

        for method, path in (
            ("GET", "/api/aux/vault/album-inspect?tracks=a:cat,b:pigstep"),
            ("POST", "/api/aux/vault/album-inspect"),
            ("POST", "/api/aux/youtube/projects/yt_1234567890/drop-kit"),
            ("GET", "/api/aux/youtube/projects/yt_1234567890/drop-kit.zip"),
        ):
            c, _, b = self._req(method, path, {} if method == "POST" else None)
            self.assertEqual(c, 401, f"{method} {path} must require auth")
            self.assertEqual(b, b"", f"{method} {path} must return 0-byte 401 body")

    def test_02_r6c_drop_kit_missing_song_400_and_get_never_renders_409(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}

        c_p, _, r_p = self._req(
            "POST",
            "/api/aux/youtube/projects",
            {"title": "Empty Idea", "topic": "Planning"},
            headers=hdrs,
        )
        self.assertEqual(c_p, 201)
        pid_empty = json.loads(r_p)["project"]["id"]

        c_no_song, _, r_no_song = self._req("POST", f"/api/aux/youtube/projects/{pid_empty}/drop-kit", {}, headers=hdrs)
        self.assertEqual(c_no_song, 400)
        self.assertEqual(json.loads(r_no_song)["error"], "song_required")

        # Project with song but no 16:9 visualizer yet: GET must return 409 and NEVER launch a render job
        pid, _, _, _, _ = self._create_project_with_assets(hdrs, with_thumb=True)
        c_get, _, r_get = self._req("GET", f"/api/aux/youtube/projects/{pid}/drop-kit.zip", headers=hdrs)
        self.assertEqual(c_get, 409)
        self.assertEqual(json.loads(r_get)["error"], "visualizer_not_ready")
        self.assertEqual(self.app.studio.list_jobs()["jobs"], [])

    def test_03_r6c_drop_kit_202_render_then_200_and_verified_zip(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        pid, song_id, song_dir, cover_id, _ = self._create_project_with_assets(hdrs, with_thumb=True, cover_ttl=3600)

        # POST /drop-kit triggers async 16:9 render -> 202
        c1, _, r1 = self._req("POST", f"/api/aux/youtube/projects/{pid}/drop-kit", {}, headers=hdrs)
        self.assertEqual(c1, 202)
        d1 = json.loads(r1)
        self.assertEqual(d1["status"], "rendering")
        self.assertEqual(d1["song_id"], song_id)
        self.assertEqual(d1["cover_id"], cover_id)
        job_id = d1["job"]["id"]
        self.assertEqual(d1["poll_url"], f"/api/aux/studio/jobs/{job_id}")

        # Poll job until READY
        deadline = time.time() + 25.0
        job_status = ""
        while time.time() < deadline:
            cj, _, rj = self._req("GET", d1["poll_url"], headers=hdrs)
            self.assertEqual(cj, 200)
            job_status = json.loads(rj)["job"]["status"]
            if job_status in ("READY", "FAILED"):
                break
            time.sleep(0.15)
        self.assertEqual(job_status, "READY")

        # Check visualizer_16x9.meta.json inherited min(song.expires_at, cover.expires_at)
        meta_path = song_dir / "visualizer_16x9.meta.json"
        self.assertTrue(meta_path.is_file())
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        self.assertEqual(meta["cover_item_id"], cover_id)
        song_row = self.app.vault.get_item_row(song_id)
        cover_row = self.app.vault.get_item_row(cover_id)
        self.assertEqual(meta["expires_at"], min(int(song_row["expires_at"]), int(cover_row["expires_at"])))

        # Re-POST /drop-kit now returns 200 ready
        c2, _, r2 = self._req("POST", f"/api/aux/youtube/projects/{pid}/drop-kit", {}, headers=hdrs)
        self.assertEqual(c2, 200)
        d2 = json.loads(r2)
        self.assertEqual(d2["status"], "ready")
        self.assertTrue(d2["has_thumbnail"])
        self.assertTrue(d2["has_wav"])
        self.assertIn("MP4", d2["contents_summary"])
        self.assertIn("Bedrock Pack", d2["contents_summary"])

        # Download the verified Drop Kit ZIP
        cz, hz, zip_bytes = self._req("GET", d2["download_url"], headers=hdrs)
        self.assertEqual(cz, 200)
        hdrs_lower = {k.lower(): v for k, v in hz.items()}
        self.assertEqual(hdrs_lower.get("content-type"), "application/zip")
        self.assertEqual(hdrs_lower.get("x-content-type-options"), "nosniff")
        self.assertEqual(hdrs_lower.get("cache-control"), "no-store")
        self.assertIn("attachment; filename=", hdrs_lower.get("content-disposition", ""))

        # Verify temp file was cleaned up after serving
        tmp_dir = self.media_dir.parent / "tmp"
        leftover = list(tmp_dir.glob("aux_dropkit_*.zip")) if tmp_dir.exists() else []
        self.assertEqual(leftover, [])

        # Inspect every archive entry
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            names = zf.namelist()
            self.assertEqual(len(names), len(set(names)))
            mp4_entry = "warden_boss_escape.mp4"
            self.assertIn(mp4_entry, names)
            self.assertEqual(zf.getinfo(mp4_entry).compress_type, zipfile.ZIP_STORED)
            mp4_data = zf.read(mp4_entry)
            self.assertEqual(mp4_data[4:8], b"ftyp")

            # Verify MP4 audio stream via real ffprobe
            probe_file = self.root / "extracted.mp4"
            probe_file.write_bytes(mp4_data)
            ok_audio, dur, perr = probe_mp4_audio_valid("/usr/bin/ffprobe", probe_file)
            self.assertTrue(ok_audio, f"ffprobe failed: {perr}")
            self.assertGreater(dur, 0.5)

            self.assertIn("masters/warden_boss_escape.mp3", names)
            self.assertIn("masters/warden_boss_escape.wav", names)
            self.assertIn("masters/warden_boss_escape-thumb.png", names)
            self.assertTrue(zf.read("masters/warden_boss_escape-thumb.png").startswith(b"\x89PNG\r\n\x1a\n"))

            mc_entry = "bedrock/warden_boss_escape.mcpack"
            self.assertIn(mc_entry, names)
            ec, eogg, _, eerr = extract_cue_ogg_from_archive(zf.read(mc_entry), fmt="bedrock", cue_key="record.cat")
            self.assertEqual(ec, 200, eerr)
            self.assertTrue(eogg is not None and eogg.startswith(b"OggS"))

            self.assertIn("README.txt", names)
            readme = zf.read("README.txt").decode("utf-8")
            self.assertNotIn("\r", readme)
            self.assertNotIn("\u2014", readme)
            self.assertNotIn("\u2013", readme)
            self.assertNotIn("/var/lib/", readme)
            self.assertNotIn("/opt/app/", readme)
            self.assertIn("0:00 Intro", readme)
            self.assertIn("0:45 Boss Chorus Drop", readme)
            self.assertIn("Watch me dodge the Warden", readme)

    def test_04_r6c_drop_kit_cover_change_and_expiry_invalidation(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        pid, song_id, song_dir, cover_id, _ = self._create_project_with_assets(hdrs, with_thumb=True)

        # Render synchronously via prepare_drop_kit helper so it is fast
        c1, d1 = self.app.youtube.prepare_drop_kit(pid, {}, async_run=False)
        self.assertEqual(c1, 202)
        self.assertEqual(d1["job"]["status"], "READY")

        # Now ready for original cover
        c2, d2 = self.app.youtube.prepare_drop_kit(pid, {}, async_run=False)
        self.assertEqual(c2, 200)
        self.assertEqual(d2["status"], "ready")

        # Link a NEW stamped cover thumbnail -> cover mismatch triggers fresh 202 render
        new_cover_id, new_cover_dir = self.app.vault.create_item_dir()
        (new_cover_dir / "thumb.png").write_bytes(make_1280x720_png())
        self.app.vault.register_item(
            item_id=new_cover_id,
            kind="thumbnail",
            title="New Stamped Cover",
            formats=["png"],
            project_id=pid,
            expires_at=int(time.time()) + 500,
        )
        c3, d3 = self.app.youtube.prepare_drop_kit(pid, {"cover_id": new_cover_id}, async_run=False)
        self.assertEqual(c3, 202)
        self.assertEqual(d3["cover_id"], new_cover_id)

        # Expire sidecar metadata -> GET /drop-kit.zip must reject 409 visualizer_not_ready
        meta_path = song_dir / "visualizer_16x9.meta.json"
        meta_path.write_text(json.dumps({"cover_item_id": new_cover_id, "expires_at": int(time.time()) - 5}), encoding="utf-8")
        c4, _, r4 = self._req(
            "GET",
            f"/api/aux/youtube/projects/{pid}/drop-kit.zip?song_id={song_id}&cover_id={new_cover_id}",
            headers=hdrs,
        )
        self.assertEqual(c4, 409)
        self.assertEqual(json.loads(r4)["error"], "visualizer_not_ready")

    def test_05_r6c_drop_kit_rejects_corrupt_mp4_and_corrupt_png_with_zero_temp_leaks(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        pid, song_id, song_dir, cover_id, cover_dir = self._create_project_with_assets(hdrs, with_thumb=True)
        self.app.youtube.prepare_drop_kit(pid, {}, async_run=False)

        # Corrupt thumb.png -> 500 drop_kit_verification_failed, 0 temp files
        orig_png = (cover_dir / "thumb.png").read_bytes()
        (cover_dir / "thumb.png").write_bytes(b"NOT_A_PNG_FILE_BYTES")
        c_png, _, r_png = self._req("GET", f"/api/aux/youtube/projects/{pid}/drop-kit.zip", headers=hdrs)
        self.assertEqual(c_png, 500)
        self.assertEqual(json.loads(r_png)["error"], "drop_kit_verification_failed")
        tmp_dir = self.media_dir.parent / "tmp"
        self.assertEqual(list(tmp_dir.glob("aux_dropkit_*.zip")), [])
        (cover_dir / "thumb.png").write_bytes(orig_png)

        # Corrupt MP4 (has ftyp bytes but invalid container / no audio stream) -> 500 mp4_integrity_failed
        (song_dir / "visualizer_16x9.mp4").write_bytes(b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2")
        c_mp4, _, r_mp4 = self._req("GET", f"/api/aux/youtube/projects/{pid}/drop-kit.zip", headers=hdrs)
        self.assertEqual(c_mp4, 500)
        self.assertEqual(json.loads(r_mp4)["error"], "mp4_integrity_failed")
        self.assertEqual(list(tmp_dir.glob("aux_dropkit_*.zip")), [])

    def test_06_r6f_album_inspect_get_post_and_r3b_audition_parity(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}

        id1, d1 = self.app.vault.create_item_dir()
        make_test_wav_and_mp3(d1, freq_hz=440)
        self.app.vault.register_item(item_id=id1, kind="vocal_song", title="Deep Dark Sprint", formats=["wav", "mp3"])

        id2, d2 = self.app.vault.create_item_dir()
        make_test_wav_and_mp3(d2, freq_hz=660)
        self.app.vault.register_item(item_id=id2, kind="beat", title="Nether Gold Beat", formats=["wav", "mp3"])

        # GET /api/aux/vault/album-inspect?tracks=...
        cg, _, rg = self._req("GET", f"/api/aux/vault/album-inspect?tracks={id1}:cat,{id2}:pigstep", headers=hdrs)
        self.assertEqual(cg, 200)
        dg = json.loads(rg)
        self.assertTrue(dg["ok"])
        self.assertEqual(dg["format_version"], 2)
        self.assertTrue(dg["pack_uuid"])
        self.assertEqual(dg["track_count"], 2)
        self.assertTrue(dg["all_valid"])
        self.assertEqual(len(dg["entries"]), 2)

        by_slot = {e["slot"]: e for e in dg["entries"]}
        self.assertEqual(by_slot["cat"]["cue_key"], "record.cat")
        self.assertEqual(by_slot["cat"]["item_id"], id1)
        self.assertTrue(by_slot["cat"]["valid_ogg"])
        self.assertGreater(by_slot["cat"]["ogg_bytes"], 100)
        self.assertTrue(by_slot["cat"]["archive_entry"].startswith("sounds/music/cat_"))
        self.assertEqual(by_slot["cat"]["audition_url"], f"/api/aux/vault/{id1}/audition-cue?format=bedrock&disc=cat")

        self.assertEqual(by_slot["pigstep"]["cue_key"], "record.pigstep")
        self.assertEqual(by_slot["pigstep"]["item_id"], id2)
        self.assertTrue(by_slot["pigstep"]["valid_ogg"])

        # POST /api/aux/vault/album-inspect with array payload matches identical pack_uuid
        cp, _, rp = self._req(
            "POST",
            "/api/aux/vault/album-inspect",
            {"tracks": [{"item_id": id1, "slot": "cat"}, {"item_id": id2, "slot": "pigstep"}]},
            headers=hdrs,
        )
        self.assertEqual(cp, 200)
        dp = json.loads(rp)
        self.assertEqual(dp["pack_uuid"], dg["pack_uuid"])
        self.assertEqual(dp["track_count"], 2)

        # Audition URL returned by inspector plays real R3-B MP3
        ca, ha, ba = self._req("GET", by_slot["pigstep"]["audition_url"], headers=hdrs)
        self.assertEqual(ca, 200)
        ha_lower = {k.lower(): v for k, v in ha.items()}
        self.assertEqual(ha_lower.get("content-type"), "audio/mpeg")
        self.assertEqual(ha_lower.get("x-cue-key"), "record.pigstep")
        self.assertGreater(len(ba), 500)

    def test_07_r6f_album_inspect_security_rejections(self) -> None:
        # 1. Duplicate ZIP member rejected (400)
        buf_dup = io.BytesIO()
        with zipfile.ZipFile(buf_dup, "w") as zf:
            zf.writestr("manifest.json", json.dumps({"format_version": 2, "header": {"uuid": "u1"}}))
            zf.writestr("manifest.json", json.dumps({"format_version": 2, "header": {"uuid": "u2"}}))
        c_dup, d_dup = inspect_bedrock_album_mcpack(buf_dup.getvalue())
        self.assertEqual(c_dup, 400)
        self.assertEqual(d_dup["error"], "duplicate_archive_entry")

        # 2. Path traversal rejected (400)
        buf_trav = io.BytesIO()
        with zipfile.ZipFile(buf_trav, "w") as zf:
            zf.writestr("../evil.ogg", b"OggS" + b"\x00" * 32)
        c_trav, d_trav = inspect_bedrock_album_mcpack(buf_trav.getvalue())
        self.assertEqual(c_trav, 400)
        self.assertEqual(d_trav["error"], "archive_traversal")

        # 3. Oversized manifest.json (>256 KiB) rejected (413)
        buf_bigm = io.BytesIO()
        with zipfile.ZipFile(buf_bigm, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", b" " * (260 * 1024))
            zf.writestr("sounds/sound_definitions.json", b"{}")
        c_bigm, d_bigm = inspect_bedrock_album_mcpack(buf_bigm.getvalue())
        self.assertEqual(c_bigm, 413)
        self.assertEqual(d_bigm["error"], "manifest_too_large")

        # 4. Non-OggS audio entry flagged valid_ogg=False, all_valid=False
        buf_badogg = io.BytesIO()
        with zipfile.ZipFile(buf_badogg, "w") as zf:
            zf.writestr("manifest.json", json.dumps({"format_version": 2, "header": {"uuid": "u3", "name": "Bad"}}))
            zf.writestr(
                "sounds/sound_definitions.json",
                json.dumps({"sound_definitions": {"record.cat": {"sounds": [{"name": "sounds/music/cat_bad"}]}}}),
            )
            zf.writestr("sounds/music/cat_bad.ogg", b"FAKE_NOT_OGG_PAYLOAD_1234567890")
        c_badogg, d_badogg = inspect_bedrock_album_mcpack(buf_badogg.getvalue())
        self.assertEqual(c_badogg, 200)
        self.assertFalse(d_badogg["all_valid"])
        self.assertFalse(d_badogg["entries"][0]["valid_ogg"])

        # 5. Exceeds total uncompressed byte cap (413)
        c_cap, d_cap = inspect_bedrock_album_mcpack(buf_badogg.getvalue(), max_uncompressed_bytes=100)
        self.assertEqual(c_cap, 413)
        self.assertEqual(d_cap["error"], "album_too_large")


if __name__ == "__main__":
    unittest.main()
