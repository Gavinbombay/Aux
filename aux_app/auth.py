"""V1-compatible 4-digit PIN authentication, PBKDF2 verification, atomic challenge claim, and rate limiting."""

from __future__ import annotations

import hashlib
import hmac
from http.cookies import SimpleCookie
import ipaddress
import json
import os
import secrets
import time
from typing import Any, Dict, Optional, Tuple

from .config import AuxConfig
from .db import AuxDB

CHALLENGE_TTL_SECS = 900
SESSION_TTL_SECS = 86400
SLIDING_RENEW_THRESHOLD_SECS = 300
RATE_LIMIT_MAX_FAILS = 20
GLOBAL_RATE_LIMIT_MAX_FAILS = 60
RATE_LIMIT_WINDOW_SECS = 900
SESSION_COOKIE_NAME = "aux_session"


def _parse_ip(raw: str) -> Optional[str]:
    cand = (raw or "").strip()
    if not cand or len(cand) > 64:
        return None
    try:
        return ipaddress.ip_address(cand).compressed
    except ValueError:
        return None


def resolve_client_ip(headers: Any, peer_ip: str) -> str:
    """Resolve client IP safely. Only trust forwarding headers from a loopback proxy peer."""
    norm_peer = _parse_ip(peer_ip)
    peer_is_loopback = False
    if norm_peer is not None:
        try:
            peer_is_loopback = ipaddress.ip_address(norm_peer).is_loopback
        except ValueError:
            peer_is_loopback = False

    if peer_is_loopback and headers is not None:
        cf_ip = _parse_ip(headers.get("CF-Connecting-IP") or "")
        if cf_ip is not None:
            return cf_ip
        x_real = _parse_ip(headers.get("X-Real-IP") or "")
        if x_real is not None:
            return x_real
        xff_raw = headers.get("X-Forwarded-For") or ""
        if xff_raw:
            hops = [part.strip() for part in xff_raw.split(",") if part.strip()]
            if hops:
                # Use the rightmost (final) hop added by the trusted local proxy, never caller-spoofable leftmost hops
                rightmost = _parse_ip(hops[-1])
                if rightmost is not None:
                    return rightmost

    return norm_peer or "unknown"


def hash_pin(pin: str, *, salt: Optional[bytes] = None, iterations: int = 260000) -> Dict[str, Any]:
    raw_salt = salt if salt is not None else secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), raw_salt, iterations)
    return {
        "algorithm": "pbkdf2_hmac_sha256",
        "iterations": iterations,
        "salt_hex": raw_salt.hex(),
        "hash_hex": dk.hex(),
        "pin_length": len(pin),
    }


def verify_pin(pin: str, pin_record: Optional[Dict[str, Any]]) -> bool:
    if not pin or not pin_record:
        return False
    try:
        salt = bytes.fromhex(str(pin_record["salt_hex"]))
        expected = bytes.fromhex(str(pin_record["hash_hex"]))
        iterations = int(pin_record.get("iterations", 260000))
    except (KeyError, ValueError, TypeError):
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(candidate, expected)


def _hash_client_key(client_ip: str, secret: str) -> str:
    key = (secret or "aux-studio-rate").encode("utf-8")
    return hmac.new(key, (client_ip or "unknown").encode("utf-8"), hashlib.sha256).hexdigest()[:32]


def _cookie_header(session_id: str, max_age: int, allow_insecure: bool = False) -> str:
    parts = [
        f"{SESSION_COOKIE_NAME}={session_id}",
        "Path=/",
        "HttpOnly",
        "SameSite=Lax",
        f"Max-Age={max_age}",
    ]
    if not allow_insecure:
        parts.insert(2, "Secure")
    return "; ".join(parts)


def create_challenge(db: AuxDB, cfg: Optional[AuxConfig] = None, now: Optional[int] = None) -> Dict[str, Any]:
    ts = int(now if now is not None else time.time())
    nonce = secrets.token_urlsafe(24)
    csrf_token = secrets.token_urlsafe(24)
    expires_at = ts + CHALLENGE_TTL_SECS
    with db.transaction() as conn:
        conn.execute("DELETE FROM challenges WHERE expires_at < ? OR used = 1", (ts,))
        conn.execute(
            "INSERT INTO challenges(nonce, csrf_token, created_at, expires_at, used) VALUES (?, ?, ?, ?, 0)",
            (nonce, csrf_token, ts, expires_at),
        )
    pin_rec = cfg.read_pin_record() if cfg is not None else None
    setup_required = (pin_rec is None) if cfg is not None else False
    pin_len = int(pin_rec.get("pin_length", 4)) if isinstance(pin_rec, dict) else 4
    return {
        "ok": True,
        "nonce": nonce,
        "csrf_token": csrf_token,
        "staging": False,
        "pin_length": pin_len,
        "setup_required": setup_required,
        "setup_token_required": bool(setup_required and not getattr(cfg, "allow_tokenless_local_setup", False)),
    }


def _has_forwarding_headers(headers: Any) -> bool:
    if headers is None:
        return False
    for name in ("CF-Connecting-IP", "X-Real-IP", "X-Forwarded-For", "Forwarded"):
        if (headers.get(name) or "").strip():
            return True
    return False


def bootstrap_initial_pin(
    db: AuxDB,
    cfg: AuxConfig,
    headers: Any,
    raw_peer_ip: str,
    client_ip: str,
    body: Dict[str, Any],
    now: Optional[int] = None,
) -> Tuple[int, Dict[str, Any], Optional[str]]:
    """One-time first-boot PIN creation. Tokenless ONLY for direct unproxied loopback."""
    from .onboarding import read_setup_token, setup_token_path

    ts = int(now if now is not None else time.time())
    client_key = _hash_client_key(client_ip, cfg.session_secret)
    limited, retry_after = _check_rate_limits(db, client_key, ts)
    if limited:
        return (
            429,
            {
                "ok": False,
                "authenticated": False,
                "error": "rate_limited",
                "message": "Too many setup tries! Wait a few minutes and try again.",
                "retry_after_secs": retry_after,
            },
            None,
        )

    if cfg.pin_file.is_file() or cfg.read_pin_record() is not None:
        return (
            409,
            {
                "ok": False,
                "authenticated": False,
                "error": "already_initialized",
                "message": "Studio PIN is already set up. Sign in with your PIN.",
            },
            None,
        )

    nonce = str(body.get("nonce", "")).strip()
    csrf_token = str(body.get("csrf_token", "")).strip()
    if not nonce or not csrf_token:
        return (
            400,
            {
                "ok": False,
                "authenticated": False,
                "error": "challenge_required",
                "message": "Refresh the page and try creating your PIN again.",
            },
            None,
        )

    # Atomic single-use challenge claim
    with db.transaction() as conn:
        ch = conn.execute(
            "SELECT nonce, csrf_token, expires_at, used FROM challenges WHERE nonce = ?",
            (nonce,),
        ).fetchone()
        if (
            not ch
            or int(ch["used"]) != 0
            or int(ch["expires_at"]) < ts
            or not hmac.compare_digest(str(ch["csrf_token"]), csrf_token)
        ):
            return (
                401,
                {
                    "ok": False,
                    "authenticated": False,
                    "error": "invalid_challenge",
                    "message": "Setup code expired. Refresh and try again.",
                },
                None,
            )
        cur = conn.execute(
            "UPDATE challenges SET used = 1 WHERE nonce = ? AND used = 0 AND expires_at >= ?",
            (nonce, ts),
        )
        if cur.rowcount != 1:
            return (
                401,
                {
                    "ok": False,
                    "authenticated": False,
                    "error": "invalid_challenge",
                    "message": "Setup code already used. Refresh and try again.",
                },
                None,
            )

    pin = str(body.get("pin", "")).strip()
    confirm_pin = str(body.get("confirm_pin", "")).strip()
    if not (pin.isascii() and pin.isdigit() and 4 <= len(pin) <= 8):
        return (
            400,
            {
                "ok": False,
                "authenticated": False,
                "error": "invalid_pin",
                "message": "Choose a PIN with 4 to 8 digits.",
            },
            None,
        )
    if pin != confirm_pin:
        return (
            400,
            {
                "ok": False,
                "authenticated": False,
                "error": "pin_mismatch",
                "message": "Those two PINs did not match. Try again!",
            },
            None,
        )

    norm_peer = _parse_ip(raw_peer_ip)
    is_direct_loopback = False
    if norm_peer is not None:
        try:
            is_direct_loopback = ipaddress.ip_address(norm_peer).is_loopback
        except ValueError:
            is_direct_loopback = False
    allow_tokenless = bool(getattr(cfg, "allow_tokenless_local_setup", False)) and is_direct_loopback and not _has_forwarding_headers(headers)

    if not allow_tokenless:
        supplied = str(body.get("setup_token", "")).strip()
        expected = read_setup_token(cfg)
        if not supplied or not expected or not hmac.compare_digest(supplied, expected):
            _record_failure(db, client_key, ts)
            return (
                403,
                {
                    "ok": False,
                    "authenticated": False,
                    "error": "setup_token_required",
                    "message": "Enter the one-time setup token from setup_token.txt on the server.",
                },
                None,
            )

    cfg.pin_file.parent.mkdir(parents=True, exist_ok=True)
    record = hash_pin(pin)
    try:
        fd = os.open(str(cfg.pin_file), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, (json.dumps(record) + "\n").encode("utf-8"))
        finally:
            os.close(fd)
    except FileExistsError:
        return (
            409,
            {
                "ok": False,
                "authenticated": False,
                "error": "already_initialized",
                "message": "Studio PIN is already set up. Sign in with your PIN.",
            },
            None,
        )

    try:
        tok_path = setup_token_path(cfg)
        if tok_path.is_file():
            tok_path.unlink()
    except OSError:
        pass

    _clear_failures(db, client_key)
    sid = secrets.token_urlsafe(32)
    sess_csrf = secrets.token_urlsafe(24)
    expires_at = ts + SESSION_TTL_SECS
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO sessions(session_id, csrf_token, created_at, expires_at, last_seen_at) VALUES (?, ?, ?, ?, ?)",
            (sid, sess_csrf, ts, expires_at, ts),
        )
    cookie = _cookie_header(sid, SESSION_TTL_SECS, allow_insecure=cfg.allow_insecure_cookie)
    return (
        200,
        {
            "ok": True,
            "authenticated": True,
            "onboarding_required": True,
            "session_id": sid,
            "csrf_token": sess_csrf,
            "expires_at": expires_at,
        },
        cookie,
    )


def _check_rate_limits(db: AuxDB, client_key: str, now: int) -> Tuple[bool, int]:
    """Check per-IP (20/15m) and global (60/15m) unlock failure limits. Returns (limited, retry_after_secs)."""
    cutoff = now - RATE_LIMIT_WINDOW_SECS
    with db.transaction() as conn:
        conn.execute("DELETE FROM auth_failures WHERE created_at < ?", (cutoff,))
        ip_rows = conn.execute(
            "SELECT created_at FROM auth_failures WHERE client_key = ? AND created_at >= ? ORDER BY created_at ASC",
            (client_key, cutoff),
        ).fetchall()
        if len(ip_rows) >= RATE_LIMIT_MAX_FAILS:
            oldest = int(ip_rows[0]["created_at"])
            return True, max(1, (oldest + RATE_LIMIT_WINDOW_SECS) - now)
        global_rows = conn.execute(
            "SELECT created_at FROM auth_failures WHERE created_at >= ? ORDER BY created_at ASC",
            (cutoff,),
        ).fetchall()
        if len(global_rows) >= GLOBAL_RATE_LIMIT_MAX_FAILS:
            oldest = int(global_rows[0]["created_at"])
            return True, max(1, (oldest + RATE_LIMIT_WINDOW_SECS) - now)
    return False, 0


def _record_failure(db: AuxDB, client_key: str, now: int) -> int:
    cutoff = now - RATE_LIMIT_WINDOW_SECS
    with db.transaction() as conn:
        conn.execute("DELETE FROM auth_failures WHERE created_at < ?", (cutoff,))
        conn.execute(
            "INSERT INTO auth_failures(client_key, created_at) VALUES (?, ?)",
            (client_key, now),
        )
        row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM auth_failures WHERE client_key = ? AND created_at >= ?",
            (client_key, cutoff),
        ).fetchone()
    return int(row["cnt"]) if row else 1


def _clear_failures(db: AuxDB, client_key: str) -> None:
    with db.transaction() as conn:
        conn.execute("DELETE FROM auth_failures WHERE client_key = ?", (client_key,))


def unlock_with_pin(
    db: AuxDB,
    cfg: AuxConfig,
    client_ip: str,
    body: Dict[str, Any],
    now: Optional[int] = None,
) -> Tuple[int, Dict[str, Any], Optional[str]]:
    ts = int(now if now is not None else time.time())
    client_key = _hash_client_key(client_ip, cfg.session_secret)

    limited, retry_after = _check_rate_limits(db, client_key, ts)
    if limited:
        return (
            429,
            {
                "ok": False,
                "authenticated": False,
                "error": "rate_limited",
                "message": "Too many PIN tries! Wait a few minutes and try again.",
                "retry_after_secs": retry_after,
            },
            None,
        )

    pin = str(body.get("pin", "")).strip()
    nonce = str(body.get("nonce", "")).strip()
    csrf_token = str(body.get("csrf_token", "")).strip()

    if not nonce or not csrf_token:
        return (
            400,
            {
                "ok": False,
                "authenticated": False,
                "error": "challenge_required",
                "message": "Please refresh the keypad and enter your PIN again.",
            },
            None,
        )

    with db.read() as conn:
        ch = conn.execute(
            "SELECT nonce, csrf_token, expires_at, used FROM challenges WHERE nonce = ?",
            (nonce,),
        ).fetchone()

    if (
        not ch
        or int(ch["used"]) != 0
        or int(ch["expires_at"]) < ts
        or not hmac.compare_digest(str(ch["csrf_token"]), csrf_token)
    ):
        return (
            401,
            {
                "ok": False,
                "authenticated": False,
                "error": "invalid_challenge",
                "message": "Keypad code expired. Let us grab a fresh one!",
            },
            None,
        )

    pin_record = cfg.read_pin_record()
    if not pin or not verify_pin(pin, pin_record):
        new_count = _record_failure(db, client_key, ts)
        remaining = max(0, RATE_LIMIT_MAX_FAILS - new_count)
        return (
            401,
            {
                "ok": False,
                "authenticated": False,
                "error": "invalid_pin",
                "message": "That PIN did not match. Try again!",
                "attempts_remaining": remaining,
            },
            None,
        )

    # Atomically claim the challenge nonce in the same write transaction before minting a session
    session_id = secrets.token_urlsafe(32)
    session_csrf = secrets.token_urlsafe(24)
    expires_at = ts + SESSION_TTL_SECS
    with db.transaction() as conn:
        cur = conn.execute(
            "UPDATE challenges SET used = 1 WHERE nonce = ? AND used = 0 AND expires_at >= ?",
            (nonce, ts),
        )
        if cur.rowcount != 1:
            return (
                401,
                {
                    "ok": False,
                    "authenticated": False,
                    "error": "invalid_challenge",
                    "message": "Keypad code already used. Let us grab a fresh one!",
                },
                None,
            )
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (ts,))
        conn.execute(
            "INSERT INTO sessions(session_id, csrf_token, created_at, expires_at, last_seen_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (session_id, session_csrf, ts, expires_at, ts),
        )
    _clear_failures(db, client_key)

    onboarding_done = db.get_meta("onboarding_done", "0") == "1"
    cookie = _cookie_header(session_id, SESSION_TTL_SECS, allow_insecure=cfg.allow_insecure_cookie)
    return (
        200,
        {
            "ok": True,
            "authenticated": True,
            "session_id": session_id,
            "csrf_token": session_csrf,
            "onboarding_required": not onboarding_done,
            "staging": False,
        },
        cookie,
    )


def extract_session_id(headers: Any) -> Optional[str]:
    header_sid = (headers.get("X-Aux-Session") or "").strip()
    if header_sid:
        return header_sid
    cookie_hdr = headers.get("Cookie") or ""
    if cookie_hdr:
        c = SimpleCookie()
        try:
            c.load(cookie_hdr)
        except Exception:
            return None
        morsel = c.get(SESSION_COOKIE_NAME)
        if morsel and morsel.value:
            return morsel.value.strip()
    return None


def authenticate_session(db: AuxDB, session_id: Optional[str], now: Optional[int] = None) -> Optional[Dict[str, Any]]:
    if not session_id or len(session_id) > 128:
        return None
    ts = int(now if now is not None else time.time())
    with db.transaction() as conn:
        row = conn.execute(
            "SELECT session_id, csrf_token, created_at, expires_at FROM sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        if not row:
            return None
        old_expires = int(row["expires_at"])
        if old_expires < ts:
            conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
            return None
        new_expires = max(old_expires, ts + SESSION_TTL_SECS)
        renewed = (new_expires - old_expires) >= SLIDING_RENEW_THRESHOLD_SECS
        conn.execute(
            "UPDATE sessions SET last_seen_at = ?, expires_at = ? WHERE session_id = ?",
            (ts, new_expires, session_id),
        )
        return {
            "session_id": str(row["session_id"]),
            "csrf_token": str(row["csrf_token"]),
            "created_at": int(row["created_at"]),
            "expires_at": new_expires,
            "renewed": renewed,
        }


def lock_session(db: AuxDB, cfg: AuxConfig, session_id: Optional[str]) -> Tuple[int, Dict[str, Any], str]:
    if session_id:
        with db.transaction() as conn:
            conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
    clear_cookie = _cookie_header("", 0, allow_insecure=cfg.allow_insecure_cookie)
    return 200, {"ok": True, "authenticated": False}, clear_cookie
