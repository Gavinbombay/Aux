"""Round 36 tests: Clip Studio 4 Starter Templates (read-only) + YouTube Project detach-video (preserves Vault MP4)."""

from __future__ import annotations

import hashlib
import http.client
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
import zipfile

from aux_app import VERSION
from aux_app.auth import hash_pin
import aux_app.clips as clips_mod
from aux_app.config import load_config
from aux_app.server import create_server
from aux_app.vault import FILENAME_BY_FORMAT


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
        f"color=c=teal:s=320x180:r=30:d={duration}",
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


class Round36TemplatesDetachTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.media_dir = self.root / "media"
        self.static_dir = self.root / "static"
        self.static_dir.mkdir(parents=True, exist_ok=True)
        (self.static_dir / "index.html").write_text("<!doctype html><title>AUX R36</title>", encoding="utf-8")

        self.pin_file = self.root / "pin.json"
        self.pin_file.write_text(json.dumps(hash_pin("3636", iterations=10000)), encoding="utf-8")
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
            {"pin": "3636", "nonce": ch["nonce"], "csrf_token": ch["csrf_token"]},
        )
        self.assertEqual(st, 200)
        d = json.loads(raw.decode("utf-8"))
        return str(d["session_id"]), str(d["csrf_token"])

    def _db_fingerprint(self) -> str:
        h = hashlib.sha256()
        with self.app.db.read() as conn:
            tables = [
                r[0]
                for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
            ]
            for tbl in tables:
                h.update(tbl.encode("utf-8") + b"\0")
                for row in conn.execute(f'SELECT * FROM "{tbl}"').fetchall():
                    h.update(repr(tuple(row)).encode("utf-8") + b"\n")
        return h.hexdigest()

    def test_01_clip_templates_unauth_schema_enums_and_zero_writes(self) -> None:
        st_h, _, raw_h = self._http("GET", "/api/health")
        self.assertEqual(st_h, 200)
        self.assertEqual(json.loads(raw_h)["version"], VERSION)

        # Unauth -> 401 0-byte body
        st_u, _, raw_u = self._http("GET", "/api/aux/clips/templates")
        self.assertEqual(st_u, 401)
        self.assertEqual(len(raw_u), 0)

        # Direct call performs zero DB writes
        fp_before = self._db_fingerprint()
        direct = self.app.clips.get_templates()
        fp_after = self._db_fingerprint()
        self.assertEqual(fp_before, fp_after)
        self.assertTrue(direct["read_only"])

        sid, _ = self._unlock()
        st, _, raw = self._http("GET", "/api/aux/clips/templates", headers={"Cookie": f"aux_session={sid}"})
        self.assertEqual(st, 200)
        data = json.loads(raw)
        self.assertTrue(data["ok"])
        self.assertTrue(data["read_only"])
        tmps = data["templates"]
        self.assertEqual(len(tmps), 4)
        self.assertEqual(
            [t["id"] for t in tmps],
            ["boss_clutch_short", "base_tour", "funny_fail_replay", "song_drop_video"],
        )
        for t in tmps:
            self.assertIn(t["aspect"], clips_mod.ALLOWED_ASPECTS)
            self.assertIn(t["transition"], clips_mod.ALLOWED_TRANSITIONS)
            self.assertIn(t["sfx_preset"], clips_mod.BUILTIN_SFX_SPECS)
            self.assertGreaterEqual(float(t["zoom"]), 1.0)
            self.assertLessEqual(float(t["zoom"]), 1.35)
            self.assertIsInstance(t["instant_replay"], bool)
            self.assertTrue(str(t["caption_text"]).strip())

    def test_02_detach_video_auth_csrf_preserves_vault_mp4_and_updates_drop_kit(self) -> None:
        # Unauth -> 401 0-byte body
        st_u, _, raw_u = self._http("POST", "/api/aux/youtube/projects/yt_1234/detach-video", {})
        self.assertEqual(st_u, 401)
        self.assertEqual(len(raw_u), 0)

        sid, csrf = self._unlock()
        # Missing CSRF -> 403
        st_c, _, _ = self._http(
            "POST",
            "/api/aux/youtube/projects/yt_1234/detach-video",
            {},
            headers={"Cookie": f"aux_session={sid}"},
        )
        self.assertEqual(st_c, 403)

        auth_h = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}

        # Unknown project -> 404
        st_np, _, raw_np = self._http(
            "POST", "/api/aux/youtube/projects/yt_missing99/detach-video", {}, headers=auth_h
        )
        self.assertEqual(st_np, 404)
        self.assertEqual(json.loads(raw_np)["error"], "project_not_found")

        # Create project + song (with visualizer MP4 for Drop Kit) + clip video
        st_p, _, raw_p = self._http("POST", "/api/aux/youtube/projects", {"title": "Base Tour Ep 1"}, headers=auth_h)
        self.assertEqual(st_p, 201)
        pid = json.loads(raw_p)["project"]["id"]

        song_id, song_dir = self.app.vault.create_item_dir()
        _make_wav(song_dir / FILENAME_BY_FORMAT["wav"], duration=1.5)
        _make_mp4(song_dir / FILENAME_BY_FORMAT["mp4"], duration=1.5)
        (song_dir / "visualizer_meta.json").write_text(json.dumps({"cover_id": None, "song_id": song_id}), encoding="utf-8")
        self.app.vault.register_item(
            item_id=song_id,
            kind="instrumental_beat",
            title="Tour Beat",
            duration_secs=1.5,
            formats=["wav", "mp4"],
            project_id=pid,
        )

        vid_id, vid_dir = self.app.vault.create_item_dir()
        _make_mp4(vid_dir / FILENAME_BY_FORMAT["mp4"], duration=1.6)
        self.app.vault.register_item(
            item_id=vid_id,
            kind="video",
            title="Tour Clip Edit",
            duration_secs=1.6,
            formats=["mp4"],
        )

        # Attach video -> verify present in project & Drop Kit
        st_att, _, raw_att = self._http(
            "POST", f"/api/aux/youtube/projects/{pid}/attach-video", {"video_vault_id": vid_id}, headers=auth_h
        )
        self.assertEqual(st_att, 200)
        self.assertEqual(json.loads(raw_att)["video_vault_id"], vid_id)

        # Detach video -> clears project link cleanly WITHOUT deleting Vault item or MP4!
        st_det, _, raw_det = self._http(
            "POST", f"/api/aux/youtube/projects/{pid}/detach-video", {}, headers=auth_h
        )
        self.assertEqual(st_det, 200, f"detach failed: {raw_det!r}")
        det_d = json.loads(raw_det)
        self.assertTrue(det_d["detached"])
        self.assertEqual(det_d["previous_video_vault_id"], vid_id)
        self.assertIsNone(det_d["project"]["video_vault_id"])
        self.assertIsNone(det_d["project"]["attached_video"])

        # Vault item and MP4 file remain 100% intact and downloadable!
        st_dl, _, mp4_bytes = self._http(
            "GET",
            f"/api/aux/vault/{vid_id}/download?fmt=mp4",
            headers={"Cookie": f"aux_session={sid}"},
        )
        self.assertEqual(st_dl, 200)
        self.assertGreater(len(mp4_bytes), 1000)

        # Drop Kit no longer includes -clip-video.mp4 after detach
        dk_code, dk_path, _fname, dk_err, dk_msg, _meta = self.app.youtube.build_drop_kit_file(pid)
        self.assertEqual(dk_code, 200, f"Drop Kit failed after detach: {dk_err} {dk_msg}")
        assert dk_path is not None
        try:
            with zipfile.ZipFile(dk_path, "r") as zf:
                names = zf.namelist()
                self.assertFalse(any(n.endswith("-clip-video.mp4") for n in names), f"Unexpected clip video in {names}")
                self.assertTrue(any(n.endswith(".mcpack") for n in names))
        finally:
            dk_path.unlink(missing_ok=True)

        # Idempotent second detach returns 200 with previous_video_vault_id=None
        st_det2, _, raw_det2 = self._http(
            "POST", f"/api/aux/youtube/projects/{pid}/detach-video", {}, headers=auth_h
        )
        self.assertEqual(st_det2, 200)
        self.assertIsNone(json.loads(raw_det2)["previous_video_vault_id"])


if __name__ == "__main__":
    unittest.main()
