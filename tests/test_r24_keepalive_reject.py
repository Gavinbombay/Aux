"""Round 24 tests for HTTP/1.1 keep-alive early-reject body desync protection."""
from __future__ import annotations

import http.client
import json
import os
import socket
import tempfile
import threading
import unittest
from pathlib import Path

from aux_app import VERSION
from aux_app.auth import hash_pin
from aux_app.config import load_config
from aux_app.server import MAX_JSON_BODY_BYTES, create_server


class Round24KeepAliveRejectTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir_obj = tempfile.TemporaryDirectory()
        self.root = Path(self.tmpdir_obj.name)
        self.media_dir = self.root / "media"
        self.static_dir = self.root / "static"
        self.static_dir.mkdir(parents=True, exist_ok=True)
        (self.static_dir / "index.html").write_text("<!doctype html><title>AUX R24</title>", encoding="utf-8")

        self.pin_file = self.root / "pin.json"
        self.pin_file.write_text(json.dumps(hash_pin("2468", iterations=10000)), encoding="utf-8")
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
        self.tmpdir_obj.cleanup()

    def _unlock(self) -> tuple[str, str]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5.0)
        try:
            conn.request("GET", "/api/aux/auth/challenge")
            r1 = conn.getresponse()
            ch = json.loads(r1.read().decode("utf-8"))
            payload = json.dumps({"pin": "2468", "nonce": ch["nonce"], "csrf_token": ch["csrf_token"]}).encode("utf-8")
            conn.request(
                "POST",
                "/api/aux/auth/unlock",
                body=payload,
                headers={"Content-Type": "application/json"},
            )
            r2 = conn.getresponse()
            self.assertEqual(r2.status, 200)
            data = json.loads(r2.read().decode("utf-8"))
            return str(data["session_id"]), str(data["csrf_token"])
        finally:
            conn.close()

    def test_01_keepalive_put_csrf_403_closes_cleanly_no_501(self) -> None:
        sid, csrf = self._unlock()

        # 1. Persistent HTTPConnection: PUT with body and missing CSRF -> 403 + Connection: close,
        # immediately followed by DELETE and GET on the same HTTPConnection object (0x 501 errors).
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5.0)
        try:
            body = json.dumps({"note": "Build diamond beacon at spawn"}).encode("utf-8")
            conn.request(
                "PUT",
                "/api/aux/world/next-note",
                body=body,
                headers={
                    "Cookie": f"aux_session={sid}",
                    "Content-Type": "application/json",
                    "Connection": "keep-alive",
                },
            )
            r1 = conn.getresponse()
            b1 = r1.read()
            self.assertEqual(r1.status, 403)
            self.assertEqual(json.loads(b1)["error"], "csrf_required")
            self.assertEqual((r1.getheader("Connection") or "").lower(), "close")
            self.assertTrue(r1.will_close)

            # Next request transparently opens a fresh socket and succeeds cleanly (never 501).
            conn.request(
                "DELETE",
                "/api/aux/world/next-note",
                headers={
                    "Cookie": f"aux_session={sid}",
                    "X-CSRF-Token": csrf,
                    "Connection": "keep-alive",
                },
            )
            r2 = conn.getresponse()
            b2 = r2.read()
            self.assertEqual(r2.status, 200)
            self.assertTrue(json.loads(b2)["ok"])
            self.assertFalse(r2.will_close)

            # Follow-up GET reuses the healthy keep-alive socket cleanly.
            conn.request(
                "GET",
                "/api/aux/world/next-note",
                headers={
                    "Cookie": f"aux_session={sid}",
                    "Connection": "keep-alive",
                },
            )
            r3 = conn.getresponse()
            b3 = r3.read()
            self.assertEqual(r3.status, 200)
            self.assertEqual(json.loads(b3)["note"], "")
            self.assertFalse(r3.will_close)
        finally:
            conn.close()

        # 2. Raw TCP socket proof: send PUT (with JSON body, missing CSRF) + follow-up GET on
        # the exact same keep-alive socket; server MUST emit Connection: close and close EOF
        # without ever reading the JSON body as an HTTP verb (no 501 response).
        body_bytes = b'{"note":"Keepalive desync probe"}'
        raw_req = (
            f"PUT /api/aux/world/next-note HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{self.port}\r\n"
            f"Cookie: aux_session={sid}\r\n"
            f"Content-Type: application/json\r\n"
            f"Content-Length: {len(body_bytes)}\r\n"
            f"Connection: keep-alive\r\n"
            f"\r\n"
        ).encode("ascii") + body_bytes + (
            f"GET /api/health HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{self.port}\r\n"
            f"Connection: close\r\n"
            f"\r\n"
        ).encode("ascii")

        with socket.create_connection(("127.0.0.1", self.port), timeout=5.0) as sock:
            sock.sendall(raw_req)
            chunks = []
            while True:
                data = sock.recv(4096)
                if not data:
                    break
                chunks.append(data)
        raw_resp = b"".join(chunks)
        self.assertTrue(raw_resp.startswith(b"HTTP/1.1 403 "), f"Unexpected status: {raw_resp[:80]!r}")
        self.assertIn(b"Connection: close\r\n", raw_resp)
        self.assertNotIn(b"HTTP/1.1 501", raw_resp)
        self.assertNotIn(b"Unsupported method", raw_resp)

    def test_02_keepalive_early_rejects_401_403_400_413_404_and_delete_body(self) -> None:
        sid, csrf = self._unlock()
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5.0)
        try:
            # 401 unauthenticated POST with non-empty JSON body -> 0-byte body + Connection: close
            conn.request(
                "POST",
                "/api/aux/chat",
                body=b'{"message":"hello"}',
                headers={"Content-Type": "application/json", "Connection": "keep-alive"},
            )
            r401 = conn.getresponse()
            b401 = r401.read()
            self.assertEqual(r401.status, 401)
            self.assertEqual(len(b401), 0)
            self.assertEqual((r401.getheader("Connection") or "").lower(), "close")
            self.assertTrue(r401.will_close)

            # 403 bad CSRF on PATCH with JSON body -> Connection: close
            conn.request(
                "PATCH",
                "/api/aux/vault/item_nonexistent",
                body=b'{"title":"New Title"}',
                headers={
                    "Cookie": f"aux_session={sid}",
                    "X-CSRF-Token": "wrong-token",
                    "Content-Type": "application/json",
                    "Connection": "keep-alive",
                },
            )
            r403 = conn.getresponse()
            r403.read()
            self.assertEqual(r403.status, 403)
            self.assertEqual((r403.getheader("Connection") or "").lower(), "close")
            self.assertTrue(r403.will_close)

            # 404 unknown private POST route with JSON body -> Connection: close
            conn.request(
                "POST",
                "/api/aux/nonexistent-route",
                body=b'{"a":1}',
                headers={
                    "Cookie": f"aux_session={sid}",
                    "X-CSRF-Token": csrf,
                    "Content-Type": "application/json",
                    "Connection": "keep-alive",
                },
            )
            r404 = conn.getresponse()
            r404.read()
            self.assertEqual(r404.status, 404)
            self.assertEqual((r404.getheader("Connection") or "").lower(), "close")
            self.assertTrue(r404.will_close)

            # 200 DELETE carrying an unconsumed JSON body -> Connection: close, followed cleanly by GET
            conn.request(
                "DELETE",
                "/api/aux/world/next-note",
                body=b'{"ignored":true}',
                headers={
                    "Cookie": f"aux_session={sid}",
                    "X-CSRF-Token": csrf,
                    "Content-Type": "application/json",
                    "Connection": "keep-alive",
                },
            )
            rdel = conn.getresponse()
            rdel.read()
            self.assertEqual(rdel.status, 200)
            self.assertEqual((rdel.getheader("Connection") or "").lower(), "close")
            self.assertTrue(rdel.will_close)

            conn.request("GET", "/api/health", headers={"Connection": "keep-alive"})
            rget = conn.getresponse()
            hdata = json.loads(rget.read().decode("utf-8"))
            self.assertEqual(rget.status, 200)
            self.assertEqual(hdata["version"], VERSION)
        finally:
            conn.close()

        # Raw 413 oversized Content-Length header on PUT without sending 1 MiB -> immediate 413 + Connection: close
        raw_413 = (
            f"PUT /api/aux/world/next-note HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{self.port}\r\n"
            f"Cookie: aux_session={sid}\r\n"
            f"X-CSRF-Token: {csrf}\r\n"
            f"Content-Type: application/json\r\n"
            f"Content-Length: {MAX_JSON_BODY_BYTES + 128}\r\n"
            f"Connection: keep-alive\r\n"
            f"\r\n"
            f'{{"note":"partial"}}'
        ).encode("ascii")
        with socket.create_connection(("127.0.0.1", self.port), timeout=5.0) as sock:
            sock.sendall(raw_413)
            chunks = []
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
        resp_413 = b"".join(chunks)
        self.assertTrue(resp_413.startswith(b"HTTP/1.1 413 "), f"Unexpected 413 resp: {resp_413[:80]!r}")
        self.assertIn(b"Connection: close\r\n", resp_413)
        self.assertNotIn(b"HTTP/1.1 501", resp_413)

        # Raw 400 TE+CL framing rejection -> 400 + Connection: close
        raw_400 = (
            f"POST /api/aux/auth/unlock HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{self.port}\r\n"
            f"Transfer-Encoding: chunked\r\n"
            f"Content-Length: 5\r\n"
            f"Connection: keep-alive\r\n"
            f"\r\n"
            f"0\r\n\r\n"
        ).encode("ascii")
        with socket.create_connection(("127.0.0.1", self.port), timeout=5.0) as sock:
            sock.sendall(raw_400)
            chunks = []
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
        resp_400 = b"".join(chunks)
        self.assertTrue(resp_400.startswith(b"HTTP/1.1 400 "), f"Unexpected 400 resp: {resp_400[:80]!r}")
        self.assertIn(b"Connection: close\r\n", resp_400)
        self.assertNotIn(b"HTTP/1.1 501", resp_400)

    def test_03_keepalive_consumed_body_reuses_socket_and_version(self) -> None:
        self.assertRegex(VERSION, r"^\d+\.\d+\.\d+$")
        sid, csrf = self._unlock()
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5.0)
        try:
            # 1. Valid PUT consumes full JSON body -> keep-alive stays open!
            conn.request(
                "PUT",
                "/api/aux/world/next-note",
                body=json.dumps({"note": "Bring ender pearls"}).encode("utf-8"),
                headers={
                    "Cookie": f"aux_session={sid}",
                    "X-CSRF-Token": csrf,
                    "Content-Type": "application/json",
                    "Connection": "keep-alive",
                },
            )
            r1 = conn.getresponse()
            d1 = json.loads(r1.read().decode("utf-8"))
            self.assertEqual(r1.status, 200)
            self.assertEqual(d1["note"], "Bring ender pearls")
            self.assertFalse(r1.will_close)
            self.assertNotEqual((r1.getheader("Connection") or "").lower(), "close")
            fd1 = conn.sock.fileno()

            # 2. Follow-up GET reuses the exact same TCP socket
            conn.request(
                "GET",
                "/api/aux/world/next-note",
                headers={"Cookie": f"aux_session={sid}", "Connection": "keep-alive"},
            )
            r2 = conn.getresponse()
            d2 = json.loads(r2.read().decode("utf-8"))
            self.assertEqual(r2.status, 200)
            self.assertEqual(d2["note"], "Bring ender pearls")
            self.assertFalse(r2.will_close)
            self.assertEqual(conn.sock.fileno(), fd1)

            # 3. Follow-up DELETE (no body) reuses the exact same TCP socket
            conn.request(
                "DELETE",
                "/api/aux/world/next-note",
                headers={
                    "Cookie": f"aux_session={sid}",
                    "X-CSRF-Token": csrf,
                    "Connection": "keep-alive",
                },
            )
            r3 = conn.getresponse()
            d3 = json.loads(r3.read().decode("utf-8"))
            self.assertEqual(r3.status, 200)
            self.assertEqual(d3["note"], "")
            self.assertFalse(r3.will_close)
            self.assertEqual(conn.sock.fileno(), fd1)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
