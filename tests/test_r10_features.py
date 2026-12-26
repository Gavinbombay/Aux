"""Round 10 feature & security tests: R10-D 256x256 Minecraft Pack Icon Square Cropper."""

from __future__ import annotations

import base64
import io
import json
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
import zlib

from aux_app import VERSION
from aux_app.auth import hash_pin
from aux_app.config import load_config
from aux_app.server import create_server


def make_png(width: int, height: int, *, rgb: bytes = b"\x22\x18\x44", extra_chunks: list[tuple[bytes, bytes]] | None = None) -> bytes:
    def chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    row = b"\x00" + (rgb * width)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(row * height, level=1)
    parts = [b"\x89PNG\r\n\x1a\n", chunk(b"IHDR", ihdr)]
    for ctype, payload in (extra_chunks or []):
        parts.append(chunk(ctype, payload))
    parts.append(chunk(b"IDAT", idat))
    parts.append(chunk(b"IEND", b""))
    return b"".join(parts)


def list_png_chunk_types(raw: bytes) -> list[bytes]:
    out = []
    pos = 8
    while pos + 12 <= len(raw):
        length = struct.unpack(">I", raw[pos : pos + 4])[0]
        ctype = raw[pos + 4 : pos + 8]
        out.append(ctype)
        pos += 12 + length
    return out


def make_test_wav_and_mp3(dest_dir: Path, freq_hz: int = 440, dur: float = 0.8) -> None:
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


class Round10FeaturesTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.media_dir = self.root / "media"
        self.static_dir = self.root / "static"
        self.static_dir.mkdir(parents=True)
        (self.static_dir / "index.html").write_text("<html><body>AUX R10 Test</body></html>", encoding="utf-8")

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
            with urllib.request.urlopen(req, timeout=25.0) as resp:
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

    def test_01_r10d_unauth_csrf_and_version(self) -> None:
        code, _, raw = self._req("GET", "/api/health")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw)["version"], VERSION)

        cu, _, bu = self._req("POST", "/api/aux/vault/item_1234567890/pack-icon", {"png_data_url": ""})
        self.assertEqual(cu, 401)
        self.assertEqual(bu, b"")

        sid, csrf = self._unlock()
        cov_id, cov_dir = self.app.vault.create_item_dir()
        (cov_dir / "thumb.png").write_bytes(make_png(1280, 720))
        self.app.vault.register_item(item_id=cov_id, kind="thumbnail", title="Cover", formats=["png"])

        icon_b64 = "data:image/png;base64," + base64.b64encode(make_png(256, 256)).decode("ascii")
        c1, _, r1 = self._req(
            "POST",
            f"/api/aux/vault/{cov_id}/pack-icon",
            {"png_data_url": icon_b64},
            headers={"Cookie": f"aux_session={sid}"},
        )
        self.assertEqual(c1, 403)
        self.assertEqual(json.loads(r1)["error"], "csrf_required")

        c2, _, r2 = self._req(
            "POST",
            f"/api/aux/vault/{cov_id}/pack-icon",
            {"png_data_url": icon_b64},
            headers={"Cookie": f"aux_session={sid}", "X-CSRF-Token": "wrong"},
        )
        self.assertEqual(c2, 403)
        self.assertEqual(json.loads(r2)["error"], "invalid_csrf")

    def test_02_r10d_create_pack_icon_sanitizes_inherits_expiry_and_isolates_category(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}

        cp, _, rp = self._req("POST", "/api/aux/youtube/projects", {"title": "Deep Dark Ep 10"}, headers=hdrs)
        self.assertEqual(cp, 201)
        pid = json.loads(rp)["project"]["id"]

        now_ts = int(time.time())
        short_exp = now_ts + 5400
        cov_id, cov_dir = self.app.vault.create_item_dir()
        (cov_dir / "thumb.png").write_bytes(make_png(1280, 720))
        self.app.vault.register_item(
            item_id=cov_id,
            kind="thumbnail",
            title="Warden 16x9 Cover",
            formats=["png"],
            project_id=pid,
            expires_at=short_exp,
        )

        # Build 256x256 PNG carrying malicious/ancillary tEXt + iTXt chunks
        dirty_256 = make_png(
            256,
            256,
            rgb=b"\x99\x33\xcc",
            extra_chunks=[(b"tEXt", b"Author\x00SECRET_META"), (b"iTXt", b"Comment\x00STRIP_ME")],
        )
        data_url = "data:image/png;base64," + base64.b64encode(dirty_256).decode("ascii")

        c, _, raw = self._req(
            "POST",
            f"/api/aux/vault/{cov_id}/pack-icon",
            {"png_data_url": data_url, "title": "Warden Square Icon"},
            headers=hdrs,
        )
        self.assertEqual(c, 201)
        item = json.loads(raw)["item"]
        icon_id = item["id"]
        self.assertEqual(item["kind"], "pack_icon")
        self.assertEqual(item["category"], "pack_icon")
        self.assertEqual(item["formats"], ["png"])

        # Inherits source.expires_at strictly
        icon_row = self.app.vault.get_item_row(icon_id)
        self.assertEqual(int(icon_row["expires_at"]), short_exp)

        # Download sanitized PNG -> verify 256x256 and ZERO ancillary tEXt/iTXt chunks!
        cd, hd, png_bytes = self._req("GET", item["urls"]["stream"], headers=hdrs)
        self.assertEqual(cd, 200)
        self.assertEqual({k.lower(): v for k, v in hd.items()}.get("content-type"), "image/png")
        chunks = list_png_chunk_types(png_bytes)
        self.assertEqual(chunks[0], b"IHDR")
        self.assertEqual(chunks[-1], b"IEND")
        self.assertNotIn(b"tEXt", chunks)
        self.assertNotIn(b"iTXt", chunks)
        w, h = struct.unpack(">II", png_bytes[16:24])
        self.assertEqual((w, h), (256, 256))

        # CRITICAL isolation: pack_icon NEVER hijacks linked 16:9 thumbnail or audio routes!
        song_id, song_dir = self.app.vault.create_item_dir()
        make_test_wav_and_mp3(song_dir)
        self.app.vault.register_item(item_id=song_id, kind="vocal_song", title="Theme", formats=["wav", "mp3"], project_id=pid)
        linked_thumb = self.app.vault.find_linked_thumbnail_row(self.app.vault.get_item_row(song_id))
        self.assertIsNotNone(linked_thumb)
        self.assertEqual(str(linked_thumb["id"]), cov_id)

        # Vault category filtering separates thumbnail vs pack_icon cleanly
        ct, _, rt = self._req("GET", "/api/aux/vault?category=thumbnail", headers=hdrs)
        self.assertEqual(ct, 200)
        self.assertEqual([i["id"] for i in json.loads(rt)["items"]], [cov_id])
        ci, _, ri = self._req("GET", "/api/aux/vault?category=pack_icon", headers=hdrs)
        self.assertEqual(ci, 200)
        self.assertEqual([i["id"] for i in json.loads(ri)["items"]], [icon_id])

        # Pack icon rejected by audio-only & thumbnail-only endpoints
        c_sb, _, _ = self._req("PUT", "/api/aux/soundboard", {"pads": [{"slot": 0, "item_id": icon_id}]}, headers=hdrs)
        self.assertEqual(c_sb, 400)
        c_fx, _, _ = self._req("POST", f"/api/aux/vault/{icon_id}/voice-fx", {"preset": "epic_announcer"}, headers=hdrs)
        self.assertEqual(c_fx, 400)
        c_ov, _, _ = self._req("POST", f"/api/aux/vault/{icon_id}/overlay-thumb", {"overlay_text": "HI", "png_base64": "AA=="}, headers=hdrs)
        self.assertEqual(c_ov, 400)

    def test_03_r10d_custom_icon_id_in_all_4_minecraft_pack_exports(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"X-Aux-Session": sid, "X-CSRF-Token": csrf}

        cov_id, cov_dir = self.app.vault.create_item_dir()
        (cov_dir / "thumb.png").write_bytes(make_png(1280, 720))
        self.app.vault.register_item(item_id=cov_id, kind="thumbnail", title="Cover", formats=["png"])

        custom_256 = make_png(256, 256, rgb=b"\x10\xe0\x88")
        c_ic, _, r_ic = self._req(
            "POST",
            f"/api/aux/vault/{cov_id}/pack-icon",
            {"png_data_url": "data:image/png;base64," + base64.b64encode(custom_256).decode("ascii")},
            headers=hdrs,
        )
        self.assertEqual(c_ic, 201)
        icon_id = json.loads(r_ic)["item"]["id"]

        s1, d1 = self.app.vault.create_item_dir()
        make_test_wav_and_mp3(d1, freq_hz=440)
        self.app.vault.register_item(item_id=s1, kind="vocal_song", title="Track One", formats=["wav", "mp3"])

        s2, d2 = self.app.vault.create_item_dir()
        make_test_wav_and_mp3(d2, freq_hz=660)
        self.app.vault.register_item(item_id=s2, kind="beat", title="Track Two", formats=["wav", "mp3"])

        # All 4 exports embed exact custom 256x256 icon bytes
        for url, entry_name in (
            (f"/api/aux/vault/{s1}/minecraft-pack.zip?disc=cat&icon_id={icon_id}", "pack.png"),
            (f"/api/aux/vault/{s1}/minecraft-pack.mcpack?disc=pigstep&icon_id={icon_id}", "pack_icon.png"),
            (f"/api/aux/vault/album-pack.zip?tracks={s1}:cat,{s2}:pigstep&icon_id={icon_id}", "pack.png"),
            (f"/api/aux/vault/album-pack.mcpack?tracks={s1}:cat,{s2}:pigstep&icon_id={icon_id}", "pack_icon.png"),
        ):
            c, _, zbytes = self._req("GET", url, headers=hdrs)
            self.assertEqual(c, 200, f"Export failed for {url}")
            with zipfile.ZipFile(io.BytesIO(zbytes), "r") as zf:
                embedded = zf.read(entry_name)
                self.assertEqual(embedded, custom_256, f"Icon mismatch in {url}")

        # Reject non-pack_icon (thumbnail), missing, and traversal icon_id
        c_th, _, _ = self._req("GET", f"/api/aux/vault/{s1}/minecraft-pack.zip?disc=cat&icon_id={cov_id}", headers=hdrs)
        self.assertEqual(c_th, 400)
        c_nf, _, _ = self._req("GET", f"/api/aux/vault/{s1}/minecraft-pack.mcpack?disc=cat&icon_id=item_missing_999", headers=hdrs)
        self.assertEqual(c_nf, 404)
        c_tr, _, _ = self._req("GET", f"/api/aux/vault/album-pack.mcpack?tracks={s1}:cat,{s2}:pigstep&icon_id=../etc", headers=hdrs)
        self.assertEqual(c_tr, 400)

    def test_04_r10d_validation_wrong_dims_bad_crc_kid_safe_and_atomic_rollback(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"X-Aux-Session": sid, "X-CSRF-Token": csrf}

        cov_id, cov_dir = self.app.vault.create_item_dir()
        (cov_dir / "thumb.png").write_bytes(make_png(1280, 720))
        self.app.vault.register_item(item_id=cov_id, kind="thumbnail", title="Cover", formats=["png"])

        s1, d1 = self.app.vault.create_item_dir()
        make_test_wav_and_mp3(d1)
        self.app.vault.register_item(item_id=s1, kind="vocal_song", title="Song", formats=["wav", "mp3"])

        # Wrong dimensions (1280x720 instead of 256x256) -> 400 invalid_png
        b64_big = base64.b64encode(make_png(1280, 720)).decode("ascii")
        c_dim, _, r_dim = self._req("POST", f"/api/aux/vault/{cov_id}/pack-icon", {"png_data_url": b64_big}, headers=hdrs)
        self.assertEqual(c_dim, 400)
        self.assertEqual(json.loads(r_dim)["error"], "invalid_png")

        # Corrupted CRC -> 400 invalid_png
        bad_crc = bytearray(make_png(256, 256))
        bad_crc[30] ^= 0xFF
        c_crc, _, r_crc = self._req(
            "POST",
            f"/api/aux/vault/{cov_id}/pack-icon",
            {"png_data_url": base64.b64encode(bytes(bad_crc)).decode("ascii")},
            headers=hdrs,
        )
        self.assertEqual(c_crc, 400)
        self.assertEqual(json.loads(r_crc)["error"], "invalid_png")

        # Trailing bytes after IEND -> 400 invalid_png
        c_tr, _, _ = self._req(
            "POST",
            f"/api/aux/vault/{cov_id}/pack-icon",
            {"png_data_url": base64.b64encode(make_png(256, 256) + b"TAIL").decode("ascii")},
            headers=hdrs,
        )
        self.assertEqual(c_tr, 400)

        # Audio source rejected -> 400 image_required
        b64_256 = base64.b64encode(make_png(256, 256)).decode("ascii")
        c_aud, _, r_aud = self._req("POST", f"/api/aux/vault/{s1}/pack-icon", {"png_data_url": b64_256}, headers=hdrs)
        self.assertEqual(c_aud, 400)
        self.assertEqual(json.loads(r_aud)["error"], "image_required")

        # Kid-safe block on title
        c_prof, _, r_prof = self._req(
            "POST",
            f"/api/aux/vault/{cov_id}/pack-icon",
            {"png_data_url": b64_256, "title": "fucking epic icon"},
            headers=hdrs,
        )
        self.assertEqual(c_prof, 400)
        self.assertTrue(json.loads(r_prof)["blocked"])

        # Atomic rollback on os.replace failure leaves zero orphan dirs/files
        before_dirs = sorted(p.name for p in self.media_dir.iterdir())
        with mock.patch("os.replace", side_effect=OSError("disk full simulated")):
            c_fail, _, r_fail = self._req(
                "POST",
                f"/api/aux/vault/{cov_id}/pack-icon",
                {"png_data_url": b64_256},
                headers=hdrs,
            )
        self.assertEqual(c_fail, 500)
        self.assertEqual(json.loads(r_fail)["error"], "write_failed")
        self.assertEqual(sorted(p.name for p in self.media_dir.iterdir()), before_dirs)


if __name__ == "__main__":
    unittest.main()
