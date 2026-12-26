"""Configuration loader for AUX v2.1. Never prints or serializes secrets."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
from typing import Dict, Mapping, Optional


DEFAULT_ENV_FILE = "/etc/aux-studio/runtime.env"


def parse_env_file(path: Path) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if not path.is_file():
        return out
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return out
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and ((val[0] == val[-1] == '"') or (val[0] == val[-1] == "'")):
            val = val[1:-1]
        if key:
            out[key] = val
    return out


def _read_text_secret(path_str: str) -> str:
    if not path_str:
        return ""
    p = Path(path_str)
    if not p.is_file():
        return ""
    try:
        return p.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _read_json_secret(path_str: str, key: str) -> str:
    raw = _read_text_secret(path_str)
    if not raw:
        return ""
    try:
        data = json.loads(raw)
        val = data.get(key, "")
        return str(val).strip() if val else ""
    except (ValueError, AttributeError):
        return ""


@dataclass(frozen=True)
class AuxConfig:
    bind_host: str
    bind_port: int
    db_path: Path
    media_dir: Path
    static_dir: Path
    pin_file: Path
    thaladex_url: str
    thaladex_vault_dir: Path
    aux_nod_url: str
    aux_nod_token_file: str
    codex_bin: str
    codex_home: str
    codex_sandbox_dir: Path
    codex_model: str
    codex_timeout_secs: int
    diffuser_url: str
    diffuser_bearer_file: str
    diffuser_powerd_url: str
    diffuser_powerd_bearer_file: str
    voice_studio_url: str
    local_llm_url: str
    local_llm_key_file: str
    local_llm_model: str
    minecraft_public_host: str
    minecraft_java_port: int
    minecraft_bedrock_port: int
    minecraft_rcon_host: str
    minecraft_rcon_port: int
    minecraft_spawn_coords: str
    aux_intake_url: str
    ffmpeg_bin: str
    ffprobe_bin: str
    retention_secs: int
    allow_insecure_cookie: bool
    _session_secret: str
    _rcon_password: str
    _plugin_key: str
    _intake_token: str
    youtube_oauth_file: Path = Path("/etc/aux-studio/youtube_oauth.json")
    youtube_tokens_file: Path = Path("/var/lib/aux-studio/youtube_tokens.json")
    youtube_redirect_uri: str = "https://aux.example.test/api/aux/youtube/oauth/callback"
    creator_name: str = "Creator"
    channel_name: str = "Creator Studio"
    guardian_label: str = "Parent / Admin"
    world_name: str = "MyCraft World"
    allow_tokenless_local_setup: bool = False

    def __repr__(self) -> str:
        return (
            f"AuxConfig(bind={self.bind_host}:{self.bind_port}, "
            f"db_path={self.db_path}, media_dir={self.media_dir})"
        )

    @property
    def session_secret(self) -> str:
        return self._session_secret

    @property
    def rcon_password(self) -> str:
        return self._rcon_password

    @property
    def plugin_key(self) -> str:
        return self._plugin_key

    @property
    def intake_token(self) -> str:
        return self._intake_token

    def read_pin_record(self) -> Optional[dict]:
        if not self.pin_file.is_file():
            return None
        try:
            data = json.loads(self.pin_file.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("salt_hex") and data.get("hash_hex"):
                return data
        except (OSError, ValueError):
            return None
        return None

    def read_aux_nod_token(self) -> str:
        env_tok = os.environ.get("AUX_NOD_TOKEN", "").strip()
        if env_tok:
            return env_tok
        return _read_text_secret(self.aux_nod_token_file)

    def read_diffuser_bearer(self) -> str:
        env_tok = os.environ.get("AUX_DIFFUSER_BEARER", "").strip()
        if env_tok:
            return env_tok
        if self.diffuser_bearer_file.endswith(".json"):
            return _read_json_secret(self.diffuser_bearer_file, "enroll_bearer")
        return _read_text_secret(self.diffuser_bearer_file)

    def read_powerd_bearer(self) -> str:
        env_tok = os.environ.get("AUX_POWERD_BEARER", "").strip()
        if env_tok:
            return env_tok
        return _read_text_secret(self.diffuser_powerd_bearer_file)

    def read_local_llm_key(self) -> str:
        env_tok = os.environ.get("AUX_LOCAL_LLM_KEY", "").strip()
        if env_tok:
            return env_tok
        return _read_text_secret(self.local_llm_key_file)


def load_config(overrides: Optional[Mapping[str, str]] = None) -> AuxConfig:
    env_file = Path(
        (overrides or {}).get("AUX_ENV_FILE")
        or os.environ.get("AUX_ENV_FILE")
        or DEFAULT_ENV_FILE
    )
    merged: Dict[str, str] = {}
    merged.update(parse_env_file(env_file))
    merged.update(os.environ)
    if overrides:
        merged.update({k: str(v) for k, v in overrides.items()})

    def get(key: str, default: str = "") -> str:
        val = merged.get(key)
        return val if val is not None and val != "" else default

    def get_int(key: str, default: int) -> int:
        raw = get(key, str(default))
        try:
            return int(raw)
        except ValueError:
            return default

    return AuxConfig(
        bind_host=get("AUX_BIND_HOST", "127.0.0.1"),
        bind_port=get_int("AUX_BIND_PORT", 5921),
        db_path=Path(get("AUX_DB_PATH", "/var/lib/aux-studio/aux.db")),
        media_dir=Path(get("AUX_MEDIA_DIR", "/var/lib/aux-studio/media")),
        static_dir=Path(get("AUX_STATIC_DIR", str(Path(__file__).resolve().parent.parent / "static"))),
        pin_file=Path(get("AUX_PIN_FILE", "/etc/aux-studio/pin.json")),
        thaladex_url=get("AUX_THALADEX_URL", "http://127.0.0.1:18643").rstrip("/"),
        thaladex_vault_dir=Path(get("AUX_THALADEX_VAULT_DIR", "/var/lib/thaladex-aux/vault")),
        aux_nod_url=get("AUX_NOD_URL", "http://127.0.0.1:5923").rstrip("/"),
        aux_nod_token_file=get("AUX_NOD_TOKEN_FILE", "/etc/aux-nod/auth.token"),
        codex_bin=get("AUX_CODEX_BIN", "codex"),
        codex_home=get("AUX_CODEX_HOME", "~/.codex"),
        codex_sandbox_dir=Path(get("AUX_CODEX_SANDBOX_DIR", "/var/lib/aux-studio/empty-sandbox")),
        codex_model=get("AUX_CODEX_MODEL", "gpt-6-luna"),
        codex_timeout_secs=get_int("AUX_CODEX_TIMEOUT_SECS", 35),
        diffuser_url=get("DIFFUSER_URL", "http://127.0.0.1:5820").rstrip("/"),
        diffuser_bearer_file=get("DIFFUSER_BEARER_FILE", "/etc/diffuser/fleet-worker.json"),
        diffuser_powerd_url=get("DIFFUSER_POWERD_URL", "http://127.0.0.1:5839").rstrip("/"),
        diffuser_powerd_bearer_file=get("DIFFUSER_POWERD_BEARER_FILE", "/etc/diffuser/powerd-bearer"),
        voice_studio_url=get("VOICE_STUDIO_URL", "http://127.0.0.1:5885").rstrip("/"),
        local_llm_url=get("AUX_LOCAL_LLM_URL", "http://127.0.0.1:5828/v1/chat/completions"),
        local_llm_key_file=get("AUX_LOCAL_LLM_KEY_FILE", "/etc/diffuser-openai-gateway/client.token"),
        local_llm_model=get("AUX_LOCAL_LLM_MODEL", "diffuser/qwen3-8b"),
        minecraft_public_host=get("AUX_MC_PUBLIC_HOST", "play.example.test"),
        minecraft_java_port=get_int("AUX_MC_JAVA_PORT", 25565),
        minecraft_bedrock_port=get_int("AUX_MC_BEDROCK_PORT", 19132),
        minecraft_rcon_host=get("AUX_MC_RCON_HOST", "127.0.0.1"),
        minecraft_rcon_port=get_int("AUX_MC_RCON_PORT", 25575),
        minecraft_spawn_coords=get("AUX_MC_SPAWN_COORDS", "0 64 0"),
        aux_intake_url=get("AUX_INTAKE_URL", ""),
        ffmpeg_bin=get("AUX_FFMPEG_BIN", "/usr/bin/ffmpeg"),
        ffprobe_bin=get("AUX_FFPROBE_BIN", "/usr/bin/ffprobe"),
        retention_secs=get_int("AUX_RETENTION_SECS", 864000),
        allow_insecure_cookie=get("AUX_ALLOW_INSECURE_COOKIE", "0") == "1",
        _session_secret=get("AUX_SESSION_SECRET", ""),
        _rcon_password=get("AUX_MC_RCON_PASSWORD", ""),
        _plugin_key=get("AUX_PLUGIN_KEY", ""),
        _intake_token=get("AUX_INTAKE_TOKEN", ""),
        youtube_oauth_file=Path(get("AUX_YOUTUBE_OAUTH_FILE", "/etc/aux-studio/youtube_oauth.json")),
        youtube_tokens_file=Path(get("AUX_YOUTUBE_TOKENS_FILE", "/var/lib/aux-studio/youtube_tokens.json")),
        youtube_redirect_uri=get("AUX_YOUTUBE_REDIRECT_URI", "https://aux.example.test/api/aux/youtube/oauth/callback"),
        creator_name=get("AUX_CREATOR_NAME", "Creator"),
        channel_name=get("AUX_CHANNEL_NAME", "Creator Studio"),
        guardian_label=get("AUX_GUARDIAN_LABEL", "Parent / Admin"),
        world_name=get("AUX_WORLD_NAME", "MyCraft World"),
        allow_tokenless_local_setup=get("AUX_ALLOW_TOKENLESS_LOCAL_SETUP", "0") == "1",
    )
