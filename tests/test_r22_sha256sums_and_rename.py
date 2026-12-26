"""Round 22 tests: R22-B Takeout SHA256SUMS.txt + Verifier & R22-C Hardened Vault Title Rename."""

from __future__ import annotations

import hashlib
import io
import json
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


def make_png(width: int = 64, height: int = 64) -> bytes:
    def chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    row = b"\x00" + (b"\x22\x44\x88" * width)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(row * height, level=1)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def make_legacy_zip_no_shasums() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("MANIFEST.txt", "CREATOR AUX TAKEOUT\n")
        zf.writestr("vault/index.json", json.dumps({"items": []}))
        zf.writestr("youtube/projects.json", json.dumps({"projects": []}))
        zf.writestr("world/coords-active.json", json.dumps({"entries": []}))
        zf.writestr("world/coords-archived.json", json.dumps({"archived_entries": []}))
        zf.writestr("badges/milestones.json", json.dumps({"earned_count": 0, "total_count": 8, "milestones": []}))
    return buf.getvalue()


class Round22Sha256AndRenameTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.media_dir = self.root / "media"
        self.static_dir = self.root / "static"
        self.static_dir.mkdir(parents=True)
        (self.static_dir / "index.html").write_text("<html><body>AUX R22 Test</body></html>", encoding="utf-8")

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

    def _req(self, method: str, path: str, body: dict | bytes | None = None, headers: dict | None = None):
        hdrs = dict(headers or {})
        data = None
        if isinstance(body, bytes):
            data = body
        elif body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(f"{self.base_url}{path}", data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=25.0) as resp:
                return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()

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

    def test_01_r22c_patch_and_delete_require_auth_and_csrf(self) -> None:
        ch, _, rh = self._req("GET", "/api/health")
        self.assertEqual(ch, 200)
        self.assertEqual(json.loads(rh)["version"], VERSION)

        iid, idir = self.app.vault.create_item_dir()
        (idir / "track.mp3").write_bytes(b"ID3" + b"\xaa" * 64)
        self.app.vault.register_item(item_id=iid, kind="vocal_song", title="Original", formats=["mp3"])

        # Unauth -> 401 0-byte body
        for m, b in (("PATCH", {"title": "New"}), ("DELETE", None)):
            c, _, raw = self._req(m, f"/api/aux/vault/{iid}", b)
            self.assertEqual(c, 401)
            self.assertEqual(raw, b"")

        sid, _ = self._unlock()
        # Cookie-only without CSRF -> 403
        cp, _, rp = self._req("PATCH", f"/api/aux/vault/{iid}", {"title": "New"}, headers={"Cookie": f"aux_session={sid}"})
        self.assertEqual(cp, 403)
        self.assertEqual(json.loads(rp)["error"], "csrf_required")

        cd, _, rd = self._req("DELETE", f"/api/aux/vault/{iid}", headers={"Cookie": f"aux_session={sid}"})
        self.assertEqual(cd, 403)
        self.assertEqual(json.loads(rd)["error"], "csrf_required")

        # Wrong CSRF -> 403
        cp2, _, rp2 = self._req(
            "PATCH",
            f"/api/aux/vault/{iid}",
            {"title": "New"},
            headers={"Cookie": f"aux_session={sid}", "X-CSRF-Token": "wrong"},
        )
        self.assertEqual(cp2, 403)
        self.assertEqual(json.loads(rp2)["error"], "invalid_csrf")

    def test_02_r22c_rename_gaming_titles_scrubbing_bounds_and_toctou(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}

        iid, idir = self.app.vault.create_item_dir()
        (idir / "track.mp3").write_bytes(b"ID3" + b"\xaa" * 64)
        self.app.vault.register_item(item_id=iid, kind="vocal_song", title="Generic Prompt Stem", formats=["mp3"])

        # Innocent gaming titles with stop/op/restart MUST succeed (check_minecraft_cmd=False)!
        for good_title in ("Never Stop Mining", "Co-op Boss Theme", "Restart the Nether"):
            c, _, raw = self._req("PATCH", f"/api/aux/vault/{iid}", {"title": good_title}, headers=hdrs)
            self.assertEqual(c, 200, f"Title {good_title!r} unexpectedly rejected: {raw}")
            self.assertEqual(json.loads(raw)["item"]["title"], good_title)

        # Smart dashes & control chars normalized cleanly; rel_dir untouched on disk!
        c_sc, _, r_sc = self._req(
            "PATCH",
            f"/api/aux/vault/{iid}",
            {"title": "Deep\u2014Dark\r\nTheme\u20131\x07"},
            headers=hdrs,
        )
        self.assertEqual(c_sc, 200)
        self.assertEqual(json.loads(r_sc)["item"]["title"], "Deep-Dark Theme-1")
        self.assertTrue((idir / "track.mp3").is_file())

        # Over 80 chars or empty/control-only rejected (400)
        c_long, _, r_long = self._req("PATCH", f"/api/aux/vault/{iid}", {"title": "A" * 81}, headers=hdrs)
        self.assertEqual(c_long, 400)
        self.assertEqual(json.loads(r_long)["error"], "invalid_title")

        c_emp, _, _ = self._req("PATCH", f"/api/aux/vault/{iid}", {"title": "\r\n\t  "}, headers=hdrs)
        self.assertEqual(c_emp, 400)

        # Profanity STILL blocked!
        c_prof, _, r_prof = self._req("PATCH", f"/api/aux/vault/{iid}", {"title": "fucking loud boss"}, headers=hdrs)
        self.assertEqual(c_prof, 400)
        self.assertTrue(json.loads(r_prof)["blocked"])

        # Expired unpinned item -> 409 item_expired; missing item -> 404 not_found
        exp_id, exp_dir = self.app.vault.create_item_dir()
        (exp_dir / "track.mp3").write_bytes(b"ID3" + b"\xbb" * 32)
        self.app.vault.register_item(
            item_id=exp_id,
            kind="vocal_song",
            title="Old Clip",
            formats=["mp3"],
            expires_at=int(time.time()) - 30,
        )
        c_exp, _, r_exp = self._req("PATCH", f"/api/aux/vault/{exp_id}", {"title": "Still Mine"}, headers=hdrs)
        self.assertEqual(c_exp, 409)
        self.assertEqual(json.loads(r_exp)["error"], "item_expired")

        c_nf, _, _ = self._req("PATCH", "/api/aux/vault/item_missing_999", {"title": "Nope"}, headers=hdrs)
        self.assertEqual(c_nf, 404)

    def test_03_r22b_takeout_embeds_sorted_sha256sums_and_verify_passes(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}

        s1, d1 = self.app.vault.create_item_dir()
        (d1 / "track.mp3").write_bytes(b"ID3\x03\x00\x00\x00\x00\x00\x10" + b"\xcc" * 256)
        self.app.vault.register_item(item_id=s1, kind="vocal_song", title="Never Stop Mining", formats=["mp3"])

        t1, td1 = self.app.vault.create_item_dir()
        (td1 / "thumb.png").write_bytes(make_png(64, 64))
        self.app.vault.register_item(item_id=t1, kind="thumbnail", title="Mining Cover", formats=["png"])

        ct, _, zbytes = self._req("POST", "/api/aux/takeout", {}, headers=hdrs)
        self.assertEqual(ct, 200)

        with zipfile.ZipFile(io.BytesIO(zbytes), "r") as zf:
            names = zf.namelist()
            self.assertEqual(names[-1], "SHA256SUMS.txt")
            sums_raw = zf.read("SHA256SUMS.txt").decode("utf-8")
            self.assertNotIn("\r", sums_raw)
            self.assertNotIn("\u2014", sums_raw)
            self.assertNotIn("/var/lib/", sums_raw)
            lines = [ln for ln in sums_raw.split("\n") if ln]
            listed_names = [ln.split("  ", 1)[1] for ln in lines]
            expected_names = sorted(n for n in names if n != "SHA256SUMS.txt")
            self.assertEqual(listed_names, expected_names)
            for ln in lines:
                hx, nm = ln.split("  ", 1)
                self.assertEqual(hx, hashlib.sha256(zf.read(nm)).hexdigest())

        # Verify end-to-end via POST /api/aux/takeout/verify
        vhdrs = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf, "Content-Type": "application/zip"}
        cv, _, rv = self._req("POST", "/api/aux/takeout/verify", zbytes, headers=vhdrs)
        self.assertEqual(cv, 200)
        dv = json.loads(rv)
        self.assertTrue(dv["ok"])
        self.assertEqual(dv["status"], "ok")
        self.assertEqual(dv["checksum_status"], "verified")
        self.assertEqual(dv["checksums_checked"], len(expected_names))
        self.assertEqual(dv["checksums_matched"], len(expected_names))
        self.assertEqual(dv["checksums_mismatched"], 0)
        self.assertEqual(dv["checksums_missing"], 0)
        self.assertEqual(dv["checksums_unlisted"], 0)

    def test_04_r22b_verify_catches_mismatch_missing_unlisted_and_legacy(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}
        vhdrs = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf, "Content-Type": "application/zip"}

        # 1. Legacy R19-R21 backup without SHA256SUMS.txt -> 200 legacy_no_checksums
        c_leg, _, r_leg = self._req("POST", "/api/aux/takeout/verify", make_legacy_zip_no_shasums(), headers=vhdrs)
        self.assertEqual(c_leg, 200)
        d_leg = json.loads(r_leg)
        self.assertTrue(d_leg["ok"])
        self.assertEqual(d_leg["checksum_status"], "legacy_no_checksums")
        self.assertEqual(d_leg["checksums_checked"], 0)

        # Build a fresh real takeout ZIP as template
        ct, _, base_zip = self._req("POST", "/api/aux/takeout", {}, headers=hdrs)
        self.assertEqual(ct, 200)

        def rebuild_zip(transform):
            out = io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(base_zip), "r") as zin, zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zout:
                entries = {zi.filename: zin.read(zi.filename) for zi in zin.infolist()}
                transform(entries)
                for k, v in entries.items():
                    zout.writestr(k, v)
            return out.getvalue()

        # 2. Mismatched SHA-256 digest (even with valid ZIP CRC!) -> 400 checksum_mismatch
        z_bad_hash = rebuild_zip(
            lambda e: e.__setitem__(
                "MANIFEST.txt",
                e["MANIFEST.txt"] + b"tampered\n",
            )
        )
        cm, _, rm = self._req("POST", "/api/aux/takeout/verify", z_bad_hash, headers=vhdrs)
        self.assertEqual(cm, 400)
        dm = json.loads(rm)
        self.assertEqual(dm["error"], "checksum_mismatch")
        self.assertEqual(dm["checksum_status"], "mismatch")
        self.assertEqual(dm["checksums_mismatched"], 1)

        # 3. Missing listed entry -> 400 checksums_missing=1
        z_missing = rebuild_zip(lambda e: e.pop("badges/milestones.json"))
        cms, _, rms = self._req("POST", "/api/aux/takeout/verify", z_missing, headers=vhdrs)
        self.assertEqual(cms, 400)
        dms = json.loads(rms)
        self.assertEqual(dms["checksum_status"], "mismatch")
        self.assertEqual(dms["checksums_missing"], 1)

        # 4. Extra unlisted file -> 400 checksums_unlisted=1, ZERO filename echo!
        z_extra = rebuild_zip(lambda e: e.__setitem__("vault/media/SECRET_SNEAKY_FILE.mp3", b"ID3" + b"\x11" * 32))
        cx, _, rx = self._req("POST", "/api/aux/takeout/verify", z_extra, headers=vhdrs)
        self.assertEqual(cx, 400)
        dx = json.loads(rx)
        self.assertEqual(dx["checksum_status"], "mismatch")
        self.assertEqual(dx["checksums_unlisted"], 1)
        self.assertNotIn("SECRET_SNEAKY_FILE", rx.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
