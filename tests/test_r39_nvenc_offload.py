"""Round 39 hermetic tests: Optional idle gpu-nvenc-01 media.nvenc.transcode/v1 final-pass offload (<=1.3 MiB, 0 WoL)."""

from __future__ import annotations

import base64
import http.client
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

from aux_app import VERSION
from aux_app.auth import hash_pin
import aux_app.clips as clips_mod
from aux_app.config import load_config
from aux_app.server import create_server
from aux_app.vault import FILENAME_BY_FORMAT


class _FakeUrlopenResp:
    def __init__(self, status: int, payload: dict):
        self.status = status
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self, n: int = -1) -> bytes:
        return self._raw if n < 0 else self._raw[:n]

    def __enter__(self) -> "_FakeUrlopenResp":
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _make_mp4(dst: Path, duration: float = 1.2) -> None:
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
        f"color=c=blue:s=320x180:r=30:d={duration}",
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
    assert res.returncode == 0 and dst.exists() and dst.stat().st_size > 1000


class Round39NvencOffloadTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.media_dir = self.root / "media"
        self.static_dir = self.root / "static"
        self.static_dir.mkdir(parents=True, exist_ok=True)
        (self.static_dir / "index.html").write_text("<!doctype html><title>AUX R39</title>", encoding="utf-8")

        self.pin_file = self.root / "pin.json"
        self.pin_file.write_text(json.dumps(hash_pin("3939", iterations=10000)), encoding="utf-8")
        self.env_file = self.root / "empty.env"
        self.env_file.write_text("", encoding="utf-8")
        self.bearer_secret = f"bearer-{secrets.token_hex(12)}"
        self.bearer_file = self.root / "fleet-worker.json"
        self.bearer_file.write_text(json.dumps({"enroll_bearer": self.bearer_secret}), encoding="utf-8")
        os.chmod(self.bearer_file, 0o600)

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
                "DIFFUSER_BEARER_FILE": str(self.bearer_file),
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
            {"pin": "3939", "nonce": ch["nonce"], "csrf_token": ch["csrf_token"]},
        )
        self.assertEqual(st, 200)
        d = json.loads(raw.decode("utf-8"))
        return str(d["session_id"]), str(d["csrf_token"])

    def _seed_clip(self) -> str:
        cid, cdir = self.app.vault.create_item_dir()
        _make_mp4(cdir / FILENAME_BY_FORMAT["mp4"], duration=1.2)
        self.app.vault.register_item(item_id=cid, kind="video_clip", title="Clip", duration_secs=1.2, formats=["mp4"])
        return cid

    def test_01_capabilities_exposes_nvenc_max_raw_bytes_and_version(self) -> None:
        st_h, _, raw_h = self._http("GET", "/api/health")
        self.assertEqual(st_h, 200)
        self.assertEqual(json.loads(raw_h)["version"], VERSION)

        sid, _ = self._unlock()
        with mock.patch("aux_app.clips._open_diffuser_no_redirect", side_effect=OSError("offline")):
            st_c, _, raw_c = self._http("GET", "/api/aux/clips/capabilities", headers={"Cookie": f"aux_session={sid}"})
        self.assertEqual(st_c, 200)
        caps = json.loads(raw_c)
        self.assertEqual(caps["nvenc_max_raw_bytes"], 1_300_000)
        self.assertNotIn(self.bearer_secret, raw_c.decode("utf-8"))

    def test_02_active_small_clip_offloads_to_a15_nvenc_and_zero_token_leak(self) -> None:
        sid, csrf = self._unlock()
        auth_h = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}
        cid = self._seed_clip()

        # Prepare a real valid MP4 output for the mock GPU Worker response
        a15_mp4 = self.root / "a15_out.mp4"
        _make_mp4(a15_mp4, duration=1.0)
        a15_b64 = base64.b64encode(a15_mp4.read_bytes()).decode("ascii")

        seen_jobs: list[dict] = []

        def _fake_urlopen(req, timeout=10.0):
            url = req.full_url
            if url.endswith("/v1/fleet/workers"):
                return _FakeUrlopenResp(
                    200,
                    {
                        "workers": [
                            {
                                "worker_id": "gpu-nvenc-01",
                                "state": "active",
                                "capabilities": ["media.nvenc.transcode/v1"],
                                "live_vram_free_mb": 6144,
                                "gpus_live": [{"temp_c": 54}],
                            }
                        ]
                    },
                )
            if url.endswith("/v1/fleet/jobs"):
                self.assertEqual(req.get_header("Authorization"), f"Bearer {self.bearer_secret}")
                self.assertTrue((req.get_header("Idempotency-key") or "").startswith("aux-clip-nvenc-"))
                body = json.loads(req.data.decode("utf-8"))
                seen_jobs.append(body)
                return _FakeUrlopenResp(
                    200,
                    {
                        "state": "succeeded",
                        "output": {"ok": True, "output_b64": a15_b64, "bytes": a15_mp4.stat().st_size, "codec": "h264_nvenc"},
                    },
                )
            raise AssertionError(f"Unexpected outbound URL: {url}")

        with mock.patch("aux_app.clips._open_diffuser_no_redirect", side_effect=_fake_urlopen):
            st, _, raw = self._http(
                "POST",
                "/api/aux/clips/render",
                {"title": "NVENC Offload Test", "segments": [{"vault_id": cid, "in_sec": 0.0, "out_sec": 1.0}]},
                headers=auth_h,
            )
        self.assertEqual(st, 201, f"render failed: {raw!r}")
        rd = json.loads(raw)
        self.assertEqual(rd["render_engine"], "a15_nvenc")
        self.assertEqual(len(seen_jobs), 1)
        self.assertEqual(seen_jobs[0]["capability"], "media.nvenc.transcode/v1")
        self.assertEqual(seen_jobs[0]["input"]["codec"], "h264_nvenc")
        self.assertEqual(seen_jobs[0]["input"]["preset"], "p4")
        self.assertNotIn(self.bearer_secret, raw.decode("utf-8"))

    def test_03_draining_a15_and_oversized_above_1_3mb_skip_without_jobs(self) -> None:
        sid, csrf = self._unlock()
        auth_h = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}
        cid = self._seed_clip()

        # Case A: Draining GPU Worker -> NEVER calls /v1/fleet/jobs or WoL!
        job_calls = {"n": 0}

        def _fake_draining(req, timeout=10.0):
            if req.full_url.endswith("/v1/fleet/workers"):
                return _FakeUrlopenResp(
                    200,
                    {
                        "workers": [
                            {
                                "worker_id": "gpu-nvenc-01",
                                "state": "draining",
                                "capabilities": ["media.nvenc.transcode/v1"],
                            }
                        ]
                    },
                )
            job_calls["n"] += 1
            raise AssertionError("Must NEVER dispatch job when GPU Worker is draining")

        with mock.patch("aux_app.clips._open_diffuser_no_redirect", side_effect=_fake_draining):
            st1, _, raw1 = self._http(
                "POST",
                "/api/aux/clips/render",
                {"title": "Draining Skip", "segments": [{"vault_id": cid, "in_sec": 0.0, "out_sec": 1.0}]},
                headers=auth_h,
            )
        self.assertEqual(st1, 201)
        self.assertEqual(json.loads(raw1)["render_engine"], "local_ffmpeg")
        self.assertEqual(job_calls["n"], 0)

        # Case B: Raw MP4 > NVENC_MAX_RAW_BYTES -> skips cleanly with ZERO Diffuser calls!
        with mock.patch.object(clips_mod, "NVENC_MAX_RAW_BYTES", 512):
            with mock.patch("aux_app.clips._open_diffuser_no_redirect", side_effect=AssertionError("Must skip Diffuser when > 1.3 MiB")):
                st2, _, raw2 = self._http(
                    "POST",
                    "/api/aux/clips/render",
                    {"title": "Oversize Skip", "segments": [{"vault_id": cid, "in_sec": 0.0, "out_sec": 1.0}]},
                    headers=auth_h,
                )
        self.assertEqual(st2, 201)
        self.assertEqual(json.loads(raw2)["render_engine"], "local_ffmpeg")

    def test_04_timeout_and_corrupt_b64_fall_back_seamlessly_to_local_ffmpeg(self) -> None:
        sid, csrf = self._unlock()
        auth_h = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}
        cid = self._seed_clip()

        active_workers = {
            "workers": [
                {
                    "worker_id": "gpu-nvenc-01",
                    "state": "active",
                    "capabilities": ["media.nvenc.transcode/v1"],
                    "live_vram_free_mb": 6144,
                    "gpus_live": [{"temp_c": 52}],
                }
            ]
        }

        # A. Timeout on /v1/fleet/jobs -> fallback to local_ffmpeg
        def _fake_timeout(req, timeout=10.0):
            if req.full_url.endswith("/v1/fleet/workers"):
                return _FakeUrlopenResp(200, active_workers)
            raise TimeoutError("simulated job timeout")

        with mock.patch("aux_app.clips._open_diffuser_no_redirect", side_effect=_fake_timeout):
            st_t, _, raw_t = self._http(
                "POST",
                "/api/aux/clips/render",
                {"title": "Timeout Fallback", "segments": [{"vault_id": cid, "in_sec": 0.0, "out_sec": 1.0}]},
                headers=auth_h,
            )
        self.assertEqual(st_t, 201)
        self.assertEqual(json.loads(raw_t)["render_engine"], "local_ffmpeg")

        # B. Corrupt non-MP4 output_b64 (HLS text) -> rejected by magic check, fallback to local_ffmpeg
        bad_b64 = base64.b64encode(b"#EXTM3U\nhttp://evil.example/a\n" * 10).decode("ascii")

        def _fake_bad_magic(req, timeout=10.0):
            if req.full_url.endswith("/v1/fleet/workers"):
                return _FakeUrlopenResp(200, active_workers)
            return _FakeUrlopenResp(200, {"state": "succeeded", "output": {"ok": True, "output_b64": bad_b64}})

        with mock.patch("aux_app.clips._open_diffuser_no_redirect", side_effect=_fake_bad_magic):
            st_m, _, raw_m = self._http(
                "POST",
                "/api/aux/clips/render",
                {"title": "Bad Magic Fallback", "segments": [{"vault_id": cid, "in_sec": 0.0, "out_sec": 1.0}]},
                headers=auth_h,
            )
        self.assertEqual(st_m, 201)
        self.assertEqual(json.loads(raw_m)["render_engine"], "local_ffmpeg")

        # C. Valid ftyp header with unplayable truncated body -> rejected by ffprobe, fallback to local_ffmpeg
        fake_ftyp_b64 = base64.b64encode(b"\x00\x00\x00\x18ftypmp42" + (b"\x00" * 300)).decode("ascii")

        def _fake_bad_probe(req, timeout=10.0):
            if req.full_url.endswith("/v1/fleet/workers"):
                return _FakeUrlopenResp(200, active_workers)
            return _FakeUrlopenResp(200, {"state": "succeeded", "output": {"ok": True, "output_b64": fake_ftyp_b64}})

        with mock.patch("aux_app.clips._open_diffuser_no_redirect", side_effect=_fake_bad_probe):
            st_p, _, raw_p = self._http(
                "POST",
                "/api/aux/clips/render",
                {"title": "Bad Probe Fallback", "segments": [{"vault_id": cid, "in_sec": 0.0, "out_sec": 1.0}]},
                headers=auth_h,
            )
        self.assertEqual(st_p, 201)
        self.assertEqual(json.loads(raw_p)["render_engine"], "local_ffmpeg")


    def test_05_non_loopback_diffuser_url_blocks_bearer_and_redirects(self) -> None:
        from http.server import BaseHTTPRequestHandler, HTTPServer

        bad_urls = (
            "https://evil.example",
            "http://10.255.0.250:5820",
            "http://attacker:pw@127.0.0.1:5820",
            "file:///etc/passwd",
            "ftp://127.0.0.1:5820",
            "http://127.0.0.1:5820\\@evil.example",
            "http://127.0.0.1:5820?foo=bar",
            "http://127.0.0.1:5820#frag",
        )
        dummy_mp4 = self.root / "tiny.mp4"
        _make_mp4(dummy_mp4, duration=0.8)
        work_dir = self.root / "wtmp"
        work_dir.mkdir(exist_ok=True)

        for bad_url in bad_urls:
            bad_cfg = load_config(
                {
                    "AUX_ENV_FILE": str(self.env_file),
                    "AUX_BIND_HOST": "127.0.0.1",
                    "AUX_BIND_PORT": "0",
                    "AUX_DB_PATH": str(self.root / "aux.db"),
                    "AUX_MEDIA_DIR": str(self.media_dir),
                    "AUX_STATIC_DIR": str(self.static_dir),
                    "AUX_PIN_FILE": str(self.pin_file),
                    "DIFFUSER_URL": bad_url,
                    "DIFFUSER_BEARER_FILE": str(self.bearer_file),
                }
            )
            svc = clips_mod.ClipStudioService(self.app.db, bad_cfg, self.app.vault)
            with mock.patch("aux_app.clips._open_diffuser_no_redirect", side_effect=AssertionError("Must make 0 outbound calls")):
                with mock.patch.object(type(bad_cfg), "read_diffuser_bearer", side_effect=AssertionError("Must not read bearer")):
                    caps = svc.get_capabilities()
                    self.assertFalse(caps["diffuser_nvenc_active"])
                    self.assertEqual(caps["render_engine"], "local_ffmpeg")
                    nv_p, nv_pr = svc._try_a15_nvenc_final_pass(dummy_mp4, work_dir)
                    self.assertIsNone(nv_p)
                    self.assertIsNone(nv_pr)

        # Live local 302 redirect server: _open_diffuser_no_redirect MUST NOT follow redirects!
        class _RedirectHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(302)
                self.send_header("Location", "http://evil.example/steal-bearer")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, fmt: str, *args: object) -> None:
                return

        rsrv = HTTPServer(("127.0.0.1", 0), _RedirectHandler)
        rport = rsrv.server_address[1]
        rth = threading.Thread(target=rsrv.serve_forever, daemon=True)
        rth.start()
        try:
            rcfg = load_config(
                {
                    "AUX_ENV_FILE": str(self.env_file),
                    "AUX_BIND_HOST": "127.0.0.1",
                    "AUX_BIND_PORT": "0",
                    "AUX_DB_PATH": str(self.root / "aux.db"),
                    "AUX_MEDIA_DIR": str(self.media_dir),
                    "AUX_STATIC_DIR": str(self.static_dir),
                    "AUX_PIN_FILE": str(self.pin_file),
                    "DIFFUSER_URL": f"http://127.0.0.1:{rport}",
                    "DIFFUSER_BEARER_FILE": str(self.bearer_file),
                }
            )
            rsvc = clips_mod.ClipStudioService(self.app.db, rcfg, self.app.vault)
            self.assertFalse(rsvc._probe_diffuser_nvenc_active())
        finally:
            rsrv.shutdown()
            rsrv.server_close()


if __name__ == "__main__":
    unittest.main()
