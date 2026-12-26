"""Round 32 hermetic tests: Direct YouTube OAuth 2.0 (PKCE S256) and Resumable 8 MiB Video Upload."""

from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import secrets
import stat
import tempfile
import threading
import time
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlsplit
import zipfile

from aux_app import VERSION
from aux_app.auth import hash_pin
from aux_app.config import load_config
from aux_app.server import create_server
from aux_app.vault import FILENAME_BY_FORMAT, build_astra_gradient_png
import aux_app.youtube_publish as ytpub_mod
from aux_app.youtube_publish import compute_pkce_s256_challenge


class Round32YouTubeOAuthTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.media_dir = self.root / "media"
        self.static_dir = self.root / "static"
        self.static_dir.mkdir(parents=True, exist_ok=True)
        (self.static_dir / "index.html").write_text("<!doctype html><title>AUX R32</title>", encoding="utf-8")

        self.pin_file = self.root / "pin.json"
        self.pin_file.write_text(json.dumps(hash_pin("3232", iterations=10000)), encoding="utf-8")
        self.env_file = self.root / "empty.env"
        self.env_file.write_text("", encoding="utf-8")
        self.oauth_file = self.root / "youtube_oauth.json"
        self.tokens_file = self.root / "youtube_tokens.json"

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
                "AUX_YOUTUBE_OAUTH_FILE": str(self.oauth_file),
                "AUX_YOUTUBE_TOKENS_FILE": str(self.tokens_file),
                "AUX_YOUTUBE_REDIRECT_URI": "https://aux.example.test/api/aux/youtube/oauth/callback",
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
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15.0)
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
            {"pin": "3232", "nonce": ch["nonce"], "csrf_token": ch["csrf_token"]},
        )
        self.assertEqual(st, 200)
        d = json.loads(raw.decode("utf-8"))
        return str(d["session_id"]), str(d["csrf_token"])

    def _write_oauth_cfg(self, *, allow_public: object = False) -> tuple[str, str]:
        cid = f"cid-{secrets.token_hex(8)}.apps.googleusercontent.com"
        csec = f"csec-{secrets.token_hex(12)}"
        self.oauth_file.write_text(
            json.dumps({"client_id": cid, "client_secret": csec, "allow_public": allow_public}),
            encoding="utf-8",
        )
        os.chmod(self.oauth_file, 0o600)
        return cid, csec

    def _seed_video_and_cover(self, video_size: int = 102400) -> tuple[str, str]:
        vid, vdir = self.app.vault.create_item_dir()
        mp4_path = vdir / FILENAME_BY_FORMAT["mp4"]
        # Valid ftyp header + deterministic pattern payload
        payload = (b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + (b"V" * (video_size - 24)))
        mp4_path.write_bytes(payload)
        self.app.vault.register_item(
            item_id=vid,
            kind="video",
            title="Test Upload Video",
            duration_secs=12.0,
            formats=["mp4"],
        )

        cid, cdir = self.app.vault.create_item_dir()
        (cdir / FILENAME_BY_FORMAT["png"]).write_bytes(build_astra_gradient_png(320, 180))
        self.app.vault.register_item(
            item_id=cid,
            kind="thumbnail",
            title="Test Cover",
            duration_secs=0.0,
            formats=["png"],
        )
        return vid, cid

    def test_01_unauth_401_csrf_403_callback_before_auth_and_unconfigured_calm(self) -> None:
        st_h, _, raw_h = self._http("GET", "/api/health")
        self.assertEqual(st_h, 200)
        self.assertEqual(json.loads(raw_h)["version"], VERSION)

        # Private routes require auth (401 0-byte body)
        for method, path, body in (
            ("GET", "/api/aux/youtube/oauth/status", None),
            ("POST", "/api/aux/youtube/oauth/start", {}),
            ("POST", "/api/aux/youtube/oauth/disconnect", {}),
            ("POST", "/api/aux/youtube/upload", {"title": "Hi"}),
        ):
            st, _, raw = self._http(method, path, body=body)
            self.assertEqual(st, 401, f"{method} {path} expected 401, got {st}")
            self.assertEqual(len(raw), 0)

        # Callback handled BEFORE _require_auth() -> 302 session_expired (never blank 0-byte 401!)
        st_cb, hdrs_cb, raw_cb = self._http("GET", "/api/aux/youtube/oauth/callback?state=xyz&code=123")
        self.assertEqual(st_cb, 302)
        self.assertEqual(hdrs_cb.get("location"), "/?tab=youtube&yt_oauth=session_expired")
        self.assertEqual(len(raw_cb), 0)

        sid, csrf = self._unlock()
        # Missing CSRF on mutating routes -> 403
        for path, body in (
            ("/api/aux/youtube/oauth/start", {}),
            ("/api/aux/youtube/oauth/disconnect", {}),
            ("/api/aux/youtube/upload", {"title": "Hi"}),
        ):
            st_c, _, _ = self._http("POST", path, body=body, headers={"Cookie": f"aux_session={sid}"})
            self.assertEqual(st_c, 403)

        # Unconfigured state is calm
        st_s, _, raw_s = self._http("GET", "/api/aux/youtube/oauth/status", headers={"Cookie": f"aux_session={sid}"})
        self.assertEqual(st_s, 200)
        sd = json.loads(raw_s)
        self.assertFalse(sd["configured"])
        self.assertFalse(sd["connected"])
        self.assertFalse(sd["allow_public"])
        self.assertIsNone(sd["channel_title"])
        self.assertIsNone(sd["last_upload"])

        st_start, _, raw_start = self._http(
            "POST",
            "/api/aux/youtube/oauth/start",
            {},
            headers={"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf},
        )
        self.assertEqual(st_start, 409)
        self.assertEqual(json.loads(raw_start)["error"], "youtube_not_configured")

    def test_02_pkce_s256_state_replay_cross_session_denied_and_token_isolation(self) -> None:
        cid, csec = self._write_oauth_cfg(allow_public=False)
        sid1, csrf1 = self._unlock()
        sid2, _csrf2 = self._unlock()
        auth1 = {"Cookie": f"aux_session={sid1}", "X-CSRF-Token": csrf1}

        # 1. Start OAuth -> verify PKCE S256 math & pinned params
        st_st, _, raw_st = self._http("POST", "/api/aux/youtube/oauth/start", {}, headers=auth1)
        self.assertEqual(st_st, 200)
        auth_url = json.loads(raw_st)["auth_url"]
        parsed = urlsplit(auth_url)
        self.assertEqual(parsed.scheme, "https")
        self.assertEqual(parsed.hostname, "accounts.google.com")
        self.assertEqual(parsed.path, "/o/oauth2/v2/auth")
        q = parse_qs(parsed.query)
        self.assertEqual(q["client_id"][0], cid)
        self.assertEqual(q["scope"][0], "https://www.googleapis.com/auth/youtube.upload")
        self.assertEqual(q["access_type"][0], "offline")
        self.assertEqual(q["prompt"][0], "consent")
        self.assertEqual(q["code_challenge_method"][0], "S256")
        self.assertEqual(q["redirect_uri"][0], "https://aux.example.test/api/aux/youtube/oauth/callback")

        state1 = q["state"][0]
        stored = self.app.youtube_pub._pending_states[state1]
        self.assertEqual(q["code_challenge"][0], compute_pkce_s256_challenge(stored["code_verifier"]))

        # 2. Cross-session attack rejected with error_state (and state atomically consumed!)
        st_x, hdrs_x, _ = self._http(
            "GET",
            f"/api/aux/youtube/oauth/callback?state={state1}&code=authcode",
            headers={"Cookie": f"aux_session={sid2}"},
        )
        self.assertEqual(st_x, 302)
        self.assertEqual(hdrs_x.get("location"), "/?tab=youtube&yt_oauth=error_state")
        self.assertNotIn(state1, self.app.youtube_pub._pending_states)

        # 3. Google error param -> error_denied (zero raw error_description reflection!)
        _, _, raw_st2 = self._http("POST", "/api/aux/youtube/oauth/start", {}, headers=auth1)
        state2 = parse_qs(urlsplit(json.loads(raw_st2)["auth_url"]).query)["state"][0]
        st_d, hdrs_d, _ = self._http(
            "GET",
            f"/api/aux/youtube/oauth/callback?state={state2}&error=access_denied&error_description=RAW_LEAK",
            headers={"Cookie": f"aux_session={sid1}"},
        )
        self.assertEqual(st_d, 302)
        self.assertEqual(hdrs_d.get("location"), "/?tab=youtube&yt_oauth=error_denied")
        self.assertNotIn("RAW_LEAK", hdrs_d.get("location", ""))

        # 4. Happy-path exchange with injected mock transport (verifying code_verifier & zero channels.list call!)
        access_tok = f"ya29-{secrets.token_hex(12)}"
        refresh_tok = f"1//rt-{secrets.token_hex(12)}"
        exchange_calls: list[tuple[str, str, str]] = []

        def _mock_exchange(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
            body_txt = (body or b"").decode("utf-8", errors="replace")
            exchange_calls.append((method, url, body_txt))
            return 200, {"content-type": "application/json"}, json.dumps(
                {"access_token": access_tok, "refresh_token": refresh_tok, "expires_in": 3600}
            ).encode("utf-8")

        self.app.youtube_pub._transport = _mock_exchange
        _, _, raw_st3 = self._http("POST", "/api/aux/youtube/oauth/start", {}, headers=auth1)
        state3 = parse_qs(urlsplit(json.loads(raw_st3)["auth_url"]).query)["state"][0]
        expected_verifier = self.app.youtube_pub._pending_states[state3]["code_verifier"]

        st_ok, hdrs_ok, _ = self._http(
            "GET",
            f"/api/aux/youtube/oauth/callback?state={state3}&code=good_code_123",
            headers={"Cookie": f"aux_session={sid1}"},
        )
        self.assertEqual(st_ok, 302)
        self.assertEqual(hdrs_ok.get("location"), "/?tab=youtube&yt_oauth=connected")
        self.assertEqual(len(exchange_calls), 1)
        self.assertEqual(exchange_calls[0][1], "https://oauth2.googleapis.com/token")
        self.assertIn(f"code_verifier={expected_verifier}", exchange_calls[0][2])

        # Replay of state3 MUST fail with error_state
        st_rep, hdrs_rep, _ = self._http(
            "GET",
            f"/api/aux/youtube/oauth/callback?state={state3}&code=good_code_123",
            headers={"Cookie": f"aux_session={sid1}"},
        )
        self.assertEqual(st_rep, 302)
        self.assertEqual(hdrs_rep.get("location"), "/?tab=youtube&yt_oauth=error_state")

        # Token file exists with 0600 permissions; status NEVER leaks tokens or client_secret; Takeout excludes tokens!
        mode = stat.S_IMODE(os.lstat(str(self.tokens_file)).st_mode)
        self.assertEqual(mode, 0o600)
        st_stat, _, raw_stat = self._http("GET", "/api/aux/youtube/oauth/status", headers={"Cookie": f"aux_session={sid1}"})
        self.assertEqual(st_stat, 200)
        stat_txt = raw_stat.decode("utf-8")
        self.assertTrue(json.loads(stat_txt)["connected"])
        for secret in (access_tok, refresh_tok, csec):
            self.assertNotIn(secret, stat_txt)

        # Takeout export does NOT contain tokens or youtube_tokens.json
        st_tk, _, raw_tk = self._http("POST", "/api/aux/takeout", {}, headers=auth1)
        self.assertEqual(st_tk, 200)
        with zipfile.ZipFile(self.root / "tk.zip", "w") as _:
            pass
        (self.root / "tk.zip").write_bytes(raw_tk)
        with zipfile.ZipFile(self.root / "tk.zip", "r") as zf:
            names = zf.namelist()
            self.assertFalse(any("youtube_tokens" in n or "youtube_oauth" in n for n in names))
            for n in names:
                blob = zf.read(n)
                self.assertNotIn(access_tok.encode("utf-8"), blob)
                self.assertNotIn(refresh_tok.encode("utf-8"), blob)
                self.assertNotIn(csec.encode("utf-8"), blob)

    def test_03_ssrf_location_reject_and_3xx_redirect_block(self) -> None:
        self._write_oauth_cfg(allow_public=False)
        sid, csrf = self._unlock()
        auth_h = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}
        vid, _ = self._seed_video_and_cover(video_size=2048)

        # Pre-seed valid token
        self.tokens_file.write_text(
            json.dumps({"access_token": "tok_ok", "refresh_token": "rt_ok", "expires_at": int(time.time()) + 3600}),
            encoding="utf-8",
        )
        os.chmod(self.tokens_file, 0o600)

        bad_locations = (
            "http://www.googleapis.com/upload/youtube/v3/videos?upload_id=1",
            "https://evil.example/upload/youtube/v3/videos?upload_id=1",
            "https://www.googleapis.com:8443/upload/youtube/v3/videos?upload_id=1",
            "https://attacker:pw@www.googleapis.com/upload/youtube/v3/videos?upload_id=1",
            "https://www.googleapis.com/drive/v3/files",
            "https://www.googleapis.com/upload/youtube/v3/../../etc/passwd",
            "https://www.googleapis.com/upload/youtube/v3/%2e%2e/other",
            "https://www.googleapis.com/upload/youtube/v3/%252e%252e/other",
            "https://www.googleapis.com/upload/youtube/v3/%5cother",
            "https://www.googleapis.com/upload/youtube/v3/foo\\bar",
        )
        for bad_loc in bad_locations:
            called_urls: list[str] = []

            def _mock_bad_loc(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
                called_urls.append(url)
                return 200, {"location": bad_loc}, b""

            self.app.youtube_pub._transport = _mock_bad_loc
            st, _, raw = self._http(
                "POST",
                "/api/aux/youtube/upload",
                {"video_vault_id": vid, "title": "SSRF Guard Test", "privacy_status": "private"},
                headers=auth_h,
            )
            self.assertEqual(st, 502, f"Expected 502 for bad Location {bad_loc}, got {st}")
            self.assertEqual(json.loads(raw)["error"], "invalid_upload_location")
            # Must ONLY have called upload_init, NEVER bad_loc!
            self.assertEqual(len(called_urls), 1)
            self.assertNotIn(bad_loc, called_urls)

        # 302 redirect on upload init is blocked cleanly
        def _mock_302(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
            return 302, {"location": "https://evil.example/steal"}, b""

        self.app.youtube_pub._transport = _mock_302
        st_r, _, raw_r = self._http(
            "POST",
            "/api/aux/youtube/upload",
            {"video_vault_id": vid, "title": "Redirect Guard", "privacy_status": "private"},
            headers=auth_h,
        )
        self.assertEqual(st_r, 502)
        self.assertEqual(json.loads(raw_r)["error"], "redirect_blocked")

    def test_04_resumable_chunk_308_refresh_thumb_403_privacy_gate_busy_and_disconnect(self) -> None:
        # Truthy string "true" MUST NOT unlock public uploads (strict `is True`!)
        self._write_oauth_cfg(allow_public="true")
        sid, csrf = self._unlock()
        auth_h = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}
        vid, cid = self._seed_video_and_cover(video_size=102400)

        # Seed expired access token to exercise automatic refresh_token flow
        self.tokens_file.write_text(
            json.dumps({"access_token": "stale_tok", "refresh_token": "rt_valid", "expires_at": int(time.time()) - 10}),
            encoding="utf-8",
        )
        os.chmod(self.tokens_file, 0o600)

        # Public blocked 403 when allow_public is string "true"
        st_pub_bad, _, raw_pub_bad = self._http(
            "POST",
            "/api/aux/youtube/upload",
            {"video_vault_id": vid, "title": "Public Blocked", "privacy_status": "public"},
            headers=auth_h,
        )
        self.assertEqual(st_pub_bad, 403)
        self.assertEqual(json.loads(raw_pub_bad)["error"], "public_upload_locked")

        # Multi-chunk 308 upload (4 chunks of 32 KiB) + auto refresh + thumbnail 403 graceful fallback
        put_ranges: list[str] = []
        refreshed_called = {"n": 0}
        thumb_status_to_return = {"code": 403}
        upload_session_url = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=sess_abc"

        def _mock_full_upload(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
            if url == "https://oauth2.googleapis.com/token":
                refreshed_called["n"] += 1
                return 200, {}, json.dumps({"access_token": "fresh_tok_999", "expires_in": 3600}).encode("utf-8")
            if url.startswith("https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part="):
                self.assertEqual(headers.get("Authorization"), "Bearer fresh_tok_999")
                return 200, {"location": upload_session_url}, b""
            if url == upload_session_url and method == "PUT":
                cr = headers.get("Content-Range", "")
                put_ranges.append(cr)
                # Parse end/total
                rng_part, total_str = cr.replace("bytes ", "").split("/")
                _, end_str = rng_part.split("-")
                if int(end_str) + 1 < int(total_str):
                    return 308, {"range": f"bytes=0-{end_str}"}, b""
                return 200, {}, json.dumps(
                    {"id": "dQw4w9WgXcQ", "snippet": {"channelTitle": "Creator Plays"}}
                ).encode("utf-8")
            if url.startswith("https://www.googleapis.com/upload/youtube/v3/thumbnails/set"):
                return thumb_status_to_return["code"], {}, b"{}"
            if url == "https://oauth2.googleapis.com/revoke":
                return 200, {}, b""
            raise AssertionError(f"Unexpected URL: {method} {url}")

        self.app.youtube_pub._transport = _mock_full_upload
        with mock.patch.object(ytpub_mod, "UPLOAD_CHUNK_BYTES", 32768):
            st_u, _, raw_u = self._http(
                "POST",
                "/api/aux/youtube/upload",
                {
                    "video_vault_id": vid,
                    "cover_vault_id": cid,
                    "title": "My Warden Escape!",
                    "description": "00:00 Intro\n00:10 Escape",
                    "privacy_status": "private",
                },
                headers=auth_h,
            )
        self.assertEqual(st_u, 200, f"upload failed: {raw_u!r}")
        ud = json.loads(raw_u)
        self.assertEqual(refreshed_called["n"], 1)
        self.assertEqual(len(put_ranges), 4)
        self.assertEqual(ud["video_id"], "dQw4w9WgXcQ")
        self.assertEqual(ud["privacy_status"], "private")
        self.assertEqual(ud["channel_title"], "Creator Plays")
        self.assertFalse(ud["thumbnail_attached"])
        self.assertIn("verification", ud["thumbnail_note"].lower())

        # Status reflects channel_title & last_upload (still zero secrets!)
        st_s, _, raw_s = self._http("GET", "/api/aux/youtube/oauth/status", headers={"Cookie": f"aux_session={sid}"})
        sd = json.loads(raw_s)
        self.assertEqual(st_s, 200)
        self.assertEqual(sd["channel_title"], "Creator Plays")
        self.assertEqual(sd["last_upload"]["video_id"], "dQw4w9WgXcQ")
        self.assertNotIn("fresh_tok_999", raw_s.decode("utf-8"))

        # Strict boolean allow_public=True unlocks public upload + thumbnail 200 attaches!
        self._write_oauth_cfg(allow_public=True)
        thumb_status_to_return["code"] = 200
        with mock.patch.object(ytpub_mod, "UPLOAD_CHUNK_BYTES", 65536):
            st_pub, _, raw_pub = self._http(
                "POST",
                "/api/aux/youtube/upload",
                {"video_vault_id": vid, "cover_vault_id": cid, "title": "Public Release", "privacy_status": "public"},
                headers=auth_h,
            )
        self.assertEqual(st_pub, 200)
        pub_d = json.loads(raw_pub)
        self.assertEqual(pub_d["privacy_status"], "public")
        self.assertTrue(pub_d["thumbnail_attached"])

        # Single-flight Semaphore(1) -> 429 upload_busy
        self.assertTrue(self.app.youtube_pub._upload_sem.acquire(blocking=False))
        try:
            st_busy, _, raw_busy = self._http(
                "POST",
                "/api/aux/youtube/upload",
                {"video_vault_id": vid, "title": "Busy Test", "privacy_status": "private"},
                headers=auth_h,
            )
            self.assertEqual(st_busy, 429)
            self.assertEqual(json.loads(raw_busy)["error"], "upload_busy")
        finally:
            self.app.youtube_pub._upload_sem.release()

        # Disconnect revokes & unlinks youtube_tokens.json
        st_disc, _, raw_disc = self._http("POST", "/api/aux/youtube/oauth/disconnect", {}, headers=auth_h)
        self.assertEqual(st_disc, 200)
        dd = json.loads(raw_disc)
        self.assertFalse(dd["connected"])
        self.assertTrue(dd["revoked"])
        self.assertFalse(self.tokens_file.exists())


if __name__ == "__main__":
    unittest.main()
