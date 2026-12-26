"""First-boot PIN setup token and Studio Onboarding Profile storage."""

from __future__ import annotations

import os
from pathlib import Path
import re
import secrets
from typing import Any, Dict, Mapping, Optional

from .config import AuxConfig
from .db import AuxDB

PROFILE_META_KEY = "studio_profile_json"

DEFAULT_CREATOR_NAME = "Creator"
DEFAULT_CHANNEL_NAME = "Creator Studio"
DEFAULT_GUARDIAN_LABEL = "Parent / Admin"
DEFAULT_WORLD_NAME = "MyCraft World"
DEFAULT_MC_HOST = "play.example.test"
DEFAULT_MC_JAVA_PORT = 25565
DEFAULT_MC_BEDROCK_PORT = 19132
DEFAULT_SPAWN_COORDS = "0 64 0"
DEFAULT_RETENTION_DAYS = 10

_HOST_RE = re.compile(r"^[A-Za-z0-9.:-]{1,120}$")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")


def _clean_text(val: Any, default: str, max_len: int) -> str:
    raw = str(val if val is not None else "").strip()
    raw = _CTRL_RE.sub("", raw)
    raw = re.sub(r"\s+", " ", raw).strip()
    if not raw:
        return default
    return raw[:max_len]


def _clean_port(val: Any, default: int) -> int:
    try:
        n = int(val)
    except (TypeError, ValueError):
        return default
    if 1 <= n <= 65535:
        return n
    return default


def _clean_host(val: Any, default: str) -> str:
    raw = _CTRL_RE.sub("", str(val if val is not None else "").strip())
    if not raw or not _HOST_RE.match(raw) or "://" in raw or "/" in raw:
        return default
    return raw


def _clean_retention_days(val: Any, default: int) -> int:
    try:
        n = int(val)
    except (TypeError, ValueError):
        return default
    if 1 <= n <= 90:
        return n
    return default


def default_profile_from_config(cfg: Optional[AuxConfig] = None) -> Dict[str, Any]:
    if cfg is None:
        return {
            "creator_name": DEFAULT_CREATOR_NAME,
            "channel_name": DEFAULT_CHANNEL_NAME,
            "guardian_label": DEFAULT_GUARDIAN_LABEL,
            "world_name": DEFAULT_WORLD_NAME,
            "mc_host": DEFAULT_MC_HOST,
            "mc_java_port": DEFAULT_MC_JAVA_PORT,
            "mc_bedrock_port": DEFAULT_MC_BEDROCK_PORT,
            "spawn_coords": DEFAULT_SPAWN_COORDS,
            "retention_days": DEFAULT_RETENTION_DAYS,
        }
    ret_days = max(1, min(90, int(round(max(86400, cfg.retention_secs) / 86400))))
    return {
        "creator_name": _clean_text(cfg.creator_name, DEFAULT_CREATOR_NAME, 40),
        "channel_name": _clean_text(cfg.channel_name, DEFAULT_CHANNEL_NAME, 60),
        "guardian_label": _clean_text(cfg.guardian_label, DEFAULT_GUARDIAN_LABEL, 40),
        "world_name": _clean_text(cfg.world_name, DEFAULT_WORLD_NAME, 48),
        "mc_host": _clean_host(cfg.minecraft_public_host, DEFAULT_MC_HOST),
        "mc_java_port": _clean_port(cfg.minecraft_java_port, DEFAULT_MC_JAVA_PORT),
        "mc_bedrock_port": _clean_port(cfg.minecraft_bedrock_port, DEFAULT_MC_BEDROCK_PORT),
        "spawn_coords": _clean_text(cfg.minecraft_spawn_coords, DEFAULT_SPAWN_COORDS, 48),
        "retention_days": ret_days,
    }


def sanitize_studio_profile(
    raw: Mapping[str, Any],
    base: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Validate and clamp studio profile fields. Never accepts allow_public or secrets."""
    b = dict(base) if base is not None else default_profile_from_config(None)
    return {
        "creator_name": _clean_text(raw.get("creator_name", b["creator_name"]), str(b["creator_name"]), 40),
        "channel_name": _clean_text(raw.get("channel_name", b["channel_name"]), str(b["channel_name"]), 60),
        "guardian_label": _clean_text(raw.get("guardian_label", b["guardian_label"]), str(b["guardian_label"]), 40),
        "world_name": _clean_text(raw.get("world_name", b["world_name"]), str(b["world_name"]), 48),
        "mc_host": _clean_host(raw.get("mc_host", b["mc_host"]), str(b["mc_host"])),
        "mc_java_port": _clean_port(raw.get("mc_java_port", b["mc_java_port"]), int(b["mc_java_port"])),
        "mc_bedrock_port": _clean_port(raw.get("mc_bedrock_port", b["mc_bedrock_port"]), int(b["mc_bedrock_port"])),
        "spawn_coords": _clean_text(raw.get("spawn_coords", b["spawn_coords"]), str(b["spawn_coords"]), 48),
        "retention_days": _clean_retention_days(raw.get("retention_days", b["retention_days"]), int(b["retention_days"])),
    }


def get_studio_profile(db: AuxDB, cfg: Optional[AuxConfig] = None) -> Dict[str, Any]:
    import json

    base = default_profile_from_config(cfg)
    raw_json = db.get_meta(PROFILE_META_KEY, "")
    if not raw_json:
        return base
    try:
        parsed = json.loads(raw_json)
    except ValueError:
        return base
    if not isinstance(parsed, dict):
        return base
    return sanitize_studio_profile(parsed, base=base)


def save_studio_profile(
    db: AuxDB,
    raw: Mapping[str, Any],
    cfg: Optional[AuxConfig] = None,
) -> Dict[str, Any]:
    import json

    current = get_studio_profile(db, cfg)
    cleaned = sanitize_studio_profile(raw, base=current)
    db.set_meta(PROFILE_META_KEY, json.dumps(cleaned, separators=(",", ":")))
    db.set_meta("onboarding_done", "1")
    return cleaned


def setup_token_path(cfg: AuxConfig) -> Path:
    return cfg.pin_file.parent / "setup_token.txt"


def ensure_setup_token(cfg: AuxConfig) -> Optional[Path]:
    """Create a 0600 one-time setup token when no PIN exists yet. Never logs or returns value."""
    if cfg.read_pin_record() is not None:
        return None
    tok_path = setup_token_path(cfg)
    tok_path.parent.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    try:
        fd = os.open(str(tok_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, (token + "\n").encode("utf-8"))
        finally:
            os.close(fd)
    except FileExistsError:
        try:
            os.chmod(str(tok_path), 0o600)
        except OSError:
            pass
    return tok_path


def read_setup_token(cfg: AuxConfig) -> str:
    tok_path = setup_token_path(cfg)
    if not tok_path.is_file():
        return ""
    try:
        return tok_path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
