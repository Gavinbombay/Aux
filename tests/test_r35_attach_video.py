"""Round 35 tests: Attach rendered Clip Studio video to YouTube project + Drop Kit visibility + calm render_engine_label."""

from __future__ import annotations

import http.client
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest import mock
import zipfile

from aux_app import VERSION
from aux_app.auth import hash_pin
from aux_app.config import load_config
from aux_app.server import create_server
from aux_app.vault import FILENAME_BY_FORMAT


class _FakeWorkersResp:
    def __init__(self, payload: dict):
        self.status = 200
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self, n: int = -1) -> bytes:
        return self._raw if n < 0 else self._raw[:n]

    def __enter__(self) -> "_FakeWorkersResp":
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _make_mp4(dst: Path, duration: float = 1.5) -> None:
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
        f"color=c=purple:s=320x180:r=30:d={duration}",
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


def _make_wav(dst: Path, duration: float = 1.5) -> None:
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
        f"sine=frequency=520:duration={duration}:sample_rate=48000",
        "-ac",
        "2",
        "-c:a",
        "pcm_s16le",
        str(dst),
    ]
    res = subprocess.run(cmd, capture_output=True, shell=False, check=False, timeout=20)
    assert res.returncode == 0 and dst.exists() and dst.stat().st_size > 1000


class Round35AttachVideoTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.media_dir = self.root / "media"
        self.static_dir = self.root / "static"
        self.static_dir.mkdir(parents=True, exist_ok=True)
        (self.static_dir / "index.html").write_text("<!doctype html><title>AUX R35</title>", encoding="utf-8")

        self.pin_file = self.root / "pin.json"
        self.pin_file.write_text(json.dumps(hash_pin("3535", iterations=10000)), encoding="utf-8")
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
            {"pin": "3535", "nonce": ch["nonce"], "csrf_token": ch["csrf_token"]},
        )
        self.assertEqual(st, 200)
        d = json.loads(raw.decode("utf-8"))
        return str(d["session_id"]), str(d["csrf_token"])

    def test_01_attach_video_auth_csrf_rejects_and_persists_with_drop_kit(self) -> None:
        st_h, _, raw_h = self._http("GET", "/api/health")
        self.assertEqual(st_h, 200)
        self.assertEqual(json.loads(raw_h)["version"], VERSION)

        # Unauth -> 401 0-byte body
        st_u, _, raw_u = self._http("POST", "/api/aux/youtube/projects/yt_1234/attach-video", {"video_vault_id": "v1"})
        self.assertEqual(st_u, 401)
        self.assertEqual(len(raw_u), 0)

        sid, csrf = self._unlock()
        # Missing CSRF -> 403
        st_c, _, _ = self._http(
            "POST",
            "/api/aux/youtube/projects/yt_1234/attach-video",
            {"video_vault_id": "v1"},
            headers={"Cookie": f"aux_session={sid}"},
        )
        self.assertEqual(st_c, 403)

        auth_h = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}

        # Create YouTube project
        st_p, _, raw_p = self._http("POST", "/api/aux/youtube/projects", {"title": "Ender Pearl Clutch"}, headers=auth_h)
        self.assertEqual(st_p, 201)
        pid = json.loads(raw_p)["project"]["id"]

        # Seed audio track (with visualizer MP4 for Drop Kit), rendered clip video, and deleted video
        song_id, song_dir = self.app.vault.create_item_dir()
        _make_wav(song_dir / FILENAME_BY_FORMAT["wav"], duration=1.5)
        _make_mp4(song_dir / FILENAME_BY_FORMAT["mp4"], duration=1.5)
        (song_dir / "visualizer_meta.json").write_text(json.dumps({"cover_id": None, "song_id": song_id}), encoding="utf-8")
        self.app.vault.register_item(
            item_id=song_id,
            kind="instrumental_beat",
            title="Clutch Theme",
            duration_secs=1.5,
            formats=["wav", "mp4"],
            project_id=pid,
        )

        vid_id, vid_dir = self.app.vault.create_item_dir()
        _make_mp4(vid_dir / FILENAME_BY_FORMAT["mp4"], duration=1.6)
        self.app.vault.register_item(
            item_id=vid_id,
            kind="video",
            title="Edited Clutch Highlight",
            duration_secs=1.6,
            formats=["mp4"],
        )

        del_id, del_dir = self.app.vault.create_item_dir()
        _make_mp4(del_dir / FILENAME_BY_FORMAT["mp4"], duration=1.0)
        self.app.vault.register_item(item_id=del_id, kind="video_clip", title="Deleted Clip", duration_secs=1.0, formats=["mp4"])
        self.app.vault.delete_item(del_id)

        # Reject invalid ID format -> 400
        st_bad_id, _, _ = self._http(
            "POST", f"/api/aux/youtube/projects/{pid}/attach-video", {"video_vault_id": "../bad"}, headers=auth_h
        )
        self.assertEqual(st_bad_id, 400)

        # Reject audio track (non-video category) -> 400 video_required
        st_aud, _, raw_aud = self._http(
            "POST", f"/api/aux/youtube/projects/{pid}/attach-video", {"video_vault_id": song_id}, headers=auth_h
        )
        self.assertEqual(st_aud, 400)
        self.assertEqual(json.loads(raw_aud)["error"], "video_required")

        # Reject deleted video -> 404 video_not_found
        st_del, _, raw_del = self._http(
            "POST", f"/api/aux/youtube/projects/{pid}/attach-video", {"video_vault_id": del_id}, headers=auth_h
        )
        self.assertEqual(st_del, 404)
        self.assertEqual(json.loads(raw_del)["error"], "video_not_found")

        # Reject unknown project -> 404 project_not_found
        st_np, _, raw_np = self._http(
            "POST", "/api/aux/youtube/projects/yt_missing99/attach-video", {"video_vault_id": vid_id}, headers=auth_h
        )
        self.assertEqual(st_np, 404)
        self.assertEqual(json.loads(raw_np)["error"], "project_not_found")

        # Valid attach -> 200, persists on GET /api/aux/youtube/projects
        st_ok, _, raw_ok = self._http(
            "POST", f"/api/aux/youtube/projects/{pid}/attach-video", {"video_vault_id": vid_id}, headers=auth_h
        )
        self.assertEqual(st_ok, 200, f"attach failed: {raw_ok!r}")
        ok_d = json.loads(raw_ok)
        self.assertEqual(ok_d["video_vault_id"], vid_id)
        self.assertEqual(ok_d["attached_video"]["id"], vid_id)
        self.assertEqual(ok_d["project"]["video_vault_id"], vid_id)

        st_list, _, raw_list = self._http("GET", "/api/aux/youtube/projects", headers={"Cookie": f"aux_session={sid}"})
        self.assertEqual(st_list, 200)
        projs = json.loads(raw_list)["projects"]
        found = [p for p in projs if p["id"] == pid][0]
        self.assertEqual(found["video_vault_id"], vid_id)
        self.assertEqual(found["attached_video"]["title"], "Edited Clutch Highlight")

        # Drop Kit build still resolves song_row cleanly (NOT hijacked by attached video!) and includes clip-video.mp4
        dk_code, dk_path, _fname, dk_err, dk_msg, _meta = self.app.youtube.build_drop_kit_file(pid)
        self.assertEqual(dk_code, 200, f"Drop Kit failed: {dk_err} {dk_msg}")
        assert dk_path is not None
        try:
            with zipfile.ZipFile(dk_path, "r") as zf:
                names = zf.namelist()
                self.assertTrue(any(n.endswith("-clip-video.mp4") for n in names), f"Missing clip video in {names}")
                self.assertTrue(any(n == "ender_pearl_clutch.mp4" for n in names), f"Missing main mp4 in {names}")
                self.assertTrue(any(n.endswith(".mcpack") for n in names))
        finally:
            dk_path.unlink(missing_ok=True)

    def test_02_capabilities_render_engine_label(self) -> None:
        sid, _ = self._unlock()
        hdrs = {"Cookie": f"aux_session={sid}"}

        draining = {
            "workers": [
                {
                    "worker_id": "gpu-nvenc-01",
                    "state": "draining",
                    "ip": "10.255.0.246",
                    "capabilities": ["media.nvenc.transcode/v1"],
                    "live_vram_free_mb": 7000,
                }
            ]
        }
        with mock.patch("aux_app.clips._open_diffuser_no_redirect", return_value=_FakeWorkersResp(draining)):
            st1, _, raw1 = self._http("GET", "/api/aux/clips/capabilities", headers=hdrs)
            self.assertEqual(st1, 200)
            d1 = json.loads(raw1)
            self.assertFalse(d1["diffuser_nvenc_active"])
            self.assertEqual(d1["render_engine_label"], "Local Fast Render")
            self.assertNotIn("10.255.0.246", raw1.decode("utf-8"))

        active = {
            "workers": [
                {
                    "worker_id": "gpu-nvenc-01",
                    "state": "active",
                    "capabilities": ["media.nvenc.transcode/v1"],
                    "live_vram_free_mb": 6144,
                    "gpus_live": [{"temp_c": 56}],
                }
            ]
        }
        with mock.patch("aux_app.clips._open_diffuser_no_redirect", return_value=_FakeWorkersResp(active)):
            st2, _, raw2 = self._http("GET", "/api/aux/clips/capabilities", headers=hdrs)
            self.assertEqual(st2, 200)
            d2 = json.loads(raw2)
            self.assertTrue(d2["diffuser_nvenc_active"])
            self.assertEqual(d2["render_engine_label"], "Diffuser NVENC Turbo Ready")


if __name__ == "__main__":
    unittest.main()
