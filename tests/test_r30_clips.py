"""Round 30 tests: Mom's-House WAN hardening + Resumable 4 MiB Clip Upload + Non-AI ffmpeg Render + Idle GPU Worker probe."""

from __future__ import annotations

import base64
import http.client
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

from aux_app import VERSION
from aux_app.auth import SESSION_TTL_SECS, hash_pin, resolve_client_ip
import aux_app.clips as clips_mod
from aux_app.config import load_config
from aux_app.server import create_server
from aux_app.vault import FILENAME_BY_FORMAT, build_astra_gradient_png


class _FakeUrlopenResp:
    def __init__(self, status: int, payload: object):
        self.status = status
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self, n: int = -1) -> bytes:
        return self._raw if n < 0 else self._raw[:n]

    def __enter__(self) -> "_FakeUrlopenResp":
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _make_synthetic_mp4(dst: Path, duration: float = 2.4) -> None:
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
        f"testsrc=duration={duration}:size=320x180:rate=30",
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
    assert res.returncode == 0 and dst.exists() and dst.stat().st_size > 2000, f"ffmpeg synth mp4 failed: {res.stderr!r}"


def _make_synthetic_mp3(dst: Path, duration: float = 2.0) -> None:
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
        f"sine=frequency=330:duration={duration}:sample_rate=44100",
        "-c:a",
        "libmp3lame",
        "-b:a",
        "128k",
        str(dst),
    ]
    res = subprocess.run(cmd, capture_output=True, shell=False, check=False, timeout=20)
    assert res.returncode == 0 and dst.exists() and dst.stat().st_size > 1000, f"ffmpeg synth mp3 failed: {res.stderr!r}"


class Round30ClipStudioTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.media_dir = self.root / "media"
        self.static_dir = self.root / "static"
        self.static_dir.mkdir(parents=True, exist_ok=True)
        (self.static_dir / "index.html").write_text("<!doctype html><title>AUX R30</title>", encoding="utf-8")

        self.pin_file = self.root / "pin.json"
        self.pin_file.write_text(json.dumps(hash_pin("3030", iterations=10000)), encoding="utf-8")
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

    def _unlock(self) -> tuple[str, str, str]:
        _, _, ch_raw = self._http("GET", "/api/aux/auth/challenge")
        ch = json.loads(ch_raw.decode("utf-8"))
        st, hdrs, raw = self._http(
            "POST",
            "/api/aux/auth/unlock",
            {"pin": "3030", "nonce": ch["nonce"], "csrf_token": ch["csrf_token"]},
        )
        self.assertEqual(st, 200)
        d = json.loads(raw.decode("utf-8"))
        return str(d["session_id"]), str(d["csrf_token"]), hdrs.get("set-cookie", "")

    def test_01_wan_cf_connecting_ip_and_sliding_cookie_renewal(self) -> None:
        # CF-Connecting-IP trusted ONLY from loopback proxy peer
        self.assertEqual(
            resolve_client_ip(
                {"CF-Connecting-IP": "203.0.113.77", "X-Real-IP": "198.51.100.2", "X-Forwarded-For": "1.2.3.4, 9.9.9.9"},
                "127.0.0.1",
            ),
            "203.0.113.77",
        )
        self.assertEqual(
            resolve_client_ip(
                {"CF-Connecting-IP": "203.0.113.77", "X-Real-IP": "198.51.100.2"},
                "198.51.100.50",
            ),
            "198.51.100.50",
        )
        # Invalid CF-Connecting-IP falls back safely to X-Real-IP
        self.assertEqual(
            resolve_client_ip({"CF-Connecting-IP": "not-an-ip", "X-Real-IP": "198.51.100.7"}, "::1"),
            "198.51.100.7",
        )

        # Unlock cookie attributes + sliding session renewal when aged > 5m
        sid, csrf, cookie_hdr = self._unlock()
        self.assertIn("HttpOnly", cookie_hdr)
        self.assertIn("Secure", cookie_hdr)
        self.assertIn("SameSite=Lax", cookie_hdr)
        self.assertIn(f"Max-Age={SESSION_TTL_SECS}", cookie_hdr)

        # Backdate expires_at by 3600s in SQLite to trigger sliding renewal
        aged_exp = int(time.time()) + SESSION_TTL_SECS - 3600
        with self.app.db.transaction() as conn:
            conn.execute("UPDATE sessions SET expires_at = ? WHERE session_id = ?", (aged_exp, sid))

        st, hdrs, raw = self._http("GET", "/api/aux/session", headers={"Cookie": f"aux_session={sid}"})
        self.assertEqual(st, 200)
        self.assertTrue(json.loads(raw)["authenticated"])
        refreshed = hdrs.get("set-cookie", "")
        self.assertIn(f"aux_session={sid}", refreshed)
        self.assertIn("HttpOnly", refreshed)
        self.assertIn("Secure", refreshed)
        self.assertIn("SameSite=Lax", refreshed)
        self.assertIn(f"Max-Age={SESSION_TTL_SECS}", refreshed)

        with self.app.db.read() as conn:
            new_exp = int(conn.execute("SELECT expires_at FROM sessions WHERE session_id = ?", (sid,)).fetchone()[0])
        self.assertGreater(new_exp, aged_exp + 3000)

        # Lock STILL emits Max-Age=0 clearing cookie even if session was aged
        with self.app.db.transaction() as conn:
            conn.execute("UPDATE sessions SET expires_at = ? WHERE session_id = ?", (aged_exp, sid))
        st_lock, hdrs_lock, _ = self._http(
            "POST",
            "/api/aux/auth/lock",
            {},
            headers={"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf},
        )
        self.assertEqual(st_lock, 200)
        self.assertIn("Max-Age=0", hdrs_lock.get("set-cookie", ""))

    def test_02_clip_routes_unauth_401_empty_csrf_403_and_version(self) -> None:
        st_h, _, raw_h = self._http("GET", "/api/health")
        self.assertEqual(st_h, 200)
        self.assertEqual(json.loads(raw_h)["version"], VERSION)

        fake_uid = "a" * 32
        for method, path, body in (
            ("GET", "/api/aux/clips/capabilities", None),
            ("POST", "/api/aux/clips/upload/init", {"total_bytes": 100}),
            ("GET", f"/api/aux/clips/upload/{fake_uid}", None),
            ("DELETE", f"/api/aux/clips/upload/{fake_uid}", None),
            ("PUT", f"/api/aux/clips/upload/{fake_uid}/chunk?index=0", b"1234"),
            ("POST", f"/api/aux/clips/upload/{fake_uid}/complete", {}),
            ("POST", "/api/aux/clips/render", {"segments": []}),
        ):
            st, _, raw = self._http(method, path, body=body)
            self.assertEqual(st, 401, f"{method} {path} expected 401, got {st}")
            self.assertEqual(len(raw), 0, f"{method} {path} must have 0-byte 401 body")

        sid, _csrf, _ = self._unlock()
        cookie_only = {"Cookie": f"aux_session={sid}"}
        for method, path, body, extra in (
            ("POST", "/api/aux/clips/upload/init", {"total_bytes": 100}, {}),
            ("PUT", f"/api/aux/clips/upload/{fake_uid}/chunk?index=0", b"1234", {"Content-Type": "application/octet-stream"}),
            ("POST", f"/api/aux/clips/upload/{fake_uid}/complete", {}, {}),
            ("DELETE", f"/api/aux/clips/upload/{fake_uid}", None, {}),
            ("POST", "/api/aux/clips/render", {"segments": []}, {}),
        ):
            h = dict(cookie_only)
            h.update(extra)
            st, hdrs, _ = self._http(method, path, body=body, headers=h)
            self.assertEqual(st, 403, f"{method} {path} without CSRF expected 403, got {st}")
            if body:
                self.assertEqual(hdrs.get("connection", "").lower(), "close")

    def test_03_capabilities_a15_draining_vs_active_and_zero_leaks(self) -> None:
        sid, _, _ = self._unlock()
        hdrs = {"Cookie": f"aux_session={sid}"}

        draining_workers = {
            "workers": [
                {
                    "worker_id": "gpu-nvenc-01",
                    "state": "draining",
                    "ip": "10.255.0.246",
                    "capabilities": ["media.nvenc.transcode/v1"],
                    "live_vram_free_mb": 7000,
                    "gpus_live": [{"temp_c": 52}],
                }
            ]
        }
        with mock.patch("aux_app.clips._open_diffuser_no_redirect", return_value=_FakeUrlopenResp(200, draining_workers)):
            st, _, raw = self._http("GET", "/api/aux/clips/capabilities", headers=hdrs)
            self.assertEqual(st, 200)
            data = json.loads(raw)
            self.assertFalse(data["diffuser_nvenc_active"])
            self.assertEqual(data["render_engine"], "local_ffmpeg")
            txt = raw.decode("utf-8")
            self.assertNotIn("10.255.0.246", txt)
            self.assertNotIn("gpu-nvenc-01", txt)

        active_workers = {
            "workers": [
                {
                    "worker_id": "gpu-nvenc-01",
                    "state": "active",
                    "capabilities": ["media.nvenc.transcode/v1"],
                    "live_vram_free_mb": 6144,
                    "gpus_live": [{"temp_c": 58}],
                }
            ]
        }
        with mock.patch("aux_app.clips._open_diffuser_no_redirect", return_value=_FakeUrlopenResp(200, active_workers)):
            st, _, raw = self._http("GET", "/api/aux/clips/capabilities", headers=hdrs)
            self.assertEqual(st, 200)
            data = json.loads(raw)
            self.assertTrue(data["diffuser_nvenc_active"])
            self.assertEqual(data["render_engine"], "a15_nvenc")

        hot_workers = {
            "workers": [
                {
                    "worker_id": "gpu-nvenc-01",
                    "state": "active",
                    "capabilities": ["media.nvenc.transcode/v1"],
                    "live_vram_free_mb": 6144,
                    "gpus_live": [{"temp_c": 88}],
                }
            ]
        }
        with mock.patch("aux_app.clips._open_diffuser_no_redirect", return_value=_FakeUrlopenResp(200, hot_workers)):
            st, _, raw = self._http("GET", "/api/aux/clips/capabilities", headers=hdrs)
            self.assertEqual(st, 200)
            data = json.loads(raw)
            self.assertFalse(data["diffuser_nvenc_active"])
            self.assertEqual(data["render_engine"], "local_ffmpeg")

    def test_04_resumable_chunk_upload_dup_409_bad_codec_and_complete(self) -> None:
        sid, csrf, _ = self._unlock()
        auth_h = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}

        # Oversized total_bytes -> 413
        st_big, _, _ = self._http(
            "POST",
            "/api/aux/clips/upload/init",
            {"filename": "huge.mp4", "total_bytes": clips_mod.MAX_CLIP_UPLOAD_BYTES + 1},
            headers=auth_h,
        )
        self.assertEqual(st_big, 413)

        # Bad media format (HLS playlist / ZIP) rejected 400 and cleaned up
        bad_blob = b"#EXTM3U\n#EXT-X-TARGETDURATION:10\nhttp://127.0.0.1/secret\n"
        st_bi, _, raw_bi = self._http(
            "POST",
            "/api/aux/clips/upload/init",
            {"filename": "evil.m3u8", "total_bytes": len(bad_blob)},
            headers=auth_h,
        )
        self.assertEqual(st_bi, 201)
        bad_uid = json.loads(raw_bi)["upload_id"]
        st_bc, _, _ = self._http(
            "PUT",
            f"/api/aux/clips/upload/{bad_uid}/chunk?index=0",
            body=bad_blob,
            headers={**auth_h, "Content-Type": "application/octet-stream"},
        )
        self.assertEqual(st_bc, 200)
        st_bf, _, raw_bf = self._http("POST", f"/api/aux/clips/upload/{bad_uid}/complete", {}, headers=auth_h)
        self.assertEqual(st_bf, 400)
        self.assertEqual(json.loads(raw_bf)["error"], "invalid_media_format")
        self.assertFalse((self.app.clips.uploads_dir / bad_uid).exists())

        # Valid synthetic MP4 split across 2 chunks (patch chunk size to half the clip for multi-chunk test)
        src_mp4 = self.root / "clutch.mp4"
        _make_synthetic_mp4(src_mp4, duration=2.2)
        mp4_bytes = src_mp4.read_bytes()
        split_sz = (len(mp4_bytes) // 2) + 128

        with mock.patch.object(clips_mod, "CLIP_CHUNK_BYTES", split_sz):
            st_i, _, raw_i = self._http(
                "POST",
                "/api/aux/clips/upload/init",
                {"filename": "../nether/Warden Escape.mp4", "total_bytes": len(mp4_bytes)},
                headers=auth_h,
            )
            self.assertEqual(st_i, 201)
            init_d = json.loads(raw_i)
            uid = init_d["upload_id"]
            self.assertRegex(uid, r"^[a-f0-9]{32}$")
            self.assertEqual(init_d["expected_chunks"], 2)
            self.assertEqual(init_d["title"], "Warden Escape")

            c0 = mp4_bytes[:split_sz]
            c1 = mp4_bytes[split_sz:]

            # Out-of-range chunk index -> 409
            st_oor, _, _ = self._http(
                "PUT",
                f"/api/aux/clips/upload/{uid}/chunk?index=5",
                body=c1,
                headers={**auth_h, "Content-Type": "application/octet-stream"},
            )
            self.assertEqual(st_oor, 409)

            # Wrong size for chunk 0 -> 409
            st_ws, _, _ = self._http(
                "PUT",
                f"/api/aux/clips/upload/{uid}/chunk?index=0",
                body=c0[:-5],
                headers={**auth_h, "Content-Type": "application/octet-stream"},
            )
            self.assertEqual(st_ws, 409)

            # Upload chunk 0 -> 200
            st_c0, _, raw_c0 = self._http(
                "PUT",
                f"/api/aux/clips/upload/{uid}/chunk?index=0",
                body=c0,
                headers={**auth_h, "Content-Type": "application/octet-stream"},
            )
            self.assertEqual(st_c0, 200)
            self.assertEqual(json.loads(raw_c0)["received_chunks"], [0])

            # Duplicate chunk 0 -> 409
            st_dup, _, raw_dup = self._http(
                "PUT",
                f"/api/aux/clips/upload/{uid}/chunk?index=0",
                body=c0,
                headers={**auth_h, "Content-Type": "application/octet-stream"},
            )
            self.assertEqual(st_dup, 409)
            self.assertEqual(json.loads(raw_dup)["error"], "duplicate_chunk")

            # Resume check GET -> shows [0], not ready
            st_st, _, raw_st = self._http("GET", f"/api/aux/clips/upload/{uid}", headers={"Cookie": f"aux_session={sid}"})
            self.assertEqual(st_st, 200)
            st_d = json.loads(raw_st)
            self.assertEqual(st_d["received_chunks"], [0])
            self.assertFalse(st_d["complete_ready"])

            # Incomplete complete -> 409
            st_inc, _, raw_inc = self._http("POST", f"/api/aux/clips/upload/{uid}/complete", {}, headers=auth_h)
            self.assertEqual(st_inc, 409)
            self.assertEqual(json.loads(raw_inc)["missing_chunks"], [1])

            # Upload chunk 1 -> 200, ready
            st_c1, _, raw_c1 = self._http(
                "PUT",
                f"/api/aux/clips/upload/{uid}/chunk?index=1",
                body=c1,
                headers={**auth_h, "Content-Type": "application/octet-stream"},
            )
            self.assertEqual(st_c1, 200)
            self.assertTrue(json.loads(raw_c1)["complete_ready"])

            # Complete -> 201 registered in Vault as video_clip
            st_done, _, raw_done = self._http("POST", f"/api/aux/clips/upload/{uid}/complete", {}, headers=auth_h)
            self.assertEqual(st_done, 201, f"complete failed: {raw_done!r}")
            done_d = json.loads(raw_done)
            item = done_d["item"]
            self.assertEqual(item["category"], "video_clip")
            self.assertIn("mp4", item["formats"])
            self.assertIn("png", item["formats"])
            self.assertEqual(done_d["probe"]["video_codec"], "h264")
            self.assertFalse((self.app.clips.uploads_dir / uid).exists())

            # HTTP 206 Range streaming on uploaded MP4 + poster PNG works
            st_rng, hdrs_rng, b_rng = self._http(
                "GET",
                f"/api/aux/vault/{item['id']}/download?fmt=mp4&inline=1",
                headers={"Cookie": f"aux_session={sid}", "Range": "bytes=0-1023"},
            )
            self.assertEqual(st_rng, 206)
            self.assertEqual(len(b_rng), 1024)
            self.assertIn("bytes 0-1023/", hdrs_rng.get("content-range", ""))

            st_png, _, b_png = self._http(
                "GET",
                f"/api/aux/vault/{item['id']}/download?fmt=png&inline=1",
                headers={"Cookie": f"aux_session={sid}"},
            )
            self.assertEqual(st_png, 200)
            self.assertTrue(b_png.startswith(b"\x89PNG\r\n\x1a\n"))

            # Minecraft disc pack rejected cleanly for video_clip
            st_mc, _, _ = self._http(
                "GET",
                f"/api/aux/vault/{item['id']}/minecraft-pack.zip",
                headers={"Cookie": f"aux_session={sid}"},
            )
            self.assertEqual(st_mc, 400)

        # Orphan 2h reaper cleans up expired staging uploads
        st_o, _, raw_o = self._http("POST", "/api/aux/clips/upload/init", {"total_bytes": 512}, headers=auth_h)
        self.assertEqual(st_o, 201)
        oid = json.loads(raw_o)["upload_id"]
        self.assertTrue((self.app.clips.uploads_dir / oid).exists())
        purged = self.app.clips.purge_stale_uploads(now_ts=int(time.time()) + clips_mod.UPLOAD_ORPHAN_TTL_SECS + 5)
        self.assertGreaterEqual(purged, 1)
        self.assertFalse((self.app.clips.uploads_dir / oid).exists())

    def test_05_clip_render_trim_replay_speed_zoom_9x16_bgm_ducking_zero_drawtext(self) -> None:
        # Hard security invariant: ZERO drawtext anywhere in aux_app/clips.py
        clips_src = Path(clips_mod.__file__).read_text(encoding="utf-8")
        self.assertNotIn("drawtext", clips_src.lower())

        sid, csrf, _ = self._unlock()
        auth_h = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}

        # Seed a real 3.0s gameplay MP4 clip and a real 2.0s MP3 BGM in Vault
        clip_id, clip_dir = self.app.vault.create_item_dir()
        _make_synthetic_mp4(clip_dir / FILENAME_BY_FORMAT["mp4"], duration=3.0)
        self.app.vault.register_item(
            item_id=clip_id,
            kind="video_clip",
            title="Boss Fight Clip",
            duration_secs=3.0,
            formats=["mp4"],
        )

        bgm_id, bgm_dir = self.app.vault.create_item_dir()
        _make_synthetic_mp3(bgm_dir / FILENAME_BY_FORMAT["mp3"], duration=2.0)
        self.app.vault.register_item(
            item_id=bgm_id,
            kind="instrumental_beat",
            title="Hype Beat",
            duration_secs=2.0,
            formats=["mp3"],
        )

        # Invalid speed -> 400; invalid zoom -> 400
        st_bad_s, _, _ = self._http(
            "POST",
            "/api/aux/clips/render",
            {"segments": [{"vault_id": clip_id, "in_sec": 0.0, "out_sec": 1.0, "speed": 3.0}]},
            headers=auth_h,
        )
        self.assertEqual(st_bad_s, 400)

        st_bad_z, _, _ = self._http(
            "POST",
            "/api/aux/clips/render",
            {"segments": [{"vault_id": clip_id, "in_sec": 0.0, "out_sec": 1.0, "zoom": 2.0}]},
            headers=auth_h,
        )
        self.assertEqual(st_bad_z, 400)

        # Full render: 2 segments (seg1 with 1.35x zoom + instant_replay 0.5x; seg2 at 2x),
        # 9:16 vertical Short, fade transition, BGM + voice_ducking, AND sanitized 1280x720 caption PNG overlay!
        cap_png = build_astra_gradient_png(1280, 720)
        cap_b64 = base64.b64encode(cap_png).decode("ascii")

        st_r, _, raw_r = self._http(
            "POST",
            "/api/aux/clips/render",
            {
                "title": "Nether Clutch Short",
                "aspect": "9:16",
                "transition": "fade",
                "bgm_vault_id": bgm_id,
                "bgm_volume": 0.25,
                "voice_ducking": True,
                "caption_png_b64": cap_b64,
                "segments": [
                    {"vault_id": clip_id, "in_sec": 0.0, "out_sec": 1.2, "speed": 1, "zoom": 1.35, "instant_replay": True},
                    {"vault_id": clip_id, "in_sec": 1.0, "out_sec": 2.6, "speed": 2, "zoom": 1.0, "instant_replay": False},
                ],
            },
            headers=auth_h,
        )
        self.assertEqual(st_r, 201, f"render failed: {raw_r!r}")
        rd = json.loads(raw_r)
        self.assertEqual(rd["render_engine"], "local_ffmpeg")
        self.assertEqual(rd["segments_rendered"], 3)
        self.assertEqual(rd["aspect"], "9:16")
        out_item = rd["item"]
        self.assertEqual(out_item["category"], "video")
        self.assertIn("mp4", out_item["formats"])
        self.assertIn("png", out_item["formats"])
        # Expected duration: 1.2 + (1.2 / 0.5 = 2.4) + (1.6 / 2 = 0.8) = ~4.4s
        self.assertGreaterEqual(rd["duration_secs"], 3.8)
        self.assertLessEqual(rd["duration_secs"], 5.2)

        # Verify output file dimensions via ffprobe (720x1280, H.264 + AAC)
        out_row = self.app.vault.get_item_row(out_item["id"])
        self.assertIsNotNone(out_row)
        out_mp4 = self.media_dir / str(out_row["rel_dir"]) / FILENAME_BY_FORMAT["mp4"]
        ok_p, probe, err_p = self.app.clips._probe_video_file(out_mp4)
        self.assertTrue(ok_p, f"rendered output probe failed: {err_p}")
        self.assertEqual((probe["width"], probe["height"]), (720, 1280))
        self.assertEqual(probe["video_codec"], "h264")
        self.assertTrue(probe["has_audio"])


    def test_06_sliding_chunk_expiry_extends_past_2h_and_caps_at_24h(self) -> None:
        t0 = 1_800_000_000
        with mock.patch.object(clips_mod, "CLIP_CHUNK_BYTES", 1024):
            # Active slow WAN upload (3 chunks = 3072 bytes)
            c_init, d_init = self.app.clips.init_upload({"title": "Slow WAN Clip", "total_bytes": 3072}, now_ts=t0)
            self.assertEqual(c_init, 201)
            uid = d_init["upload_id"]

            # Idle upload initialized at the same time (never receives chunks)
            c_idle, d_idle = self.app.clips.init_upload({"title": "Idle Clip", "total_bytes": 1024}, now_ts=t0)
            self.assertEqual(c_idle, 201)
            idle_uid = d_idle["upload_id"]

            # Chunk 0 arrives at t0 + 110 min (6600s): must refresh expires_at past t0 + 2h (to t0 + 13800)
            t1 = t0 + (110 * 60)
            st0, resp0, consumed0 = self.app.clips.store_chunk(
                uid, "0", "application/octet-stream", "1024", io.BytesIO(b"A" * 1024), now_ts=t1
            )
            self.assertEqual(st0, 200)
            self.assertTrue(consumed0)
            self.assertEqual(resp0["received_chunks"], [0])

            udir = self.app.clips._resolve_upload_dir(uid)
            assert udir is not None
            meta1 = self.app.clips._read_meta(udir)
            assert meta1 is not None
            self.assertEqual(meta1["expires_at"], t1 + clips_mod.UPLOAD_ORPHAN_TTL_SECS)
            self.assertGreater(meta1["expires_at"], t0 + clips_mod.UPLOAD_ORPHAN_TTL_SECS)

            # At t0 + 2h + 5s, reaper deletes the idle upload but keeps the active slow upload alive!
            purged = self.app.clips.purge_stale_uploads(now_ts=t0 + clips_mod.UPLOAD_ORPHAN_TTL_SECS + 5)
            self.assertEqual(purged, 1)
            self.assertFalse((self.app.clips.uploads_dir / idle_uid).exists())
            self.assertTrue(udir.exists())

            # Advance near the 24h hard lifetime cap (created_at + 86000s):
            # simulate resumed chunks keeping it alive until t_near_cap
            t_near_cap = t0 + clips_mod.MAX_UPLOAD_LIFETIME_SECS - 400
            meta1["expires_at"] = t_near_cap + 60
            self.app.clips._write_meta(udir, meta1)

            st1, _resp1, consumed1 = self.app.clips.store_chunk(
                uid, "1", "application/octet-stream", "1024", io.BytesIO(b"B" * 1024), now_ts=t_near_cap
            )
            self.assertEqual(st1, 200)
            self.assertTrue(consumed1)
            meta2 = self.app.clips._read_meta(udir)
            assert meta2 is not None
            # Strictly capped at created_at + 86400 (24h hard lifetime)
            self.assertEqual(meta2["expires_at"], t0 + clips_mod.MAX_UPLOAD_LIFETIME_SECS)

            # Past 24h hard cap, reaper deletes even a previously active upload
            purged2 = self.app.clips.purge_stale_uploads(now_ts=t0 + clips_mod.MAX_UPLOAD_LIFETIME_SECS + 1)
            self.assertEqual(purged2, 1)
            self.assertFalse(udir.exists())


    def test_07_reaper_skips_active_upload_mid_chunk_write_and_abort_returns_404(self) -> None:
        t0 = 1_800_100_000

        class _PausingReader:
            def __init__(self, payload: bytes, entered: threading.Event, release: threading.Event) -> None:
                self._buf = payload
                self._pos = 0
                self._entered = entered
                self._release = release

            def read(self, n: int = -1) -> bytes:
                if self._pos == 0:
                    self._entered.set()
                    self._release.wait(timeout=5.0)
                if self._pos >= len(self._buf):
                    return b""
                end = len(self._buf) if n < 0 else min(len(self._buf), self._pos + n)
                out = self._buf[self._pos : end]
                self._pos = end
                return out

        with mock.patch.object(clips_mod, "CLIP_CHUNK_BYTES", 1024):
            # Case A: Reaper runs while store_chunk() is paused mid-write -> must skip active upload!
            c_init, d_init = self.app.clips.init_upload({"title": "Active Stream Clip", "total_bytes": 2048}, now_ts=t0)
            self.assertEqual(c_init, 201)
            uid = d_init["upload_id"]
            udir = self.app.clips._resolve_upload_dir(uid)
            assert udir is not None

            entered = threading.Event()
            release = threading.Event()
            reader = _PausingReader(b"Z" * 1024, entered, release)
            result_box: list[tuple[int, dict, bool]] = []

            def _worker() -> None:
                result_box.append(
                    self.app.clips.store_chunk(
                        uid,
                        "0",
                        "application/octet-stream",
                        "1024",
                        reader,  # type: ignore[arg-type]
                        now_ts=t0 + 6600,
                    )
                )

            th = threading.Thread(target=_worker, daemon=True)
            th.start()
            self.assertTrue(entered.wait(timeout=3.0), "store_chunk did not reach rfile.read")

            # Hourly reaper fires past the old 2h expiry while chunk write is actively streaming!
            purged = self.app.clips.purge_stale_uploads(now_ts=t0 + clips_mod.UPLOAD_ORPHAN_TTL_SECS + 120)
            self.assertEqual(purged, 0)
            self.assertTrue(udir.exists())

            release.set()
            th.join(timeout=5.0)
            self.assertEqual(len(result_box), 1)
            st, resp, consumed = result_box[0]
            self.assertEqual(st, 200)
            self.assertTrue(resp["ok"])
            self.assertTrue(consumed)
            self.assertEqual((udir / "part_0000.bin").read_bytes(), b"Z" * 1024)
            self.assertEqual(self.app.clips._active_uploads, {})

            # Case B: Explicit abort deletes udir mid-write -> store_chunk MUST return 404 (never false 200!)
            c_b, d_b = self.app.clips.init_upload({"title": "Aborted Mid Stream", "total_bytes": 1024}, now_ts=t0)
            self.assertEqual(c_b, 201)
            uid_b = d_b["upload_id"]
            entered_b = threading.Event()
            release_b = threading.Event()
            reader_b = _PausingReader(b"Q" * 1024, entered_b, release_b)
            box_b: list[tuple[int, dict, bool]] = []

            def _worker_b() -> None:
                box_b.append(
                    self.app.clips.store_chunk(
                        uid_b,
                        "0",
                        "application/octet-stream",
                        "1024",
                        reader_b,  # type: ignore[arg-type]
                        now_ts=t0 + 10,
                    )
                )

            th_b = threading.Thread(target=_worker_b, daemon=True)
            th_b.start()
            self.assertTrue(entered_b.wait(timeout=3.0))
            st_ab, _ = self.app.clips.abort_upload(uid_b)
            self.assertEqual(st_ab, 200)
            release_b.set()
            th_b.join(timeout=5.0)
            self.assertEqual(len(box_b), 1)
            st_res, resp_res, _ = box_b[0]
            self.assertEqual(st_res, 404)
            self.assertEqual(resp_res["error"], "upload_expired")
            self.assertEqual(self.app.clips._active_uploads, {})


if __name__ == "__main__":
    unittest.main()
