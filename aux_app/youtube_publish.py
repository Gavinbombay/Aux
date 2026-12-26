"""Round 32 Direct YouTube OAuth 2.0 (PKCE S256) and Resumable 8 MiB Video Upload."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import stat
import threading
import time
from typing import Any, Callable, Dict, Optional, Tuple
import urllib.error
from urllib.parse import quote, unquote, urlencode, urlsplit
import urllib.request

from .config import AuxConfig
from .db import utc_now_iso
from .safety import check_kid_safe
from .vault import FILENAME_BY_FORMAT, NON_AUDIO_CATEGORIES, VIDEO_CATEGORIES, MediaVault, open_regular_nofollow

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
YOUTUBE_UPLOAD_INIT_URL = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status"
YOUTUBE_THUMBNAIL_SET_URL = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"
YOUTUBE_UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"

OAUTH_STATE_TTL_SECS = 600
MAX_PENDING_STATES = 64
TOKEN_REFRESH_MARGIN_SECS = 60
UPLOAD_CHUNK_BYTES = 8 * 1024 * 1024
MAX_UPLOAD_VIDEO_BYTES = 256 * 1024 * 1024
MAX_THUMBNAIL_BYTES = 2 * 1024 * 1024
MAX_TITLE_CHARS = 100
MAX_DESCRIPTION_CHARS = 5000

VALID_PRIVACY_STATUSES = frozenset({"private", "unlisted", "public"})
_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,32}$")
_RANGE_ACK_RE = re.compile(r"^bytes=0-(\d+)$")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SINGLE_LINE_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_IP_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_UNIX_PATH_RE = re.compile(r"/(?:home|srv|etc|var|tmp|opt|usr|root)/[^\s\"']*")

HttpTransport = Callable[[str, str, Dict[str, str], Optional[bytes], float], Tuple[int, Dict[str, str], bytes]]


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse ALL automatic HTTP 3xx redirects so callers enforce strict allowlists and handle 308 explicitly."""

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirectHandler())


def _default_http_transport(
    method: str,
    url: str,
    headers: Dict[str, str],
    body: Optional[bytes],
    timeout: float,
) -> Tuple[int, Dict[str, str], bytes]:
    req = urllib.request.Request(url, data=body, headers=dict(headers), method=method)
    try:
        with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
            resp_hdrs = {k.lower(): v for k, v in resp.headers.items()}
            return int(resp.status), resp_hdrs, resp.read(262144)
    except urllib.error.HTTPError as exc:
        resp_hdrs = {k.lower(): v for k, v in (exc.headers.items() if exc.headers else [])}
        try:
            raw = exc.read(65536)
        except Exception:
            raw = b""
        return int(exc.code), resp_hdrs, raw


def _validate_outbound_url(url: str, kind: str) -> bool:
    """Strictly validate outbound Google/YouTube URLs against exact host/path allowlists (zero SSRF)."""
    if not url or len(url) > 4096 or any(ch in url for ch in ("\r", "\n", "\x00", " ", "\\")):
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if parts.scheme != "https":
        return False
    if parts.username is not None or parts.password is not None:
        return False
    try:
        port = parts.port
    except ValueError:
        return False
    if port not in (None, 443):
        return False
    host = (parts.hostname or "").lower()
    path = parts.path or ""
    decoded_once = unquote(path)
    decoded_twice = unquote(decoded_once)
    for cand in (path, decoded_once, decoded_twice):
        if ".." in cand or "\\" in cand or any(ch in cand for ch in ("\r", "\n", "\x00")):
            return False

    if kind == "token":
        return host == "oauth2.googleapis.com" and path == "/token"
    if kind == "revoke":
        return host == "oauth2.googleapis.com" and path == "/revoke"
    if kind == "upload_init":
        return host == "www.googleapis.com" and path == "/upload/youtube/v3/videos"
    if kind == "upload_session":
        return host == "www.googleapis.com" and path.startswith("/upload/youtube/v3/")
    if kind == "thumbnail":
        return host == "www.googleapis.com" and path == "/upload/youtube/v3/thumbnails/set"
    return False


def compute_pkce_s256_challenge(code_verifier: str) -> str:
    """Compute RFC 7636 S256 base64url no-pad PKCE code_challenge."""
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _scrub_upload_title(raw: str) -> str:
    txt = str(raw or "")
    txt = txt.replace("\u2014", "-").replace("\u2013", "-")
    txt = _SINGLE_LINE_CTRL_RE.sub(" ", txt)
    txt = _IP_RE.sub("", txt)
    txt = _UNIX_PATH_RE.sub("", txt)
    txt = " ".join(txt.split()).strip()
    return txt[:MAX_TITLE_CHARS]


def _scrub_upload_description(raw: str) -> str:
    txt = str(raw or "")
    txt = txt.replace("\u2014", "-").replace("\u2013", "-")
    txt = txt.replace("\r\n", "\n").replace("\r", "\n")
    txt = _CONTROL_RE.sub("", txt)
    txt = _IP_RE.sub("", txt)
    txt = _UNIX_PATH_RE.sub("", txt)
    lines = [line.rstrip() for line in txt.split("\n")]
    return "\n".join(lines).strip()[:MAX_DESCRIPTION_CHARS]


def _read_json_nofollow(path: Path, max_bytes: int = 65536) -> Optional[Dict[str, Any]]:
    if path.is_symlink() or not path.exists():
        return None
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(path), flags)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size <= 0 or st.st_size > max_bytes:
            return None
        with os.fdopen(fd, "rb") as fp:
            fd = -1
            raw = fp.read(max_bytes)
        parsed = json.loads(raw.decode("utf-8"))
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        return None


def _write_json_0600_atomic(path: Path, payload: Dict[str, Any]) -> None:
    if path.is_symlink():
        raise OSError("Refusing to write to symlinked token file.")
    parent = path.parent
    parent.mkdir(parents=True, exist_ok=True)
    tmp_path = parent / f".{path.name}.{secrets.token_hex(6)}.tmp"
    raw = json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(str(tmp_path), flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as fp:
            fd = -1
            fp.write(raw)
            fp.flush()
            try:
                os.fsync(fp.fileno())
            except OSError:
                pass
        os.replace(str(tmp_path), str(path))
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    except Exception:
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
        raise


def _unlink_regular_nofollow(path: Path) -> bool:
    if path.is_symlink() or not path.exists():
        return False
    try:
        st = os.lstat(str(path))
        if not stat.S_ISREG(st.st_mode):
            return False
        path.unlink()
        return True
    except OSError:
        return False


class YouTubePublisher:
    def __init__(
        self,
        cfg: AuxConfig,
        vault: MediaVault,
        *,
        transport: Optional[HttpTransport] = None,
    ):
        self.cfg = cfg
        self.vault = vault
        self._transport: HttpTransport = transport or _default_http_transport
        self._state_lock = threading.Lock()
        self._token_lock = threading.Lock()
        self._upload_sem = threading.Semaphore(1)
        self._pending_states: Dict[str, Dict[str, Any]] = {}

    def _load_oauth_config(self) -> Optional[Dict[str, Any]]:
        doc = _read_json_nofollow(self.cfg.youtube_oauth_file)
        if not doc:
            return None
        # Support either flat {client_id, client_secret, allow_public} or Google Cloud Console {"web": {...}}
        src = doc.get("web") if isinstance(doc.get("web"), dict) else doc
        client_id = str(src.get("client_id") or "").strip()
        client_secret = str(src.get("client_secret") or "").strip()
        if not client_id or not client_secret:
            return None
        allow_public = (doc.get("allow_public") is True) or (src.get("allow_public") is True)
        return {
            "client_id": client_id,
            "client_secret": client_secret,
            "allow_public": allow_public,
        }

    def _load_tokens(self) -> Optional[Dict[str, Any]]:
        with self._token_lock:
            doc = _read_json_nofollow(self.cfg.youtube_tokens_file)
            if not doc:
                return None
            if not str(doc.get("access_token") or "").strip() and not str(doc.get("refresh_token") or "").strip():
                return None
            return doc

    def _save_tokens(self, tokens: Dict[str, Any]) -> None:
        with self._token_lock:
            _write_json_0600_atomic(self.cfg.youtube_tokens_file, tokens)

    def _call_http(
        self,
        kind: str,
        method: str,
        url: str,
        headers: Dict[str, str],
        body: Optional[bytes] = None,
        *,
        timeout: float = 15.0,
        allow_308: bool = False,
    ) -> Tuple[int, Dict[str, str], bytes, str]:
        """Execute outbound HTTP strictly on allowlisted Google/YouTube URLs with zero automatic redirects."""
        if not _validate_outbound_url(url, kind):
            return 0, {}, b"", "invalid_outbound_url"
        try:
            status, resp_hdrs, resp_body = self._transport(method, url, headers, body, timeout)
        except Exception:
            return 0, {}, b"", "transport_error"
        norm_hdrs = {str(k).lower(): str(v) for k, v in (resp_hdrs or {}).items()}
        if 300 <= status < 400:
            if allow_308 and status == 308:
                return status, norm_hdrs, resp_body, ""
            return status, norm_hdrs, b"", "redirect_blocked"
        return status, norm_hdrs, resp_body, ""

    def _prune_states_locked(self, now_ts: int) -> None:
        expired = [k for k, v in self._pending_states.items() if int(v.get("expires_at") or 0) <= now_ts]
        for k in expired:
            self._pending_states.pop(k, None)
        while len(self._pending_states) >= MAX_PENDING_STATES:
            oldest_k = min(self._pending_states, key=lambda k: int(self._pending_states[k].get("created_at") or 0))
            self._pending_states.pop(oldest_k, None)

    def get_status(self) -> Dict[str, Any]:
        oauth_cfg = self._load_oauth_config()
        tok = self._load_tokens()
        configured = oauth_cfg is not None
        connected = configured and (tok is not None)
        allow_public = bool(oauth_cfg and oauth_cfg["allow_public"] is True)

        channel_title: Optional[str] = None
        channel_handle: Optional[str] = None
        last_upload: Optional[Dict[str, Any]] = None
        if connected and tok is not None:
            raw_ct = str(tok.get("channel_title") or "").strip()
            channel_title = raw_ct[:100] if raw_ct else None
            raw_ch = str(tok.get("channel_handle") or "").strip()
            channel_handle = raw_ch[:64] if raw_ch else None
            lu = tok.get("last_upload")
            if isinstance(lu, dict) and str(lu.get("video_id") or "").strip():
                last_upload = {
                    "video_id": str(lu.get("video_id") or "")[:32],
                    "title": str(lu.get("title") or "")[:100],
                    "privacy_status": str(lu.get("privacy_status") or "private"),
                    "uploaded_at": str(lu.get("uploaded_at") or ""),
                    "thumbnail_attached": bool(lu.get("thumbnail_attached", False)),
                }

        return {
            "ok": True,
            "configured": configured,
            "connected": connected,
            "allow_public": allow_public,
            "channel_title": channel_title,
            "channel_handle": channel_handle,
            "last_upload": last_upload,
        }

    def start_oauth(self, session_id: str, *, now_ts: Optional[int] = None) -> Tuple[int, Dict[str, Any]]:
        oauth_cfg = self._load_oauth_config()
        if oauth_cfg is None:
            return 409, {
                "ok": False,
                "error": "youtube_not_configured",
                "message": "Ask a parent to finish the YouTube setup file on the server first!",
            }
        ts = int(now_ts if now_ts is not None else time.time())
        code_verifier = secrets.token_urlsafe(48)
        code_challenge = compute_pkce_s256_challenge(code_verifier)
        state = secrets.token_urlsafe(32)

        with self._state_lock:
            self._prune_states_locked(ts)
            self._pending_states[state] = {
                "session_id": str(session_id),
                "code_verifier": code_verifier,
                "created_at": ts,
                "expires_at": ts + OAUTH_STATE_TTL_SECS,
            }

        params = urlencode(
            {
                "client_id": oauth_cfg["client_id"],
                "redirect_uri": self.cfg.youtube_redirect_uri,
                "response_type": "code",
                "scope": YOUTUBE_UPLOAD_SCOPE,
                "access_type": "offline",
                "prompt": "consent",
                "state": state,
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
            }
        )
        return 200, {"ok": True, "auth_url": f"{GOOGLE_AUTH_URL}?{params}"}

    def handle_callback(
        self,
        session_id: Optional[str],
        query: Dict[str, Any],
        *,
        now_ts: Optional[int] = None,
    ) -> str:
        """Process Google OAuth callback and return a closed-enum redirect location (zero raw Google error echo)."""
        if not session_id:
            return "/?tab=youtube&yt_oauth=session_expired"

        ts = int(now_ts if now_ts is not None else time.time())
        raw_state = (query.get("state") or [""])[0].strip() if isinstance(query.get("state"), list) else str(query.get("state") or "").strip()
        if not raw_state or len(raw_state) > 256:
            return "/?tab=youtube&yt_oauth=error_state"

        matched_entry: Optional[Dict[str, Any]] = None
        with self._state_lock:
            self._prune_states_locked(ts)
            matched_key: Optional[str] = None
            for k in list(self._pending_states.keys()):
                if hmac.compare_digest(k, raw_state):
                    matched_key = k
                    break
            if matched_key is not None:
                matched_entry = self._pending_states.pop(matched_key, None)

        if matched_entry is None:
            return "/?tab=youtube&yt_oauth=error_state"
        if int(matched_entry.get("expires_at") or 0) <= ts:
            return "/?tab=youtube&yt_oauth=error_state"
        if not hmac.compare_digest(str(matched_entry.get("session_id") or ""), str(session_id)):
            return "/?tab=youtube&yt_oauth=error_state"

        raw_err = (query.get("error") or [""])[0].strip() if isinstance(query.get("error"), list) else str(query.get("error") or "").strip()
        if raw_err:
            return "/?tab=youtube&yt_oauth=error_denied"

        raw_code = (query.get("code") or [""])[0].strip() if isinstance(query.get("code"), list) else str(query.get("code") or "").strip()
        if not raw_code or len(raw_code) > 2048:
            return "/?tab=youtube&yt_oauth=error_exchange"

        oauth_cfg = self._load_oauth_config()
        if oauth_cfg is None:
            return "/?tab=youtube&yt_oauth=error_exchange"

        form_body = urlencode(
            {
                "code": raw_code,
                "client_id": oauth_cfg["client_id"],
                "client_secret": oauth_cfg["client_secret"],
                "redirect_uri": self.cfg.youtube_redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": str(matched_entry["code_verifier"]),
            }
        ).encode("utf-8")

        status, _hdrs, resp_bytes, err = self._call_http(
            "token",
            "POST",
            GOOGLE_TOKEN_URL,
            {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
            form_body,
            timeout=15.0,
        )
        if err or status != 200:
            return "/?tab=youtube&yt_oauth=error_exchange"

        try:
            tok_resp = json.loads(resp_bytes.decode("utf-8", errors="replace"))
        except ValueError:
            return "/?tab=youtube&yt_oauth=error_exchange"
        if not isinstance(tok_resp, dict):
            return "/?tab=youtube&yt_oauth=error_exchange"

        access_token = str(tok_resp.get("access_token") or "").strip()
        if not access_token:
            return "/?tab=youtube&yt_oauth=error_exchange"
        existing = self._load_tokens() or {}
        refresh_token = str(tok_resp.get("refresh_token") or existing.get("refresh_token") or "").strip()
        try:
            expires_in = max(60, min(86400, int(tok_resp.get("expires_in") or 3600)))
        except (TypeError, ValueError):
            expires_in = 3600

        token_doc = {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "expires_at": ts + expires_in,
            "scope": str(tok_resp.get("scope") or YOUTUBE_UPLOAD_SCOPE),
            "connected_at": utc_now_iso(ts),
            "channel_title": existing.get("channel_title"),
            "channel_handle": existing.get("channel_handle"),
            "last_upload": existing.get("last_upload"),
        }
        try:
            self._save_tokens(token_doc)
        except OSError:
            return "/?tab=youtube&yt_oauth=error_exchange"
        return "/?tab=youtube&yt_oauth=connected"

    def disconnect(self, session_id: Optional[str] = None) -> Tuple[int, Dict[str, Any]]:
        tok = self._load_tokens()
        revoked = False
        if tok is not None:
            revoke_tok = str(tok.get("refresh_token") or tok.get("access_token") or "").strip()
            if revoke_tok:
                body = urlencode({"token": revoke_tok}).encode("utf-8")
                status, _hdrs, _raw, err = self._call_http(
                    "revoke",
                    "POST",
                    GOOGLE_REVOKE_URL,
                    {"Content-Type": "application/x-www-form-urlencoded"},
                    body,
                    timeout=4.0,
                )
                revoked = (not err) and (status == 200)

        with self._token_lock:
            _unlink_regular_nofollow(self.cfg.youtube_tokens_file)

        if session_id:
            with self._state_lock:
                drop = [k for k, v in self._pending_states.items() if hmac.compare_digest(str(v.get("session_id") or ""), str(session_id))]
                for k in drop:
                    self._pending_states.pop(k, None)

        return 200, {"ok": True, "connected": False, "revoked": revoked}

    def _ensure_valid_access_token(
        self,
        oauth_cfg: Dict[str, Any],
        tok: Dict[str, Any],
        *,
        force_refresh: bool = False,
        now_ts: Optional[int] = None,
    ) -> Tuple[bool, Optional[Dict[str, Any]], str]:
        ts = int(now_ts if now_ts is not None else time.time())
        access_token = str(tok.get("access_token") or "").strip()
        exp_at = int(tok.get("expires_at") or 0)
        if not force_refresh and access_token and exp_at > (ts + TOKEN_REFRESH_MARGIN_SECS):
            return True, tok, ""

        refresh_token = str(tok.get("refresh_token") or "").strip()
        if not refresh_token:
            return False, None, "token_expired"

        form_body = urlencode(
            {
                "client_id": oauth_cfg["client_id"],
                "client_secret": oauth_cfg["client_secret"],
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            }
        ).encode("utf-8")
        status, _hdrs, resp_bytes, err = self._call_http(
            "token",
            "POST",
            GOOGLE_TOKEN_URL,
            {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
            form_body,
            timeout=15.0,
        )
        if err or status != 200:
            return False, None, "token_expired"
        try:
            data = json.loads(resp_bytes.decode("utf-8", errors="replace"))
        except ValueError:
            return False, None, "token_expired"
        new_access = str(data.get("access_token") or "").strip() if isinstance(data, dict) else ""
        if not new_access:
            return False, None, "token_expired"
        try:
            expires_in = max(60, min(86400, int(data.get("expires_in") or 3600)))
        except (TypeError, ValueError):
            expires_in = 3600
        updated = dict(tok)
        updated["access_token"] = new_access
        updated["expires_at"] = ts + expires_in
        if data.get("refresh_token"):
            updated["refresh_token"] = str(data["refresh_token"]).strip()
        try:
            self._save_tokens(updated)
        except OSError:
            return False, None, "token_save_failed"
        return True, updated, ""

    def _is_quota_error(self, resp_bytes: bytes) -> bool:
        try:
            txt = resp_bytes.decode("utf-8", errors="replace").lower()
        except Exception:
            return False
        return "quotaexceeded" in txt or "uploadlimitexceeded" in txt

    def upload_video(self, body: Dict[str, Any], *, now_ts: Optional[int] = None) -> Tuple[int, Dict[str, Any]]:
        if not self._upload_sem.acquire(blocking=False):
            return 429, {
                "ok": False,
                "error": "upload_busy",
                "message": "Another YouTube upload is already running. Wait for it to finish!",
            }
        video_fd = -1
        try:
            ts = int(now_ts if now_ts is not None else time.time())
            oauth_cfg = self._load_oauth_config()
            if oauth_cfg is None:
                return 409, {
                    "ok": False,
                    "error": "youtube_not_configured",
                    "message": "Ask a parent to finish the YouTube setup file first!",
                }
            tok = self._load_tokens()
            if tok is None:
                return 409, {
                    "ok": False,
                    "error": "youtube_not_connected",
                    "message": "Connect your YouTube account before uploading!",
                }

            privacy = str(body.get("privacy_status") or "private").strip().lower()
            if privacy not in VALID_PRIVACY_STATUSES:
                return 400, {
                    "ok": False,
                    "error": "invalid_privacy_status",
                    "message": "Privacy must be private, unlisted, or public.",
                }
            if privacy == "public" and oauth_cfg["allow_public"] is not True:
                return 403, {
                    "ok": False,
                    "error": "public_upload_locked",
                    "message": "Public uploads are locked for safety. Upload as Private or Unlisted, or ask a parent to unlock Public.",
                }

            title = _scrub_upload_title(str(body.get("title") or ""))
            if not title:
                return 400, {"ok": False, "error": "missing_title", "message": "Give your video a title first!"}
            t_safe = check_kid_safe(title, check_minecraft_cmd=False)
            if not t_safe.allowed:
                return 400, {"ok": False, "error": "unsafe_title", "message": t_safe.message}

            description = _scrub_upload_description(str(body.get("description") or ""))
            if description:
                d_safe = check_kid_safe(description, check_minecraft_cmd=False)
                if not d_safe.allowed:
                    return 400, {"ok": False, "error": "unsafe_description", "message": d_safe.message}

            video_vault_id = str(body.get("video_vault_id") or "").strip()
            if not video_vault_id:
                return 400, {"ok": False, "error": "missing_video_vault_id", "message": "Pick a video from your Vault to upload!"}

            vrow = self.vault.get_item_row(video_vault_id, now_ts=ts)
            if not vrow:
                return 404, {"ok": False, "error": "video_not_found", "message": "That video was not found in your Vault."}
            if str(vrow["category"]) in NON_AUDIO_CATEGORIES:
                return 400, {"ok": False, "error": "not_a_video", "message": "Pick an MP4 video file to upload to YouTube."}

            opened_v = open_regular_nofollow(self.vault.media_dir, str(vrow["rel_dir"]), FILENAME_BY_FORMAT["mp4"])
            if opened_v is None:
                return 404, {"ok": False, "error": "video_mp4_missing", "message": "That Vault item does not have an MP4 video ready."}
            video_fd, v_st, _ = opened_v
            file_size = int(v_st.st_size)
            if file_size < 128:
                return 400, {"ok": False, "error": "empty_video", "message": "That MP4 video file is empty."}
            if file_size > MAX_UPLOAD_VIDEO_BYTES:
                return 413, {"ok": False, "error": "video_too_large", "message": "YouTube uploads must be 256 MB or smaller."}

            # Optional custom thumbnail (<= 2 MiB PNG or JPEG)
            cover_bytes: Optional[bytes] = None
            cover_ctype = "image/png"
            cover_vault_id = str(body.get("cover_vault_id") or "").strip()
            if cover_vault_id:
                crow = self.vault.get_item_row(cover_vault_id, now_ts=ts)
                if not crow:
                    return 404, {"ok": False, "error": "cover_not_found", "message": "Selected thumbnail was not found in your Vault."}
                opened_c = open_regular_nofollow(self.vault.media_dir, str(crow["rel_dir"]), FILENAME_BY_FORMAT["png"])
                if opened_c is None:
                    return 404, {"ok": False, "error": "cover_file_missing", "message": "Selected thumbnail image file is missing."}
                cfd, cst, _ = opened_c
                try:
                    if cst.st_size < 24 or cst.st_size > MAX_THUMBNAIL_BYTES:
                        return 413 if cst.st_size > MAX_THUMBNAIL_BYTES else 400, {
                            "ok": False,
                            "error": "invalid_thumbnail_size",
                            "message": "YouTube thumbnails must be 2 MB or smaller.",
                        }
                    with os.fdopen(cfd, "rb") as cfp:
                        cfd = -1
                        cover_bytes = cfp.read(MAX_THUMBNAIL_BYTES + 1)
                finally:
                    if cfd >= 0:
                        try:
                            os.close(cfd)
                        except OSError:
                            pass
                if cover_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
                    cover_ctype = "image/png"
                elif cover_bytes.startswith(b"\xff\xd8\xff"):
                    cover_ctype = "image/jpeg"
                else:
                    return 400, {"ok": False, "error": "invalid_thumbnail_format", "message": "Thumbnail must be a PNG or JPEG image."}

            ok_tok, tok, tok_err = self._ensure_valid_access_token(oauth_cfg, tok, now_ts=ts)
            if not ok_tok or tok is None:
                return 409, {
                    "ok": False,
                    "error": tok_err or "token_expired",
                    "message": "Your YouTube connection expired. Please reconnect YouTube and try again!",
                }

            init_payload = json.dumps(
                {
                    "snippet": {
                        "title": title,
                        "description": description,
                        "categoryId": "20",
                    },
                    "status": {
                        "privacyStatus": privacy,
                        "selfDeclaredMadeForKids": False,
                    },
                },
                ensure_ascii=True,
                separators=(",", ":"),
            ).encode("utf-8")

            def _init_session(access_tok: str) -> Tuple[int, Dict[str, str], bytes, str]:
                return self._call_http(
                    "upload_init",
                    "POST",
                    YOUTUBE_UPLOAD_INIT_URL,
                    {
                        "Authorization": f"Bearer {access_tok}",
                        "Content-Type": "application/json; charset=UTF-8",
                        "X-Upload-Content-Length": str(file_size),
                        "X-Upload-Content-Type": "video/mp4",
                        "Accept": "application/json",
                    },
                    init_payload,
                    timeout=20.0,
                )

            st_init, hdrs_init, body_init, err_init = _init_session(str(tok["access_token"]))
            if not err_init and st_init == 401:
                ok_ref, tok_ref, ref_err = self._ensure_valid_access_token(oauth_cfg, tok, force_refresh=True, now_ts=ts)
                if not ok_ref or tok_ref is None:
                    return 409, {
                        "ok": False,
                        "error": ref_err or "token_expired",
                        "message": "Your YouTube connection expired. Please reconnect YouTube and try again!",
                    }
                tok = tok_ref
                st_init, hdrs_init, body_init, err_init = _init_session(str(tok["access_token"]))

            if err_init == "redirect_blocked":
                return 502, {"ok": False, "error": "redirect_blocked", "message": "YouTube upload redirect was blocked for safety."}
            if err_init:
                return 502, {"ok": False, "error": "upload_failed", "message": "Could not reach YouTube to start upload."}
            if st_init == 403 and self._is_quota_error(body_init):
                return 429, {"ok": False, "error": "quota_exceeded", "message": "Daily YouTube upload quota reached. Try again tomorrow!"}
            if st_init not in (200, 201):
                return 502, {"ok": False, "error": "upload_failed", "message": "YouTube could not start this video upload."}

            upload_loc = (hdrs_init.get("location") or "").strip()
            if not _validate_outbound_url(upload_loc, "upload_session"):
                return 502, {
                    "ok": False,
                    "error": "invalid_upload_location",
                    "message": "Blocked an unsafe upload redirect target from YouTube.",
                }

            # Stream 8 MiB chunks from O_NOFOLLOW fd, handling HTTP 308 Resume Incomplete cleanly!
            offset = 0
            final_resp_bytes: Optional[bytes] = None
            max_loops = max(4, (file_size // UPLOAD_CHUNK_BYTES) + 8)
            loops = 0
            while offset < file_size:
                loops += 1
                if loops > max_loops:
                    return 502, {"ok": False, "error": "upload_failed", "message": "YouTube upload did not make progress."}
                chunk_len = min(UPLOAD_CHUNK_BYTES, file_size - offset)
                os.lseek(video_fd, offset, os.SEEK_SET)
                chunk = bytearray()
                while len(chunk) < chunk_len:
                    piece = os.read(video_fd, chunk_len - len(chunk))
                    if not piece:
                        break
                    chunk.extend(piece)
                if len(chunk) != chunk_len:
                    return 500, {"ok": False, "error": "video_read_failed", "message": "Could not read video file bytes."}

                end_byte = offset + chunk_len - 1
                st_put, hdrs_put, body_put, err_put = self._call_http(
                    "upload_session",
                    "PUT",
                    upload_loc,
                    {
                        "Authorization": f"Bearer {tok['access_token']}",
                        "Content-Type": "video/mp4",
                        "Content-Length": str(chunk_len),
                        "Content-Range": f"bytes {offset}-{end_byte}/{file_size}",
                        "Accept": "application/json",
                    },
                    bytes(chunk),
                    timeout=120.0,
                    allow_308=True,
                )
                if err_put == "redirect_blocked":
                    return 502, {"ok": False, "error": "redirect_blocked", "message": "Blocked unexpected redirect during upload."}
                if err_put:
                    return 502, {"ok": False, "error": "upload_failed", "message": "Connection interrupted during YouTube upload."}

                if st_put == 308:
                    rng_hdr = (hdrs_put.get("range") or "").strip()
                    m_rng = _RANGE_ACK_RE.fullmatch(rng_hdr)
                    if m_rng:
                        ack_next = int(m_rng.group(1)) + 1
                        if ack_next <= offset or ack_next > file_size:
                            return 502, {"ok": False, "error": "upload_failed", "message": "Invalid YouTube chunk progress range."}
                        offset = ack_next
                    else:
                        offset = end_byte + 1
                    continue

                if st_put in (200, 201):
                    final_resp_bytes = body_put
                    offset = file_size
                    break

                if st_put == 403 and self._is_quota_error(body_put):
                    return 429, {"ok": False, "error": "quota_exceeded", "message": "Daily YouTube upload quota reached. Try again tomorrow!"}
                if st_put == 401:
                    return 409, {"ok": False, "error": "token_expired", "message": "YouTube session expired mid-upload. Please reconnect!"}
                return 502, {"ok": False, "error": "upload_failed", "message": "YouTube rejected the video chunk."}

            if final_resp_bytes is None:
                return 502, {"ok": False, "error": "upload_failed", "message": "YouTube upload ended without a video ID."}

            try:
                vid_doc = json.loads(final_resp_bytes.decode("utf-8", errors="replace"))
            except ValueError:
                return 502, {"ok": False, "error": "upload_failed", "message": "Invalid response from YouTube after upload."}
            if not isinstance(vid_doc, dict):
                return 502, {"ok": False, "error": "upload_failed", "message": "Invalid video record returned by YouTube."}

            video_id = str(vid_doc.get("id") or "").strip()
            if not _VIDEO_ID_RE.fullmatch(video_id):
                return 502, {"ok": False, "error": "upload_failed", "message": "YouTube returned an invalid video ID."}

            snippet = vid_doc.get("snippet") if isinstance(vid_doc.get("snippet"), dict) else {}
            channel_title = str(snippet.get("channelTitle") or tok.get("channel_title") or "").strip()[:100] or None

            # Optional thumbnail upload (never fails the already-succeeded video upload on 403!)
            thumbnail_attached = False
            thumbnail_note = ""
            if cover_bytes is not None:
                thumb_url = f"{YOUTUBE_THUMBNAIL_SET_URL}?videoId={quote(video_id, safe='')}"
                st_th, _hdrs_th, _body_th, err_th = self._call_http(
                    "thumbnail",
                    "POST",
                    thumb_url,
                    {
                        "Authorization": f"Bearer {tok['access_token']}",
                        "Content-Type": cover_ctype,
                        "Content-Length": str(len(cover_bytes)),
                        "Accept": "application/json",
                    },
                    cover_bytes,
                    timeout=30.0,
                )
                if not err_th and st_th in (200, 201):
                    thumbnail_attached = True
                    thumbnail_note = "Custom thumbnail attached!"
                elif not err_th and st_th == 403:
                    thumbnail_attached = False
                    thumbnail_note = "Video uploaded! YouTube requires channel verification before setting custom thumbnails automatically."
                else:
                    thumbnail_attached = False
                    thumbnail_note = "Video uploaded, but custom thumbnail could not be attached."

            # Persist non-secret channel_title & last_upload into 0600 youtube_tokens.json
            updated_tok = dict(tok)
            if channel_title:
                updated_tok["channel_title"] = channel_title
            updated_tok["last_upload"] = {
                "video_id": video_id,
                "title": title,
                "privacy_status": privacy,
                "uploaded_at": utc_now_iso(ts),
                "thumbnail_attached": thumbnail_attached,
            }
            try:
                self._save_tokens(updated_tok)
            except OSError:
                pass

            return 200, {
                "ok": True,
                "video_id": video_id,
                "title": title,
                "privacy_status": privacy,
                "channel_title": channel_title,
                "thumbnail_attached": thumbnail_attached,
                "thumbnail_note": thumbnail_note,
                "watch_url": f"https://www.youtube.com/watch?v={video_id}",
            }
        finally:
            if video_fd >= 0:
                try:
                    os.close(video_fd)
                except OSError:
                    pass
            self._upload_sem.release()
