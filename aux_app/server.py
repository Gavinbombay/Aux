"""AUX v2.1 HTTP server bound strictly to 127.0.0.1:5921 (pure Python stdlib)."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
import mimetypes
import os
from pathlib import Path
import re
import stat
import tempfile
import threading
import time
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlsplit

from . import VERSION
from .auth import (
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECS,
    _cookie_header,
    authenticate_session,
    bootstrap_initial_pin,
    create_challenge,
    extract_session_id,
    lock_session,
    resolve_client_ip,
    unlock_with_pin,
)
from .clips import ClipStudioService
from .brain import AuxBrain
from .config import AuxConfig, load_config
from .db import AuxDB
from .minecraft import MinecraftService
from .onboarding import ensure_setup_token, get_studio_profile, save_studio_profile
from .memory_hub import MemoryHub
from .studio import StudioProducer
from .vault import DISC_SLOT_ORDER, SFX_SLOT_ORDER, MediaVault
from .milestones import backfill_milestones, get_soundboard, list_milestones, save_soundboard
from .takeout import TakeoutBuilder
from .takeout_verify import MAX_VERIFY_UPLOAD_BYTES, VERIFY_CHUNK_BYTES, TakeoutVerifier
from .world_journal import WorldJournal
from .youtube import YouTubeManager
from .youtube_publish import YouTubePublisher

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
NO_CACHE_STATIC_NAMES = frozenset({"index.html", "sw.js", "manifest.json"})
NO_CACHE_STATIC_HEADERS: Dict[str, str] = {
    "Cache-Control": "no-cache, no-store, must-revalidate",
    "Pragma": "no-cache",
}
MAX_JSON_BODY_BYTES = 256 * 1024
MAX_OVERLAY_BODY_BYTES = 6 * 1024 * 1024
REAPER_INTERVAL_SECS = 3600

PERMISSIONS_POLICY_HEADER = "microphone=(self), camera=(self), geolocation=(), payment=(), usb=()"

CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data: blob:; "
    "media-src 'self' blob:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'"
)

_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")

# Route patterns
_RE_MEMORY_ID = re.compile(r"^/api/aux/memory/([A-Za-z0-9_-]{4,64})$")
_RE_STUDIO_JOB_ID = re.compile(r"^/api/aux/studio/jobs/([A-Za-z0-9_-]{4,64})$")
_RE_VAULT_ID = re.compile(r"^/api/aux/vault/([A-Za-z0-9_-]{4,64})$")
_RE_VAULT_DOWNLOAD = re.compile(r"^/api/aux/vault/([A-Za-z0-9_-]{4,64})/download$")
_RE_VAULT_VISUALIZER = re.compile(r"^/api/aux/vault/([A-Za-z0-9_-]{4,64})/visualizer$")
_RE_VAULT_LOOP = re.compile(r"^/api/aux/vault/([A-Za-z0-9_-]{4,64})/loop$")
_RE_VAULT_AUDITION = re.compile(r"^/api/aux/vault/([A-Za-z0-9_-]{4,64})/audition-cue$")
_RE_VAULT_OVERLAY = re.compile(r"^/api/aux/vault/([A-Za-z0-9_-]{4,64})/overlay-thumb$")
_RE_VAULT_PACK_ICON = re.compile(r"^/api/aux/vault/([A-Za-z0-9_-]{4,64})/pack-icon$")
_RE_VAULT_PIN_ACTION = re.compile(r"^/api/aux/vault/([A-Za-z0-9_-]{4,64})/(pin|unpin)$")
_RE_VAULT_VOICE_FX = re.compile(r"^/api/aux/vault/([A-Za-z0-9_-]{4,64})/voice-fx$")
_RE_VAULT_MC_PACK = re.compile(r"^/api/aux/vault/([A-Za-z0-9_-]{4,64})/minecraft-pack\.zip$")
_RE_VAULT_MC_BEDROCK = re.compile(r"^/api/aux/vault/([A-Za-z0-9_-]{4,64})/minecraft-pack\.mcpack$")
_RE_YT_PROJECT_ID = re.compile(r"^/api/aux/youtube/projects/([A-Za-z0-9_-]{4,64})$")
_RE_YT_PROJECT_KIT = re.compile(r"^/api/aux/youtube/projects/([A-Za-z0-9_-]{4,64})/kit\.zip$")
_RE_YT_DROP_KIT = re.compile(r"^/api/aux/youtube/projects/([A-Za-z0-9_-]{4,64})/drop-kit$")
_RE_YT_DROP_KIT_ZIP = re.compile(r"^/api/aux/youtube/projects/([A-Za-z0-9_-]{4,64})/drop-kit\.zip$")
_RE_YT_PIN_IDEA_ID = re.compile(r"^/api/aux/youtube/pin-idea/([A-Za-z0-9_-]{4,64})$")
_RE_YT_PROJECT_CHAPTERS = re.compile(r"^/api/aux/youtube/projects/([A-Za-z0-9_-]{4,64})/chapters$")
_RE_YT_PROJECT_ATTACH_VIDEO = re.compile(r"^/api/aux/youtube/projects/([A-Za-z0-9_-]{4,64})/attach-video$")
_RE_YT_PROJECT_DETACH_VIDEO = re.compile(r"^/api/aux/youtube/projects/([A-Za-z0-9_-]{4,64})/detach-video$")
_RE_WORLD_COORD_GROUP = re.compile(r"^/api/aux/world/coords/([A-Za-z0-9_-]{4,64})$")
_RE_WORLD_COORD_ACTION = re.compile(r"^/api/aux/world/coords/([A-Za-z0-9_-]{4,64})/(archive|restore)$")
_RE_CLIP_UPLOAD_ID = re.compile(r"^/api/aux/clips/upload/([a-f0-9]{24,32})$")
_RE_CLIP_UPLOAD_CHUNK = re.compile(r"^/api/aux/clips/upload/([a-f0-9]{24,32})/chunk$")
_RE_CLIP_UPLOAD_COMPLETE = re.compile(r"^/api/aux/clips/upload/([a-f0-9]{24,32})/complete$")
_RE_CLIP_BUILTIN_SFX = re.compile(r"^/api/aux/clips/builtin-sfx/([a-z0-9_]{1,32})$")


def _safe_static_open(static_dir: Path, rel_path: str) -> Optional[Tuple[int, os.stat_result, Path]]:
    clean = unquote(rel_path).lstrip("/")
    if not clean:
        clean = "index.html"
    parts = [p for p in clean.split("/") if p]
    if any(p in (".", "..") or "\\" in p or "\x00" in p for p in parts):
        return None
    root = Path(os.path.realpath(str(static_dir)))
    candidate = root
    for part in parts:
        candidate = candidate / part
        if candidate.is_symlink():
            return None
    resolved = Path(os.path.realpath(str(candidate)))
    try:
        resolved.relative_to(root)
    except ValueError:
        return None
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(resolved), flags)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            os.close(fd)
            return None
        return fd, st, resolved
    except OSError:
        os.close(fd)
        return None


def _parse_byte_range(range_hdr: str, total_size: int) -> Optional[Tuple[int, int]]:
    m = _RANGE_RE.fullmatch((range_hdr or "").strip())
    if not m or total_size <= 0:
        return None
    start_s, end_s = m.group(1), m.group(2)
    if start_s == "" and end_s == "":
        return None
    if start_s == "":
        suffix = int(end_s)
        if suffix <= 0:
            return None
        start = max(0, total_size - suffix)
        end = total_size - 1
    else:
        start = int(start_s)
        end = int(end_s) if end_s != "" else total_size - 1
        if start >= total_size:
            return None
        end = min(end, total_size - 1)
    if start > end:
        return None
    return start, end


class AuxApp:
    """Container wiring all AUX v2.1 backend subsystems."""

    def __init__(self, cfg: AuxConfig, *, start_reaper: bool = True):
        self.cfg = cfg
        self.db = AuxDB(cfg.db_path)
        self.memory = MemoryHub(self.db, cfg)
        self.vault = MediaVault(self.db, cfg)
        self.studio = StudioProducer(self.db, cfg, self.vault)
        self.youtube = YouTubeManager(self.db, cfg, self.vault, self.memory, studio=self.studio)
        self.youtube_pub = YouTubePublisher(cfg, self.vault)
        self.minecraft = MinecraftService(self.db, cfg, self.memory)
        self.world_journal = WorldJournal(self.db)
        self.takeout = TakeoutBuilder(self.db, cfg, self.vault, self.youtube, self.world_journal)
        self.takeout_verifier = TakeoutVerifier(self.vault.media_dir)
        self.brain = AuxBrain(self.db, cfg, self.memory)
        self.clips = ClipStudioService(self.db, cfg, self.vault, brain=self.brain)
        self._stop_event = threading.Event()
        self._reaper_thread: Optional[threading.Thread] = None

        self.vault.purge_expired()
        self.clips.purge_stale_uploads()
        backfill_milestones(self.db)
        ensure_setup_token(cfg)
        if start_reaper:
            self._reaper_thread = threading.Thread(target=self._reaper_loop, daemon=True)
            self._reaper_thread.start()

    def _reaper_loop(self) -> None:
        while not self._stop_event.wait(REAPER_INTERVAL_SECS):
            try:
                self.vault.purge_expired()
                self.clips.purge_stale_uploads()
            except Exception:
                pass

    def build_status_payload(self) -> Dict[str, Any]:
        th = self.memory.health()
        telem = self.brain.get_brain_telemetry()
        return {
            "ok": True,
            "service": "aux-studio",
            "version": VERSION,
            "thaladex_ok": bool(th["online"]),
            "brain_engine": telem["brain_engine"],
            "brain_label": telem["brain_label"],
            "aux_nod_reachable": bool(telem["aux_nod_reachable"]),
            "aux_nod_oauth_ready": bool(telem["aux_nod_oauth_ready"]),
            "zai_enabled": False,
        }

    def close(self) -> None:
        self._stop_event.set()


def make_handler(app: AuxApp):
    class AuxRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def handle_one_request(self) -> None:
            self._request_body_consumed = False
            self._pending_set_cookie: Optional[str] = None
            super().handle_one_request()

        def _has_unconsumed_request_body(self) -> bool:
            if getattr(self, "_request_body_consumed", False):
                return False
            headers = getattr(self, "headers", None)
            if headers is None:
                return False
            if headers.get_all("Transfer-Encoding"):
                return True
            cl_vals = headers.get_all("Content-Length") or []
            if len(cl_vals) > 1:
                return True
            if len(cl_vals) == 1:
                cl_str = cl_vals[0].strip()
                if cl_str != "":
                    try:
                        cl_len = int(cl_str)
                    except ValueError:
                        return True
                    if cl_len != 0:
                        return True
            return False

        def _has_response_header(self, prefix_lower: bytes) -> bool:
            buf = getattr(self, "_headers_buffer", None)
            if not buf:
                return False
            return any(
                isinstance(line, (bytes, bytearray)) and line.lower().startswith(prefix_lower)
                for line in buf
            )

        def end_headers(self) -> None:
            pending_cookie = getattr(self, "_pending_set_cookie", None)
            if pending_cookie and not self._has_response_header(b"set-cookie:"):
                self.send_header("Set-Cookie", pending_cookie)
            if self._has_unconsumed_request_body():
                self.close_connection = True
            if self.close_connection and not self._has_response_header(b"connection:"):
                self.send_header("Connection", "close")
            super().end_headers()

        def log_message(self, format: str, *args: Any) -> None:
            return

        def _client_ip(self) -> str:
            peer_ip = self.client_address[0] if self.client_address else "127.0.0.1"
            return resolve_client_ip(self.headers, peer_ip)

        def _has_te_cl_smuggling(self) -> bool:
            has_te = self.headers.get("Transfer-Encoding") is not None
            has_cl = self.headers.get("Content-Length") is not None
            return has_te and has_cl

        def _send_security_headers(self, *, is_api: bool = True) -> None:
            self.send_header("Content-Security-Policy", CSP_HEADER)
            self.send_header("Permissions-Policy", PERMISSIONS_POLICY_HEADER)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            if is_api:
                self.send_header("Cache-Control", "no-store")

        def _send_empty_401(self) -> None:
            self.send_response(401)
            self._send_security_headers(is_api=True)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _send_redirect(self, status: int, location: str) -> None:
            self.send_response(status)
            self._send_security_headers(is_api=True)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _send_json(
            self,
            status: int,
            payload: Dict[str, Any],
            *,
            extra_headers: Optional[Dict[str, str]] = None,
        ) -> None:
            raw = json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
            self.send_response(status)
            self._send_security_headers(is_api=True)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(raw)

        def _serve_temp_file_and_cleanup(
            self,
            tmp_path: Path,
            content_type: str,
            *,
            disposition: str,
            extra_headers: Optional[Dict[str, str]] = None,
        ) -> None:
            fd = -1
            try:
                flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                fd = os.open(str(tmp_path), flags)
                st = os.fstat(fd)
                size = int(st.st_size)
                self.send_response(200)
                self._send_security_headers(is_api=True)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(size))
                self.send_header("Content-Disposition", disposition)
                self.send_header("Cache-Control", "no-store")
                if extra_headers:
                    for hk, hv in extra_headers.items():
                        self.send_header(hk, hv)
                self.end_headers()
                if self.command != "HEAD":
                    with os.fdopen(fd, "rb") as fp:
                        fd = -1
                        while True:
                            chunk = fp.read(65536)
                            if not chunk:
                                break
                            self.wfile.write(chunk)
            finally:
                if fd >= 0:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                try:
                    if tmp_path.exists() or tmp_path.is_symlink():
                        tmp_path.unlink()
                except OSError:
                    pass

        def _send_bytes(
            self,
            status: int,
            data: bytes,
            content_type: str,
            *,
            disposition: Optional[str] = None,
            is_api: bool = True,
        ) -> None:
            self.send_response(status)
            self._send_security_headers(is_api=is_api)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            if disposition:
                self.send_header("Content-Disposition", disposition)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def _send_bytes_with_range(
            self,
            data: bytes,
            content_type: str,
            *,
            extra_headers: Optional[Dict[str, str]] = None,
        ) -> None:
            total = len(data)
            range_hdr = self.headers.get("Range")
            if range_hdr:
                byte_range = _parse_byte_range(range_hdr, total)
                if byte_range is None:
                    self.send_response(416)
                    self._send_security_headers(is_api=True)
                    self.send_header("Content-Range", f"bytes */{total}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                start, end = byte_range
                chunk = data[start : end + 1]
                self.send_response(206)
                self._send_security_headers(is_api=True)
                self.send_header("Content-Type", content_type)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
                self.send_header("Content-Length", str(len(chunk)))
                if extra_headers:
                    for k, v in extra_headers.items():
                        self.send_header(k, v)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(chunk)
                return

            self.send_response(200)
            self._send_security_headers(is_api=True)
            self.send_header("Content-Type", content_type)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(total))
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def _read_json_body(self, max_bytes: int = MAX_JSON_BODY_BYTES) -> Tuple[Optional[Dict[str, Any]], int, str]:
            if self._has_te_cl_smuggling():
                return None, 400, "Conflicting Transfer-Encoding and Content-Length headers."
            if self.headers.get_all("Transfer-Encoding"):
                return None, 400, "Transfer-Encoding is not supported."
            cl_vals = self.headers.get_all("Content-Length") or []
            if len(cl_vals) > 1:
                return None, 400, "Conflicting Content-Length headers."
            cl_raw = cl_vals[0] if len(cl_vals) == 1 else None
            if cl_raw is None or cl_raw.strip() == "":
                self._request_body_consumed = True
                return {}, 200, ""
            try:
                length = int(cl_raw.strip())
            except ValueError:
                return None, 400, "Invalid Content-Length."
            if length < 0:
                return None, 400, "Invalid Content-Length."
            if length > max_bytes:
                return None, 413, "Request body too large."
            if length == 0:
                self._request_body_consumed = True
                return {}, 200, ""
            raw = self.rfile.read(length)
            if len(raw) != length:
                self.close_connection = True
                return None, 400, "Truncated request body."
            self._request_body_consumed = True
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                return None, 400, "Invalid JSON payload."
            if not isinstance(parsed, dict):
                return None, 400, "JSON body must be an object."
            return parsed, 200, ""

        def _require_auth(self) -> Optional[Dict[str, Any]]:
            sid = extract_session_id(self.headers)
            sess = authenticate_session(app.db, sid)
            if sess is None:
                self._send_empty_401()
                return None
            if sess.get("renewed") and (SESSION_COOKIE_NAME + "=") in (self.headers.get("Cookie") or ""):
                self._pending_set_cookie = _cookie_header(
                    sess["session_id"],
                    SESSION_TTL_SECS,
                    allow_insecure=app.cfg.allow_insecure_cookie,
                )
            return sess

        def _check_csrf(self, sess: Dict[str, Any]) -> bool:
            """Verify X-CSRF-Token when sent or when cookie-authenticated without X-Aux-Session header."""
            expected = str(sess.get("csrf_token") or "")
            provided = (self.headers.get("X-CSRF-Token") or self.headers.get("X-AUX-CSRF") or "").strip()
            has_session_hdr = bool((self.headers.get("X-Aux-Session") or "").strip())
            if provided:
                if not expected or not hmac.compare_digest(provided, expected):
                    self._send_json(403, {"ok": False, "error": "invalid_csrf", "message": "Invalid CSRF token."})
                    return False
                return True
            if not has_session_hdr:
                self._send_json(403, {"ok": False, "error": "csrf_required", "message": "Missing X-CSRF-Token header."})
                return False
            return True

        def _serve_file_with_range(
            self,
            fd: int,
            st: os.stat_result,
            content_type: str,
            *,
            disposition: Optional[str] = None,
            is_api: bool = True,
            extra_headers: Optional[Dict[str, str]] = None,
        ) -> None:
            total = st.st_size
            range_hdr = self.headers.get("Range")
            try:
                if range_hdr:
                    byte_range = _parse_byte_range(range_hdr, total)
                    if byte_range is None:
                        self.send_response(416)
                        self._send_security_headers(is_api=is_api)
                        self.send_header("Content-Range", f"bytes */{total}")
                        self.send_header("Content-Length", "0")
                        if extra_headers:
                            for hk, hv in extra_headers.items():
                                self.send_header(hk, hv)
                        self.end_headers()
                        return
                    start, end = byte_range
                    length = (end - start) + 1
                    self.send_response(206)
                    self._send_security_headers(is_api=is_api)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
                    self.send_header("Content-Length", str(length))
                    if disposition:
                        self.send_header("Content-Disposition", disposition)
                    if extra_headers:
                        for hk, hv in extra_headers.items():
                            self.send_header(hk, hv)
                    self.end_headers()
                    if self.command != "HEAD":
                        os.lseek(fd, start, os.SEEK_SET)
                        remaining = length
                        while remaining > 0:
                            chunk = os.read(fd, min(65536, remaining))
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            remaining -= len(chunk)
                    return

                self.send_response(200)
                self._send_security_headers(is_api=is_api)
                self.send_header("Content-Type", content_type)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(total))
                if disposition:
                    self.send_header("Content-Disposition", disposition)
                if extra_headers:
                    for hk, hv in extra_headers.items():
                        self.send_header(hk, hv)
                self.end_headers()
                if self.command != "HEAD":
                    while True:
                        chunk = os.read(fd, 65536)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
            finally:
                try:
                    os.close(fd)
                except OSError:
                    pass

        def _handle_request(self) -> None:
            if self._has_te_cl_smuggling():
                self._send_json(400, {"ok": False, "error": "invalid_framing"})
                return

            parsed = urlsplit(self.path)
            path = parsed.path
            query = parse_qs(parsed.query)
            method = self.command

            # Public health endpoints (non-sensitive boolean/enum telemetry only)
            if path in ("/healthz", "/api/health") and method in ("GET", "HEAD"):
                self._send_json(200, app.build_status_payload())
                return

            # Public auth endpoints
            if path == "/api/aux/auth/challenge" and method == "GET":
                self._send_json(200, create_challenge(app.db, app.cfg))
                return

            if path == "/api/aux/auth/bootstrap-pin" and method == "POST":
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                raw_peer = self.client_address[0] if self.client_address else ""
                code, resp, cookie = bootstrap_initial_pin(
                    app.db, app.cfg, self.headers, raw_peer, self._client_ip(), body
                )
                extra = {"Set-Cookie": cookie} if cookie else None
                self._send_json(code, resp, extra_headers=extra)
                return

            if path == "/api/aux/auth/unlock" and method == "POST":
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp, cookie = unlock_with_pin(app.db, app.cfg, self._client_ip(), body)
                extra = {"Set-Cookie": cookie} if cookie else None
                self._send_json(code, resp, extra_headers=extra)
                return

            # Plugin key authenticated Minecraft gamechat endpoint
            if path == "/api/aux/gamechat" and method == "POST":
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.minecraft.handle_gamechat(self.headers, body)
                self._send_json(code, resp)
                return

            # R32 Google OAuth callback (top-level GET redirect; must redirect cleanly instead of 0-byte 401!)
            if path == "/api/aux/youtube/oauth/callback" and method in ("GET", "HEAD"):
                sid = extract_session_id(self.headers)
                sess = authenticate_session(app.db, sid)
                loc = app.youtube_pub.handle_callback(sess["session_id"] if sess else None, query)
                self._send_redirect(302, loc)
                return

            # All other /api/* routes require session auth (401 empty body if unauth!)
            if path.startswith("/api/"):
                sess = self._require_auth()
                if sess is None:
                    return
                self._dispatch_private_api(method, path, query, sess)
                return

            # Static files from configured static_dir
            if method not in ("GET", "HEAD"):
                self._send_json(405, {"ok": False, "error": "method_not_allowed"})
                return
            opened = _safe_static_open(app.cfg.static_dir, path)
            if opened is None:
                self._send_bytes(404, b"Not Found", "text/plain; charset=utf-8", is_api=False)
                return
            fd, st, resolved = opened
            mime, _ = mimetypes.guess_type(str(resolved))
            if not mime:
                mime = "application/octet-stream"
            elif mime.startswith("text/") or mime in ("application/javascript", "image/svg+xml"):
                mime = f"{mime}; charset=utf-8"
            static_root = Path(os.path.realpath(str(app.cfg.static_dir)))
            is_nocache = resolved.parent == static_root and resolved.name in NO_CACHE_STATIC_NAMES
            self._serve_file_with_range(
                fd,
                st,
                mime,
                is_api=False,
                extra_headers=NO_CACHE_STATIC_HEADERS if is_nocache else None,
            )

        def _dispatch_private_api(
            self,
            method: str,
            path: str,
            query: Dict[str, Any],
            sess: Dict[str, Any],
        ) -> None:
            # Truthful Brain / Engine Telemetry
            if path in ("/api/status", "/api/aux/status") and method == "GET":
                self._send_json(200, app.build_status_payload())
                return

            # Session & Onboarding
            if path == "/api/aux/session" and method == "GET":
                onboarding_done = app.db.get_meta("onboarding_done", "0") == "1"
                mem = app.memory.list_memories()
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "authenticated": True,
                        "session_id": sess["session_id"],
                        "csrf_token": sess["csrf_token"],
                        "onboarding_required": not onboarding_done,
                        "profile": get_studio_profile(app.db, app.cfg),
                        "staging": False,
                        "status": app.brain.get_brain_telemetry(),
                        "transcript": app.brain.get_transcript(limit=40),
                        "layers": mem["layers"],
                    },
                )
                return

            if path == "/api/aux/auth/lock" and method == "POST":
                code, resp, clear_cookie = lock_session(app.db, app.cfg, sess["session_id"])
                self._send_json(code, resp, extra_headers={"Set-Cookie": clear_cookie})
                return

            if path == "/api/aux/onboarding/profile":
                if method == "GET":
                    onboarding_done = app.db.get_meta("onboarding_done", "0") == "1"
                    th = app.memory.health()
                    yt_st = app.youtube_pub.get_status()
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "onboarding_required": not onboarding_done,
                            "profile": get_studio_profile(app.db, app.cfg),
                            "engines": {
                                "ffmpeg_ready": bool(Path(app.cfg.ffmpeg_bin).is_file()),
                                "memory_ready": bool(th.get("online")),
                                "youtube_configured": bool(yt_st.get("configured")),
                            },
                        },
                    )
                    return
                if method == "POST":
                    if not self._check_csrf(sess):
                        return
                    body, err_code, err_msg = self._read_json_body()
                    if body is None:
                        self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                        return
                    profile = save_studio_profile(app.db, body, app.cfg)
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "onboarding_required": False,
                            "profile": profile,
                        },
                    )
                    return
                self._send_json(405, {"ok": False, "error": "method_not_allowed"})
                return

            if path == "/api/aux/onboarding/ack" and method == "POST":
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                app.db.set_meta("onboarding_done", "1")
                self._send_json(200, {"ok": True, "onboarding_required": False})
                return

            # Chat & V1 decide
            if path == "/api/aux/chat" and method == "POST":
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.brain.chat(body)
                self._send_json(code, resp)
                return

            if path == "/api/aux/decide" and method == "POST":
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.minecraft.handle_decide(body)
                self._send_json(code, resp)
                return

            # 5-Layer Memory Hub
            if path == "/api/aux/memory":
                if method == "GET":
                    layer_q = (query.get("layer") or [None])[0]
                    self._send_json(200, app.memory.list_memories(layer_filter=layer_q))
                    return
                if method == "POST":
                    body, err_code, err_msg = self._read_json_body()
                    if body is None:
                        self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                        return
                    code, resp = app.memory.add_memory(
                        str(body.get("layer", "")),
                        str(body.get("statement", "")),
                        source="manual",
                    )
                    self._send_json(code, resp)
                    return

            m_mem = _RE_MEMORY_ID.fullmatch(path)
            if m_mem and method == "DELETE":
                code, resp = app.memory.forget_memory(m_mem.group(1))
                self._send_json(code, resp)
                return

            # Studio (Song Lab & Thumbnail Maker)
            if path == "/api/aux/studio/cowrite-lyrics" and method == "POST":
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.brain.cowrite_lyrics(body, vault=app.vault)
                self._send_json(code, resp)
                return

            if path == "/api/aux/studio/lyrics" and method == "POST":
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.studio.generate_lyrics(body, llm_fn=app.brain.call_best_llm_text)
                self._send_json(code, resp)
                return

            if path == "/api/aux/studio/music" and method == "POST":
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.studio.start_music_job(body, async_run=True)
                self._send_json(code, resp)
                return

            if path == "/api/aux/studio/thumbnail" and method == "POST":
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.studio.start_thumbnail_job(body, async_run=True)
                self._send_json(code, resp)
                return

            if path == "/api/aux/studio/jobs" and method == "GET":
                self._send_json(200, app.studio.list_jobs())
                return

            m_job = _RE_STUDIO_JOB_ID.fullmatch(path)
            if m_job and method == "GET":
                code, resp = app.studio.get_job(m_job.group(1))
                self._send_json(code, resp)
                return

            # 10-Day Media Vault + Loop Workbench + Intro Mixer + 3-SFX Packs + Visualizer MP4 + Dual Minecraft Packs
            if path == "/api/aux/vault/album-pack.zip" and method in ("GET", "HEAD"):
                tracks_q = (query.get("tracks") or [""])[0]
                title_q = (query.get("title") or [None])[0]
                icon_q = (query.get("icon_id") or [None])[0]
                code, data, zip_name, err_code, err_msg = app.vault.build_album_pack_zip(tracks_q, title=title_q, icon_id=icon_q)
                if code != 200 or data is None:
                    self._send_json(code, {"ok": False, "error": err_code or "album_pack_failed", "message": err_msg, "allowed_discs": list(DISC_SLOT_ORDER)})
                    return
                self._send_bytes(
                    200,
                    data,
                    "application/zip",
                    disposition=f'attachment; filename="{zip_name}"',
                    is_api=True,
                )
                return

            # R8-C Voice Intro Preset FX Studio
            if path == "/api/aux/voice-fx/presets" and method == "GET":
                self._send_json(200, app.studio.list_voice_fx_presets())
                return

            m_vfx = _RE_VAULT_VOICE_FX.fullmatch(path)
            if m_vfx and method == "POST":
                if not self._check_csrf(sess):
                    return
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, result, extra_hdrs = app.studio.apply_voice_fx(m_vfx.group(1), body)
                if code == 200 and isinstance(result, bytes):
                    self.send_response(200)
                    self._send_security_headers(is_api=True)
                    self.send_header("Content-Type", "audio/mpeg")
                    self.send_header("Content-Length", str(len(result)))
                    self.send_header("Cache-Control", "no-store")
                    for hk, hv in extra_hdrs.items():
                        self.send_header(hk, hv)
                    self.end_headers()
                    if self.command != "HEAD":
                        self.wfile.write(result)
                    return
                self._send_json(code, result)
                return

            # R7-A Honest Creator Progress Shelf & R7-D 9-Pad Live Soundboard
            if path == "/api/aux/milestones" and method == "GET":
                self._send_json(200, list_milestones(app.db))
                return

            if path == "/api/aux/soundboard":
                if method == "GET":
                    self._send_json(200, get_soundboard(app.db))
                    return
                if method == "PUT":
                    body, err_code, err_msg = self._read_json_body()
                    if body is None:
                        self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                        return
                    code, resp = save_soundboard(app.db, body)
                    self._send_json(code, resp)
                    return

            if path == "/api/aux/vault/album-inspect" and method in ("GET", "POST"):
                tracks_val = ""
                title_val: Optional[str] = None
                if method == "POST":
                    body, err_code, err_msg = self._read_json_body()
                    if body is None:
                        self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                        return
                    raw_tracks = body.get("tracks")
                    if isinstance(raw_tracks, list):
                        pairs: List[str] = []
                        for item in raw_tracks:
                            if isinstance(item, dict):
                                iid = str(item.get("item_id") or item.get("id") or "").strip()
                                sl = str(item.get("slot") or item.get("disc") or "").strip()
                                if iid or sl:
                                    pairs.append(f"{iid}:{sl}")
                            elif isinstance(item, str) and item.strip():
                                pairs.append(item.strip())
                        tracks_val = ",".join(pairs)
                    else:
                        tracks_val = str(raw_tracks or "").strip()
                    title_raw = body.get("title")
                    title_val = str(title_raw) if title_raw is not None else None
                if not tracks_val:
                    tracks_val = (query.get("tracks") or [""])[0]
                if title_val is None:
                    title_val = (query.get("title") or [None])[0]
                code, resp = app.vault.inspect_album_pack(tracks_val, title=title_val)
                self._send_json(code, resp)
                return

            if path == "/api/aux/vault/album-pack.mcpack" and method in ("GET", "HEAD"):
                tracks_q = (query.get("tracks") or [""])[0]
                title_q = (query.get("title") or [None])[0]
                icon_q = (query.get("icon_id") or [None])[0]
                code, data, pack_name, err_code, err_msg = app.vault.build_album_pack_mcpack(tracks_q, title=title_q, icon_id=icon_q)
                if code != 200 or data is None:
                    self._send_json(code, {"ok": False, "error": err_code or "album_pack_failed", "message": err_msg, "allowed_discs": list(DISC_SLOT_ORDER)})
                    return
                self._send_bytes(
                    200,
                    data,
                    "application/octet-stream",
                    disposition=f'attachment; filename="{pack_name}"',
                    is_api=True,
                )
                return

            m_vov = _RE_VAULT_OVERLAY.fullmatch(path)
            if m_vov and method == "POST":
                body, err_code, err_msg = self._read_json_body(max_bytes=MAX_OVERLAY_BODY_BYTES)
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.vault.create_overlay_thumbnail(m_vov.group(1), body)
                self._send_json(code, resp)
                return

            m_vpi = _RE_VAULT_PACK_ICON.fullmatch(path)
            if m_vpi and method == "POST":
                if not self._check_csrf(sess):
                    return
                body, err_code, err_msg = self._read_json_body(max_bytes=MAX_OVERLAY_BODY_BYTES)
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.vault.create_pack_icon(m_vpi.group(1), body)
                self._send_json(code, resp)
                return

            if path == "/api/aux/vault/mix-intro" and method == "POST":
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.studio.mix_channel_intro(body)
                self._send_json(code, resp)
                return

            if path == "/api/aux/vault/sfx-pack.zip" and method in ("GET", "HEAD"):
                slot_map = {k: (v[0] if v else "") for k, v in query.items()}
                code, data, zip_name, err = app.vault.build_sfx_pack_zip(slot_map)
                if code != 200 or data is None:
                    self._send_json(code, {"ok": False, "error": "sfx_pack_failed", "message": err, "allowed_slots": list(SFX_SLOT_ORDER)})
                    return
                self._send_bytes(
                    200,
                    data,
                    "application/zip",
                    disposition=f'attachment; filename="{zip_name}"',
                    is_api=True,
                )
                return

            if path == "/api/aux/vault/sfx-pack.mcpack" and method in ("GET", "HEAD"):
                slot_map = {k: (v[0] if v else "") for k, v in query.items()}
                code, data, pack_name, err = app.vault.build_sfx_pack_mcpack(slot_map)
                if code != 200 or data is None:
                    self._send_json(code, {"ok": False, "error": "sfx_pack_failed", "message": err, "allowed_slots": list(SFX_SLOT_ORDER)})
                    return
                self._send_bytes(
                    200,
                    data,
                    "application/octet-stream",
                    disposition=f'attachment; filename="{pack_name}"',
                    is_api=True,
                )
                return

            if path == "/api/aux/vault/sfx-audition" and method in ("GET", "HEAD"):
                fmt = (query.get("format") or ["java"])[0]
                slot = (query.get("slot") or [""])[0]
                iid = (query.get("item_id") or [""])[0]
                code, mp3_data, cue_hdrs, err = app.studio.audition_sfx_cue(fmt=fmt, slot=slot, item_id=iid)
                if code != 200 or mp3_data is None:
                    self._send_json(code, {"ok": False, "error": "audition_failed", "message": err})
                    return
                self._send_bytes_with_range(mp3_data, "audio/mpeg", extra_headers=cue_hdrs)
                return

            m_vaud = _RE_VAULT_AUDITION.fullmatch(path)
            if m_vaud and method in ("GET", "HEAD"):
                fmt = (query.get("format") or ["java"])[0]
                disc = (query.get("disc") or ["cat"])[0]
                code, mp3_data, cue_hdrs, err = app.studio.audition_disc_cue(m_vaud.group(1), fmt=fmt, disc=disc)
                if code != 200 or mp3_data is None:
                    self._send_json(code, {"ok": False, "error": "audition_failed", "message": err})
                    return
                self._send_bytes_with_range(mp3_data, "audio/mpeg", extra_headers=cue_hdrs)
                return

            m_vloop = _RE_VAULT_LOOP.fullmatch(path)
            if m_vloop and method == "POST":
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.studio.create_seamless_loop(m_vloop.group(1), body)
                self._send_json(code, resp)
                return

            if path == "/api/aux/vault" and method == "GET":
                kind_q = (query.get("kind") or query.get("category") or ["all"])[0]
                proj_q = (query.get("project_id") or [None])[0]
                self._send_json(200, app.vault.list_items(kind_filter=kind_q, project_id=proj_q))
                return

            m_vviz = _RE_VAULT_VISUALIZER.fullmatch(path)
            if m_vviz and method == "POST":
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.studio.start_visualizer_job(m_vviz.group(1), body, async_run=True)
                self._send_json(code, resp)
                return

            m_vdl = _RE_VAULT_DOWNLOAD.fullmatch(path)
            if m_vdl and method in ("GET", "HEAD"):
                fmt = (query.get("fmt") or ["mp3"])[0]
                inline = (query.get("inline") or ["0"])[0] == "1"
                code, opened, err = app.vault.open_download_file(m_vdl.group(1), fmt)
                if code != 200 or opened is None:
                    self._send_json(code, {"ok": False, "error": "download_failed", "message": err})
                    return
                fd, st, mime, dl_name = opened
                disp = f'inline; filename="{dl_name}"' if inline else f'attachment; filename="{dl_name}"'
                self._serve_file_with_range(fd, st, mime, disposition=disp, is_api=True)
                return

            m_vmc = _RE_VAULT_MC_PACK.fullmatch(path)
            if m_vmc and method in ("GET", "HEAD"):
                disc = (query.get("disc") or ["cat"])[0]
                icon_q = (query.get("icon_id") or [None])[0]
                code, data, zip_name, err = app.vault.build_minecraft_pack_zip(m_vmc.group(1), disc=disc, icon_id=icon_q)
                if code != 200 or data is None:
                    self._send_json(
                        code,
                        {
                            "ok": False,
                            "error": "invalid_disc" if code == 400 and "disc" in err.lower() else "pack_failed",
                            "message": err,
                            "allowed_discs": list(DISC_SLOT_ORDER),
                        },
                    )
                    return
                self._send_bytes(
                    200,
                    data,
                    "application/zip",
                    disposition=f'attachment; filename="{zip_name}"',
                    is_api=True,
                )
                return

            m_vmcb = _RE_VAULT_MC_BEDROCK.fullmatch(path)
            if m_vmcb and method in ("GET", "HEAD"):
                disc = (query.get("disc") or ["cat"])[0]
                icon_q = (query.get("icon_id") or [None])[0]
                code, data, pack_name, err = app.vault.build_minecraft_bedrock_mcpack(m_vmcb.group(1), disc=disc, icon_id=icon_q)
                if code != 200 or data is None:
                    self._send_json(
                        code,
                        {
                            "ok": False,
                            "error": "invalid_disc" if code == 400 and "disc" in err.lower() else "pack_failed",
                            "message": err,
                            "allowed_discs": list(DISC_SLOT_ORDER),
                        },
                    )
                    return
                self._send_bytes(
                    200,
                    data,
                    "application/octet-stream",
                    disposition=f'attachment; filename="{pack_name}"',
                    is_api=True,
                )
                return

            m_vid = _RE_VAULT_ID.fullmatch(path)
            if m_vid:
                if method == "PATCH":
                    if not self._check_csrf(sess):
                        return
                    body, err_code, err_msg = self._read_json_body()
                    if body is None:
                        self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                        return
                    code, resp = app.vault.patch_item(m_vid.group(1), body)
                    self._send_json(code, resp)
                    return
                if method == "DELETE":
                    if not self._check_csrf(sess):
                        return
                    code, resp = app.vault.delete_item(m_vid.group(1))
                    self._send_json(code, resp)
                    return

            # YouTube Projects, Series Continuity & Planner
            # R30 Kid-Simple Clip Studio Core (Resumable 4 MiB Upload + Non-AI ffmpeg Render + Idle GPU Worker Capabilities)
            if path == "/api/aux/clips/capabilities" and method in ("GET", "HEAD"):
                self._send_json(200, app.clips.get_capabilities())
                return

            if path == "/api/aux/clips/templates" and method in ("GET", "HEAD"):
                self._send_json(200, app.clips.get_templates())
                return

            m_bsfx = _RE_CLIP_BUILTIN_SFX.fullmatch(path)
            if m_bsfx and method in ("GET", "HEAD"):
                opened = app.clips.open_builtin_sfx_file(m_bsfx.group(1))
                if opened is None:
                    self._send_json(404, {"ok": False, "error": "builtin_sfx_not_found"})
                    return
                fd, st, fname = opened
                self._serve_file_with_range(
                    fd,
                    st,
                    "audio/wav",
                    disposition=f'inline; filename="{fname}"',
                    is_api=True,
                )
                return

            if path == "/api/aux/clips/upload/init" and method == "POST":
                if not self._check_csrf(sess):
                    return
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.clips.init_upload(body)
                self._send_json(code, resp)
                return

            m_clip_chunk = _RE_CLIP_UPLOAD_CHUNK.fullmatch(path)
            if m_clip_chunk and method == "PUT":
                if not self._check_csrf(sess):
                    self.close_connection = True
                    return
                if self.headers.get_all("Transfer-Encoding"):
                    self.close_connection = True
                    self._send_json(
                        400,
                        {
                            "ok": False,
                            "error": "transfer_encoding_not_supported",
                            "message": "Transfer-Encoding is not supported.",
                        },
                    )
                    return
                cl_vals = self.headers.get_all("Content-Length") or []
                if len(cl_vals) != 1:
                    self.close_connection = True
                    self._send_json(
                        400,
                        {"ok": False, "error": "invalid_content_length", "message": "Valid Content-Length is required."},
                    )
                    return
                idx_raw = (query.get("index") or [""])[0]
                code, resp, consumed = app.clips.store_chunk(
                    m_clip_chunk.group(1),
                    idx_raw,
                    self.headers.get("Content-Type") or "",
                    cl_vals[0],
                    self.rfile,
                )
                if consumed:
                    self._request_body_consumed = True
                else:
                    self.close_connection = True
                self._send_json(code, resp)
                return

            m_clip_complete = _RE_CLIP_UPLOAD_COMPLETE.fullmatch(path)
            if m_clip_complete and method == "POST":
                if not self._check_csrf(sess):
                    return
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.clips.complete_upload(m_clip_complete.group(1))
                self._send_json(code, resp)
                return

            m_clip_id = _RE_CLIP_UPLOAD_ID.fullmatch(path)
            if m_clip_id:
                if method in ("GET", "HEAD"):
                    code, resp = app.clips.get_upload_status(m_clip_id.group(1))
                    self._send_json(code, resp)
                    return
                if method == "DELETE":
                    if not self._check_csrf(sess):
                        return
                    code, resp = app.clips.abort_upload(m_clip_id.group(1))
                    self._send_json(code, resp)
                    return

            if path == "/api/aux/clips/render" and method == "POST":
                if not self._check_csrf(sess):
                    return
                body, err_code, err_msg = self._read_json_body(max_bytes=6 * 1024 * 1024)
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.clips.render_clip(body)
                self._send_json(code, resp)
                return

            if path == "/api/aux/clips/coach" and method == "POST":
                if not self._check_csrf(sess):
                    return
                body, err_code, err_msg = self._read_json_body(max_bytes=16 * 1024)
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.clips.coach_clip(body)
                self._send_json(code, resp)
                return

            # R32 Direct YouTube OAuth 2.0 (PKCE S256) & Resumable 8 MiB Upload
            if path == "/api/aux/youtube/oauth/status" and method in ("GET", "HEAD"):
                self._send_json(200, app.youtube_pub.get_status())
                return

            if path == "/api/aux/youtube/oauth/start" and method == "POST":
                if not self._check_csrf(sess):
                    return
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.youtube_pub.start_oauth(str(sess["session_id"]))
                self._send_json(code, resp)
                return

            if path == "/api/aux/youtube/oauth/disconnect" and method == "POST":
                if not self._check_csrf(sess):
                    return
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.youtube_pub.disconnect(str(sess["session_id"]))
                self._send_json(code, resp)
                return

            if path == "/api/aux/youtube/upload" and method == "POST":
                if not self._check_csrf(sess):
                    return
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.youtube_pub.upload_video(body)
                self._send_json(code, resp)
                return

            # R21-B Server-Side Read-Only Takeout ZIP Verifier (<=8 MiB raw application/zip, separate Semaphore(1))
            if path == "/api/aux/takeout/verify" and method == "POST":
                if not self._check_csrf(sess):
                    self.close_connection = True
                    return
                if self.headers.get("Transfer-Encoding") is not None:
                    self.close_connection = True
                    self._send_json(400, {"ok": False, "error": "transfer_encoding_not_supported", "message": "Transfer-Encoding is not supported."})
                    return
                ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
                if ctype != "application/zip":
                    self.close_connection = True
                    self._send_json(400, {"ok": False, "error": "zip_required", "message": "Upload a .zip file with Content-Type: application/zip."})
                    return
                cl_raw = (self.headers.get("Content-Length") or "").strip()
                try:
                    cl_len = int(cl_raw)
                except ValueError:
                    self.close_connection = True
                    self._send_json(400, {"ok": False, "error": "invalid_content_length", "message": "Valid Content-Length header is required."})
                    return
                if cl_len <= 0:
                    self.close_connection = True
                    self._send_json(400, {"ok": False, "error": "empty_upload", "message": "Backup ZIP upload is empty."})
                    return
                if cl_len > MAX_VERIFY_UPLOAD_BYTES:
                    self.close_connection = True
                    self._send_json(
                        413,
                        {
                            "ok": False,
                            "error": "payload_too_large",
                            "message": "Backup ZIP exceeds the 8 MiB server verify limit. Use Check My Backup in your browser for larger files.",
                        },
                    )
                    return

                if not app.takeout_verifier.acquire_slot():
                    self.close_connection = True
                    self._send_json(
                        429,
                        {
                            "ok": False,
                            "error": "verify_busy",
                            "message": "Another backup check is already running. Try again in a moment.",
                        },
                    )
                    return

                tmp_path: Optional[Path] = None
                try:
                    tmp_dir = app.vault.media_dir.parent / "tmp"
                    tmp_dir.mkdir(parents=True, exist_ok=True)
                    try:
                        os.chmod(tmp_dir, 0o700)
                    except OSError:
                        pass
                    tfd, tname = tempfile.mkstemp(prefix="aux_verify_", suffix=".zip", dir=str(tmp_dir))
                    tmp_path = Path(tname)
                    try:
                        os.chmod(tmp_path, 0o600)
                    except OSError:
                        pass
                    remaining = cl_len
                    with os.fdopen(tfd, "wb") as tfp:
                        while remaining > 0:
                            chunk = self.rfile.read(min(VERIFY_CHUNK_BYTES, remaining))
                            if not chunk:
                                break
                            tfp.write(chunk)
                            remaining -= len(chunk)
                    if remaining != 0:
                        self.close_connection = True
                        self._send_json(400, {"ok": False, "error": "truncated_upload", "message": "Backup ZIP upload was truncated."})
                        return
                    self._request_body_consumed = True
                    vcode, vresp = app.takeout_verifier.verify_zip_path(tmp_path)
                    try:
                        if tmp_path.exists() or tmp_path.is_symlink():
                            tmp_path.unlink()
                    except OSError:
                        pass
                    self._send_json(vcode, vresp)
                finally:
                    app.takeout_verifier.release_slot()
                    if tmp_path is not None:
                        try:
                            if tmp_path.exists() or tmp_path.is_symlink():
                                tmp_path.unlink()
                        except OSError:
                            pass
                return

            # R21-C Vault Favorites Pin / Unpin (max 5, <=256 MiB total)
            m_vpin = _RE_VAULT_PIN_ACTION.fullmatch(path)
            if m_vpin and method == "POST":
                if not self._check_csrf(sess):
                    return
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                if m_vpin.group(2) == "pin":
                    code, resp = app.vault.pin_item(m_vpin.group(1))
                else:
                    confirm_q = ((query.get("confirm") or [""])[0]).strip().lower() in ("1", "true", "yes")
                    code, resp = app.vault.unpin_item(m_vpin.group(1), body, confirmed_query=confirm_q)
                self._send_json(code, resp)
                return

            # R19-C Kid-Safe Takeout ZIP ("Download All My Stuff")
            if path == "/api/aux/takeout" and method == "POST":
                if not self._check_csrf(sess):
                    return
                code, tmp_zip, zip_name, err_code, err_msg, meta = app.takeout.build_takeout_file()
                if code != 200 or tmp_zip is None:
                    self._send_json(
                        code,
                        {"ok": False, "error": err_code or "takeout_failed", "message": err_msg},
                    )
                    return
                self._serve_temp_file_and_cleanup(
                    tmp_zip,
                    "application/zip",
                    disposition=f'attachment; filename="{zip_name}"',
                    extra_headers={
                        "X-Takeout-Exported-Files": str(meta.get("exported_files", 0)),
                        "X-Takeout-Skipped-Files": str(meta.get("skipped_files", 0)),
                    },
                )
                return

            # R23-D MyCraft 'Remember for next time' sticky note (meta key world_next_time_note)
            if path == "/api/aux/world/next-note":
                if method == "GET":
                    self._send_json(200, app.world_journal.get_next_note())
                    return
                if method == "PUT":
                    if not self._check_csrf(sess):
                        return
                    body, err_code, err_msg = self._read_json_body()
                    if body is None:
                        self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                        return
                    code, resp = app.world_journal.set_next_note(body)
                    self._send_json(code, resp)
                    return
                if method == "DELETE":
                    if not self._check_csrf(sess):
                        return
                    code, resp = app.world_journal.clear_next_note()
                    self._send_json(code, resp)
                    return

            # R11-A MyCraft World Journal & Base Coords Timeline (local SQLite only)
            if path == "/api/aux/world/coords":
                if method == "GET":
                    tag_q = (query.get("tag") or [None])[0]
                    dim_q = (query.get("dimension") or [None])[0]
                    hist_q = ((query.get("include_history") or [""])[0]).strip().lower() in ("1", "true", "yes")
                    arch_q = ((query.get("include_archived") or [""])[0]).strip().lower() in ("1", "true", "yes")
                    self._send_json(
                        200,
                        app.world_journal.list_coords(
                            tag=tag_q,
                            dimension=dim_q,
                            include_history=hist_q,
                            include_archived=arch_q,
                        ),
                    )
                    return
                if method == "POST":
                    if not self._check_csrf(sess):
                        return
                    body, err_code, err_msg = self._read_json_body()
                    if body is None:
                        self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                        return
                    code, resp = app.world_journal.create_coord(body)
                    self._send_json(code, resp)
                    return

            m_wcg = _RE_WORLD_COORD_GROUP.fullmatch(path)
            if m_wcg and method == "PUT":
                if not self._check_csrf(sess):
                    return
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.world_journal.update_coord(m_wcg.group(1), body)
                self._send_json(code, resp)
                return

            m_wca = _RE_WORLD_COORD_ACTION.fullmatch(path)
            if m_wca and method == "POST":
                if not self._check_csrf(sess):
                    return
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                confirm_q = ((query.get("confirm") or [""])[0]).strip().lower() in ("1", "true", "yes")
                code, resp = app.world_journal.set_archived_state(
                    m_wca.group(1),
                    body,
                    archive=(m_wca.group(2) == "archive"),
                    confirmed_query=confirm_q,
                )
                self._send_json(code, resp)
                return

            # R35 Attach Rendered Clip Studio Video to YouTube Project
            m_yt_attach = _RE_YT_PROJECT_ATTACH_VIDEO.fullmatch(path)
            if m_yt_attach and method == "POST":
                if not self._check_csrf(sess):
                    return
                body, err_code, err_msg = self._read_json_body(max_bytes=4096)
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.youtube.attach_video(m_yt_attach.group(1), body)
                self._send_json(code, resp)
                return

            m_yt_detach = _RE_YT_PROJECT_DETACH_VIDEO.fullmatch(path)
            if m_yt_detach and method == "POST":
                if not self._check_csrf(sess):
                    return
                body, err_code, err_msg = self._read_json_body(max_bytes=4096)
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.youtube.detach_video(m_yt_detach.group(1))
                self._send_json(code, resp)
                return

            # R11-D YouTube Chapter Timestamps Validator
            m_yt_chap = _RE_YT_PROJECT_CHAPTERS.fullmatch(path)
            if m_yt_chap and method == "POST":
                if not self._check_csrf(sess):
                    return
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.youtube.save_validated_chapters(m_yt_chap.group(1), body)
                self._send_json(code, resp)
                return

            # R9-F Pin Episode Idea -> isolated youtube_channel (:18643) layer
            if path == "/api/aux/youtube/pin-idea" and method == "POST":
                if not self._check_csrf(sess):
                    return
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.youtube.pin_episode_idea(body)
                self._send_json(code, resp)
                return

            m_yt_pin = _RE_YT_PIN_IDEA_ID.fullmatch(path)
            if m_yt_pin and method == "DELETE":
                if not self._check_csrf(sess):
                    return
                confirm_q = ((query.get("confirm") or [""])[0]).strip().lower()
                confirmed = confirm_q in ("true", "1", "yes")
                if not confirmed:
                    body, err_code, err_msg = self._read_json_body()
                    if body is None:
                        self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                        return
                    confirmed = body.get("confirm") is True
                code, resp = app.youtube.forget_episode_idea(m_yt_pin.group(1), confirmed=confirmed)
                self._send_json(code, resp)
                return

            if path == "/api/aux/youtube/continuity" and method == "GET":
                pid_q = (query.get("project_id") or [None])[0]
                facts = app.youtube.get_continuity_facts(project_id=pid_q)
                self._send_json(200, {"ok": True, "facts": facts, "max_facts": 5, "max_chars": 1200})
                return

            if path == "/api/aux/youtube/projects":
                if method == "GET":
                    self._send_json(200, app.youtube.list_projects())
                    return
                if method == "POST":
                    body, err_code, err_msg = self._read_json_body()
                    if body is None:
                        self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                        return
                    code, resp = app.youtube.create_project(body)
                    self._send_json(code, resp)
                    return

            if path == "/api/aux/youtube/plan" and method == "POST":
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.youtube.generate_plan(body, llm_fn=app.brain.call_best_llm_text)
                self._send_json(code, resp)
                return

            m_yt_drop = _RE_YT_DROP_KIT.fullmatch(path)
            if m_yt_drop and method == "POST":
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.youtube.prepare_drop_kit(m_yt_drop.group(1), body, async_run=True)
                self._send_json(code, resp)
                return

            m_yt_drop_zip = _RE_YT_DROP_KIT_ZIP.fullmatch(path)
            if m_yt_drop_zip and method in ("GET", "HEAD"):
                song_q = (query.get("song_id") or [None])[0]
                cover_q = (query.get("cover_id") or [None])[0]
                disc_q = (query.get("disc_slot") or [None])[0]
                code, tmp_zip, zip_name, err_code, err_msg, meta = app.youtube.build_drop_kit_file(
                    m_yt_drop_zip.group(1),
                    song_id=song_q,
                    cover_id=cover_q,
                    disc_slot=disc_q,
                )
                if code != 200 or tmp_zip is None:
                    resp_err: Dict[str, Any] = {
                        "ok": False,
                        "error": err_code or "drop_kit_failed",
                        "message": err_msg,
                    }
                    if err_code == "invalid_disc":
                        resp_err["allowed_discs"] = list(DISC_SLOT_ORDER)
                    self._send_json(code, resp_err)
                    return
                extra = {
                    "X-Drop-Kit-Entries": str(meta.get("entry_count", 0)),
                }
                self._serve_temp_file_and_cleanup(
                    tmp_zip,
                    "application/zip",
                    disposition=f'attachment; filename="{zip_name}"',
                    extra_headers=extra,
                )
                return

            m_yt_kit = _RE_YT_PROJECT_KIT.fullmatch(path)
            if m_yt_kit and method in ("GET", "HEAD"):
                code, data, zip_name, err = app.youtube.build_kit_zip(m_yt_kit.group(1))
                if code != 200 or data is None:
                    self._send_json(code, {"ok": False, "error": "kit_failed", "message": err})
                    return
                self._send_bytes(
                    200,
                    data,
                    "application/zip",
                    disposition=f'attachment; filename="{zip_name}"',
                    is_api=True,
                )
                return

            m_yt_id = _RE_YT_PROJECT_ID.fullmatch(path)
            if m_yt_id:
                if method == "PATCH":
                    body, err_code, err_msg = self._read_json_body()
                    if body is None:
                        self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                        return
                    code, resp = app.youtube.update_project(m_yt_id.group(1), body)
                    self._send_json(code, resp)
                    return
                if method == "DELETE":
                    code, resp = app.youtube.delete_project(m_yt_id.group(1))
                    self._send_json(code, resp)
                    return

            # MyCraft endpoints
            if path == "/api/aux/worlds" and method == "GET":
                self._send_json(200, app.minecraft.get_worlds_status())
                return

            if path == "/api/aux/friends" and method == "GET":
                self._send_json(200, app.minecraft.list_friends())
                return

            if path == "/api/aux/friends/intents" and method == "POST":
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.minecraft.create_friend_intent(body)
                self._send_json(code, resp)
                return

            if path == "/api/aux/friends/confirm" and method == "POST":
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.minecraft.confirm_friend_intent(body)
                self._send_json(code, resp)
                return

            if path == "/api/aux/rescue/intents" and method == "POST":
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.minecraft.create_rescue_intent(body)
                self._send_json(code, resp)
                return

            if path == "/api/aux/rescue/confirm" and method == "POST":
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.minecraft.confirm_rescue_intent(body)
                self._send_json(code, resp)
                return

            if path == "/api/aux/tickets" and method == "GET":
                self._send_json(200, app.minecraft.list_tickets())
                return

            if path == "/api/aux/tickets/intents" and method == "POST":
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.minecraft.create_ticket_intent(body)
                self._send_json(code, resp)
                return

            if path == "/api/aux/tickets/confirm" and method == "POST":
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.minecraft.confirm_ticket_intent(body)
                self._send_json(code, resp)
                return

            if path == "/api/aux/mycraft/quest-idea" and method == "POST":
                body, err_code, err_msg = self._read_json_body()
                if body is None:
                    self._send_json(err_code, {"ok": False, "error": "bad_request", "message": err_msg})
                    return
                code, resp = app.minecraft.generate_quest_idea(body)
                self._send_json(code, resp)
                return

            self._send_json(404, {"ok": False, "error": "not_found"})

        def do_GET(self) -> None:
            self._handle_request()

        def do_HEAD(self) -> None:
            self._handle_request()

        def do_POST(self) -> None:
            self._handle_request()

        def do_PUT(self) -> None:
            self._handle_request()

        def do_PATCH(self) -> None:
            self._handle_request()

        def do_DELETE(self) -> None:
            self._handle_request()

    return AuxRequestHandler


def create_server(cfg: Optional[AuxConfig] = None, *, start_reaper: bool = True) -> Tuple[ThreadingHTTPServer, AuxApp]:
    conf = cfg or load_config()
    if conf.bind_host not in LOOPBACK_HOSTS:
        raise ValueError(f"Refusing non-loopback bind_host: {conf.bind_host!r}")
    app = AuxApp(conf, start_reaper=start_reaper)
    server = ThreadingHTTPServer((conf.bind_host, conf.bind_port), make_handler(app))
    server.daemon_threads = True
    return server, app


def main() -> int:
    cfg = load_config()
    server, app = create_server(cfg, start_reaper=True)
    try:
        app.memory.ensure_layers_seeded()
    except Exception:
        pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.close()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
