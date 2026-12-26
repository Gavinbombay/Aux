"""Round 4 feature & security tests: R4-SEC archive hardening, R4-D Multi-Song Album Pack, R4-E Pure-Stdlib PNG Overlay."""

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
import zlib

from aux_app import VERSION
from aux_app.auth import hash_pin
from aux_app.config import load_config
from aux_app.server import create_server
from aux_app.vault import (
    build_astra_gradient_png,
    extract_cue_ogg_from_archive,
    sanitize_1280x720_png,
)


def make_tone_wav(duration_secs: float = 0.4, freq_hz: float = 440.0, sample_rate: int = 22050) -> bytes:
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


def make_1280x720_png(*, extra_text_chunk: bool = False) -> bytes:
    """Create a fast valid 1280x720 PNG (solid purple RGB) in pure Python stdlib with optional tEXt ancillary chunk."""
    def chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    row = b"\x00" + (b"\x1c\x16\x30" * 1280)
    raw = row * 720
    ihdr = struct.pack(">IIBBBBB", 1280, 720, 8, 2, 0, 0, 0)
    idat = zlib.compress(raw, level=1)
    parts = [b"\x89PNG\r\n\x1a\n", chunk(b"IHDR", ihdr)]
    if extra_text_chunk:
        parts.append(chunk(b"tEXt", b"Software\x00SecretLeakerTool"))
    parts.append(chunk(b"IDAT", idat))
    parts.append(chunk(b"IEND", b""))
    return b"".join(parts)


class Round4FeaturesTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.media_dir = root / "media"
        self.static_dir = root / "static"
        self.static_dir.mkdir(parents=True)
        (self.static_dir / "index.html").write_text("<html><body>AUX R4 Test</body></html>", encoding="utf-8")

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

    # --- 1. Version 2.4.0 & R4-SEC Duplicate ZIP + Bounded Stream Read ---
    def test_01_health_reports_version_2_4_0(self) -> None:
        code, _, raw = self._req("GET", "/api/health")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw)["version"], VERSION)

    def test_02_r4sec_duplicate_zip_entry_rejected_400(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("assets/minecraft/sounds.json", json.dumps({"music_disc.cat": {"sounds": [{"name": "records/a"}]}}))
            zf.writestr("assets/minecraft/sounds/records/a.ogg", b"OggSvalid1")
            zf.writestr("assets/minecraft/sounds/records/a.ogg", b"OggSduplicate2")
        rc, data, _, err = extract_cue_ogg_from_archive(buf.getvalue(), fmt="java", cue_key="music_disc.cat")
        self.assertEqual(rc, 400)
        self.assertIsNone(data)
        self.assertIn("Duplicate", err)

    def test_03_r4sec_bounded_stream_read_exact_cap_and_cap_plus_one(self) -> None:
        sounds_bytes = json.dumps({"music_disc.cat": {"sounds": [{"name": "records/a"}]}}).encode("utf-8")
        cap = 4096
        ogg_exact_len = cap - len(sounds_bytes)

        # Exact cap -> 200 OK
        buf_ok = io.BytesIO()
        with zipfile.ZipFile(buf_ok, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("assets/minecraft/sounds.json", sounds_bytes)
            zf.writestr("assets/minecraft/sounds/records/a.ogg", b"OggS" + b"\x00" * (ogg_exact_len - 4))
        rc_ok, out_ok, _, _ = extract_cue_ogg_from_archive(
            buf_ok.getvalue(), fmt="java", cue_key="music_disc.cat", max_uncompressed_bytes=cap
        )
        self.assertEqual(rc_ok, 200)
        self.assertEqual(len(out_ok), ogg_exact_len)

        # Cap + 1 -> 413 rejected
        buf_over = io.BytesIO()
        with zipfile.ZipFile(buf_over, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("assets/minecraft/sounds.json", sounds_bytes)
            zf.writestr("assets/minecraft/sounds/records/a.ogg", b"OggS" + b"\x00" * (ogg_exact_len - 3))
        rc_over, out_over, _, _ = extract_cue_ogg_from_archive(
            buf_over.getvalue(), fmt="java", cue_key="music_disc.cat", max_uncompressed_bytes=cap
        )
        self.assertEqual(rc_over, 413)
        self.assertIsNone(out_over)

    # --- 2. R4-D Multi-Song Minecraft Album Pack Builder ---
    def test_04_r4d_album_pack_java_and_bedrock_valid_and_deterministic(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}

        id1, d1 = self.app.vault.create_item_dir()
        (d1 / "track.wav").write_bytes(make_tone_wav(0.35, 440.0))
        self.app.vault.register_item(item_id=id1, kind="vocal_song", title="Warden\r\nEscape", formats=["wav"])

        id2, d2 = self.app.vault.create_item_dir()
        (d2 / "track.wav").write_bytes(make_tone_wav(0.35, 587.0))
        self.app.vault.register_item(item_id=id2, kind="instrumental_beat", title="Nether Boss \u2014 Mix", formats=["wav"])

        qs = f"tracks={id1}:cat,{id2}:pigstep&title=Season%201%20OST"

        # Java Album .zip
        cj, hj, raw_j = self._req("GET", f"/api/aux/vault/album-pack.zip?{qs}", headers=hdrs)
        self.assertEqual(cj, 200)
        self.assertEqual(hj.get("Content-Type"), "application/zip")
        with zipfile.ZipFile(io.BytesIO(raw_j), "r") as zf:
            names = zf.namelist()
            self.assertIn("pack.mcmeta", names)
            self.assertIn("pack.png", names)
            self.assertIn("assets/minecraft/sounds.json", names)
            self.assertIn("assets/minecraft/lang/en_us.json", names)
            mcmeta = json.loads(zf.read("pack.mcmeta"))
            self.assertEqual(mcmeta["pack"]["supported_formats"], {"min_inclusive": 34, "max_inclusive": 64})
            sounds = json.loads(zf.read("assets/minecraft/sounds.json"))
            self.assertIn("music_disc.cat", sounds)
            self.assertIn("music_disc.pigstep", sounds)
            lang = json.loads(zf.read("assets/minecraft/lang/en_us.json"))
            self.assertIn("item.minecraft.music_disc_cat.desc", lang)
            self.assertIn("item.minecraft.music_disc_pigstep.desc", lang)
            self.assertNotIn("\n", lang["item.minecraft.music_disc_cat.desc"])
            self.assertNotIn("\u2014", lang["item.minecraft.music_disc_pigstep.desc"])

        # Bedrock Album .mcpack (deterministic uuid.uuid5 regardless of track query order)
        cb1, hb1, raw_b1 = self._req("GET", f"/api/aux/vault/album-pack.mcpack?{qs}", headers=hdrs)
        cb2, _, raw_b2 = self._req("GET", f"/api/aux/vault/album-pack.mcpack?tracks={id2}:pigstep,{id1}:cat", headers=hdrs)
        self.assertEqual(cb1, 200)
        self.assertEqual(cb2, 200)
        self.assertIn(".mcpack", hb1.get("Content-Disposition", ""))
        self.assertEqual(hb1.get("X-Content-Type-Options"), "nosniff")
        with zipfile.ZipFile(io.BytesIO(raw_b1), "r") as z1, zipfile.ZipFile(io.BytesIO(raw_b2), "r") as z2:
            m1 = json.loads(z1.read("manifest.json"))
            m2 = json.loads(z2.read("manifest.json"))
            self.assertEqual(m1["format_version"], 2)
            self.assertEqual(m1["header"]["uuid"], m2["header"]["uuid"])
            self.assertNotEqual(m1["header"]["uuid"], m1["modules"][0]["uuid"])
            sdefs = json.loads(z1.read("sounds/sound_definitions.json"))["sound_definitions"]
            self.assertEqual(sdefs["record.cat"]["category"], "record")
            self.assertEqual(sdefs["record.pigstep"]["category"], "record")
            self.assertTrue(sdefs["record.cat"]["sounds"][0]["stream"])
            self.assertFalse(sdefs["record.cat"]["sounds"][0]["name"].endswith(".ogg"))
            lang_txt = z1.read("texts/en_US.lang").decode("utf-8")
            self.assertEqual(len(lang_txt.splitlines()), 2)
            icon = z1.read("pack_icon.png")
            self.assertTrue(icon.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(struct.unpack(">II", icon[16:24]), (256, 256))

    def test_05_r4d_album_pack_rejects_duplicate_slot_single_track_and_unknown_slot(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        id1, d1 = self.app.vault.create_item_dir()
        (d1 / "track.wav").write_bytes(make_tone_wav(0.25))
        self.app.vault.register_item(item_id=id1, kind="vocal_song", title="One", formats=["wav"])

        id2, d2 = self.app.vault.create_item_dir()
        (d2 / "track.wav").write_bytes(make_tone_wav(0.25))
        self.app.vault.register_item(item_id=id2, kind="vocal_song", title="Two", formats=["wav"])

        # Duplicate disc slot -> 400
        c_dup, _, r_dup = self._req("GET", f"/api/aux/vault/album-pack.zip?tracks={id1}:cat,{id2}:cat", headers=hdrs)
        self.assertEqual(c_dup, 400)
        self.assertEqual(json.loads(r_dup)["error"], "duplicate_disc_slot")

        # Only 1 track -> 400
        c_one, _, _ = self._req("GET", f"/api/aux/vault/album-pack.mcpack?tracks={id1}:cat", headers=hdrs)
        self.assertEqual(c_one, 400)

        # Unknown slot -> 400
        c_unk, _, _ = self._req("GET", f"/api/aux/vault/album-pack.zip?tracks={id1}:cat,{id2}:laser", headers=hdrs)
        self.assertEqual(c_unk, 400)

    # --- 3. R4-E Canvas-2D Thumbnail Text-Overlay & Pure-Stdlib PNG Sanitizer ---
    def test_06_r4e_overlay_thumb_sanitizes_ancillary_chunks_and_inherits_expires_at(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}

        t_created = int(time.time()) - 4 * 86400
        exp_ts = t_created + 864000
        cover_id, cover_dir = self.app.vault.create_item_dir()
        orig_png = make_1280x720_png(extra_text_chunk=False)
        (cover_dir / "thumb.png").write_bytes(orig_png)
        self.app.vault.register_item(
            item_id=cover_id,
            kind="thumbnail",
            title="Cave Cover",
            formats=["png"],
            created_at=t_created,
            expires_at=exp_ts,
        )

        # Upload 1280x720 PNG containing a tEXt ancillary chunk -> must be stripped!
        stamped_png = make_1280x720_png(extra_text_chunk=True)
        self.assertIn(b"SecretLeakerTool", stamped_png)
        b64 = "data:image/png;base64," + base64.b64encode(stamped_png).decode("ascii")

        code, _, raw = self._req(
            "POST",
            f"/api/aux/vault/{cover_id}/overlay-thumb",
            {"png_base64": b64, "overlay_text": "HALF A HEART LEFT!", "title": "Warden Stamped Cover"},
            headers=hdrs,
        )
        self.assertEqual(code, 201, f"Overlay failed: {raw}")
        item = json.loads(raw)["item"]
        self.assertNotEqual(item["id"], cover_id)
        self.assertEqual(item["title"], "Warden Stamped Cover")
        self.assertEqual(item["formats"], ["png"])

        # Inherits exact cover.expires_at (never resets 10-day clock)
        cover_item = self.app.vault.get_item(cover_id)
        self.assertEqual(item["expires_at"], cover_item["expires_at"])

        # Verify saved PNG is valid 1280x720 and has ZERO tEXt ancillary chunk
        saved_png = (self.media_dir / item["id"] / "thumb.png").read_bytes()
        self.assertTrue(saved_png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(struct.unpack(">II", saved_png[16:24]), (1280, 720))
        self.assertNotIn(b"tEXt", saved_png)
        self.assertNotIn(b"SecretLeakerTool", saved_png)
        # Original cover untouched
        self.assertEqual((cover_dir / "thumb.png").read_bytes(), orig_png)

    def test_07_r4e_overlay_thumb_rejects_bad_dims_bad_crc_unsafe_text_and_oversize(self) -> None:
        sid = self._unlock()
        hdrs = {"X-Aux-Session": sid}
        cover_id, cover_dir = self.app.vault.create_item_dir()
        (cover_dir / "thumb.png").write_bytes(make_1280x720_png())
        self.app.vault.register_item(item_id=cover_id, kind="thumbnail", title="Cover", formats=["png"])

        # Wrong dimensions (256x256 instead of 1280x720) -> 400
        wrong_dim = base64.b64encode(build_astra_gradient_png(256, 256)).decode("ascii")
        c_dim, _, _ = self._req(
            "POST",
            f"/api/aux/vault/{cover_id}/overlay-thumb",
            {"png_base64": wrong_dim, "overlay_text": "COOL TITLE"},
            headers=hdrs,
        )
        self.assertEqual(c_dim, 400)

        # Bad CRC -> 400
        corrupt = bytearray(make_1280x720_png())
        corrupt[20] ^= 0xFF
        sc_crc, _, _ = sanitize_1280x720_png(bytes(corrupt))
        self.assertEqual(sc_crc, 400)

        # Unsafe overlay text -> 400 blocked
        good_b64 = base64.b64encode(make_1280x720_png()).decode("ascii")
        c_bad, _, r_bad = self._req(
            "POST",
            f"/api/aux/vault/{cover_id}/overlay-thumb",
            {"png_base64": good_b64, "overlay_text": "fucking awesome"},
            headers=hdrs,
        )
        self.assertEqual(c_bad, 400)
        self.assertTrue(json.loads(r_bad)["blocked"])

        # Oversize (> 4 MiB decoded) -> 413
        sc_big, _, _ = sanitize_1280x720_png(b"\x89PNG\r\n\x1a\n" + b"\x00" * (4 * 1024 * 1024 + 10))
        self.assertEqual(sc_big, 413)


if __name__ == "__main__":
    unittest.main()
