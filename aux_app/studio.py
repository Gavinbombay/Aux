"""Diffuser Producer + Auto-WoL engine + R1-A Visualizer MP4 renderer for Creator's Studio."""

from __future__ import annotations

import base64
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
import urllib.error
import urllib.request
import uuid

from .config import AuxConfig
from .db import AuxDB, utc_now_iso
from .milestones import award_milestone
from .safety import check_kid_safe
from .vault import DISC_SLOT_MAP, SFX_SLOT_MAP, MediaVault, build_astra_gradient_png, extract_cue_ogg_from_archive, open_regular_nofollow, safe_resolve_under_media, validate_disc_slot

VALID_AUDIO_MODES = frozenset({"vocal_song", "instrumental_beat", "sfx", "voice_intro"})
VOICE_FX_AUDITION_SECS = 8
VOICE_FX_MAX_SECS = 60
MAX_VOICE_FX_INPUT_BYTES = 64 * 1024 * 1024
MAX_VOICE_FX_AUDITION_BYTES = 4 * 1024 * 1024
MAX_VOICE_FX_WAV_BYTES = 24 * 1024 * 1024
MAX_VOICE_FX_MP3_BYTES = 8 * 1024 * 1024

VOICE_FX_PRESET_CATALOG: Tuple[Dict[str, Any], ...] = (
    {
        "id": "epic_announcer",
        "label": "Epic Announcer",
        "hint": "Deep radio punch for bold YouTube intros.",
        "audition_secs": VOICE_FX_AUDITION_SECS,
    },
    {
        "id": "cave_echo",
        "label": "Cave Echo",
        "hint": "Deep Dark cavern echo tail for spooky adventures.",
        "audition_secs": VOICE_FX_AUDITION_SECS,
    },
    {
        "id": "robot_8bit",
        "label": "8-Bit Robot",
        "hint": "Retro arcade crunch and synth-bot shimmer.",
        "audition_secs": VOICE_FX_AUDITION_SECS,
    },
    {
        "id": "stadium",
        "label": "Stadium",
        "hint": "Big arena crowd reverb for victory shouts.",
        "audition_secs": VOICE_FX_AUDITION_SECS,
    },
)

VOICE_FX_PRESET_BY_ID: Dict[str, Dict[str, Any]] = {p["id"]: p for p in VOICE_FX_PRESET_CATALOG}

# Static CPU FFmpeg filtergraphs (ZERO user strings interpolated!)
VOICE_FX_FILTER_GRAPHS: Dict[str, str] = {
    "epic_announcer": (
        "[0:a]highpass=f=70,lowpass=f=11000,"
        "acompressor=threshold=-20dB:ratio=4.5:attack=5:release=80:makeup=5,"
        "loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
    ),
    "cave_echo": (
        "[0:a]highpass=f=120,lowpass=f=6500,"
        "apad=pad_dur=1.0,aecho=0.8:0.85:180|360:0.45|0.25,"
        "loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
    ),
    "robot_8bit": (
        "[0:a]highpass=f=220,lowpass=f=5200,"
        "acrusher=level_in=1:level_out=1:bits=7:mode=log:aa=1:samples=4,"
        "flanger=delay=4:depth=2:regen=25:width=70:speed=4,"
        "loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
    ),
    "stadium": (
        "[0:a]highpass=f=100,lowpass=f=9000,"
        "acompressor=threshold=-18dB:ratio=3:attack=10:release=100:makeup=3,"
        "apad=pad_dur=1.0,aecho=0.8:0.88:95|190|310:0.42|0.28|0.16,"
        "loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
    ),
}

VALID_VIZ_ASPECTS = frozenset({"16:9", "9:16"})
VALID_VIZ_MODES = frozenset({"bars", "wave"})
ALLOWED_SSH_HOSTS = {"gpu-worker-01": "gpu-worker-01", "gpu-worker-02": "gpu-worker-02"}
BUSY_HTTP_STATUSES = frozenset({409, 429, 503})
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

# Static pre-baked FFmpeg filter_complex graphs (ZERO user strings interpolated anywhere!)
VISUALIZER_FILTER_GRAPHS: Dict[Tuple[str, str], str] = {
    (
        "16:9",
        "bars",
    ): (
        "[0:v]scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,setsar=1[bg];"
        "[1:a]showcqt=s=1280x220:count=6:bar_g=2:sono_h=0:axis=0:tc=0.17:basefreq=55:endfreq=7040,"
        "format=rgba,colorkey=0x000000:0.12:0.2[viz];"
        "[bg][viz]overlay=0:H-h-24:shortest=1,format=yuv420p[vout]"
    ),
    (
        "16:9",
        "wave",
    ): (
        "[0:v]scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,setsar=1[bg];"
        "[1:a]showwaves=s=1280x220:mode=cline:rate=25:colors=0xA883FF|0x73E7D3,"
        "format=rgba,colorkey=0x000000:0.12:0.2[viz];"
        "[bg][viz]overlay=0:H-h-24:shortest=1,format=yuv420p[vout]"
    ),
    (
        "9:16",
        "bars",
    ): (
        "[0:v]split=2[bg0][fg0];"
        "[bg0]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=24:4,setsar=1[bg];"
        "[fg0]scale=960:960:force_original_aspect_ratio=decrease[fg];"
        "[bg][fg]overlay=(W-w)/2:260[base];"
        "[1:a]showcqt=s=1080x260:count=6:bar_g=2:sono_h=0:axis=0:tc=0.17:basefreq=55:endfreq=7040,"
        "format=rgba,colorkey=0x000000:0.12:0.2[viz];"
        "[base][viz]overlay=0:H-h-340:shortest=1,format=yuv420p[vout]"
    ),
    (
        "9:16",
        "wave",
    ): (
        "[0:v]split=2[bg0][fg0];"
        "[bg0]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=24:4,setsar=1[bg];"
        "[fg0]scale=960:960:force_original_aspect_ratio=decrease[fg];"
        "[bg][fg]overlay=(W-w)/2:260[base];"
        "[1:a]showwaves=s=1080x260:mode=cline:rate=25:colors=0xA883FF|0x73E7D3,"
        "format=rgba,colorkey=0x000000:0.12:0.2[viz];"
        "[base][viz]overlay=0:H-h-340:shortest=1,format=yuv420p[vout]"
    ),
}

_SUBPROCESS_ENV_ALLOWLIST = (
    "PATH",
    "HOME",
    "USER",
    "LOGNAME",
    "LANG",
    "LC_ALL",
    "TERM",
    "TZ",
    "TMPDIR",
    "SSH_AUTH_SOCK",
)

_REMOTE_IMAGE_PATH_RE = re.compile(
    r"^/home/[a-z0-9._-]+/[A-Za-z0-9._/-]+\.(?:png|jpg|jpeg|webp)$"
)

VIBE_BPM_DEFAULTS = {
    "chiptune": 138,
    "boss": 144,
    "orchestral": 112,
    "lo-fi": 82,
    "lofi": 82,
    "chill": 86,
    "synthwave": 118,
    "arcade": 132,
    "phonk": 130,
    "acoustic": 102,
    "rock": 134,
}


def build_clean_subprocess_env() -> Dict[str, str]:
    """Build a minimal allowlisted environment for ffmpeg and scp subprocesses."""
    env: Dict[str, str] = {}
    for key in _SUBPROCESS_ENV_ALLOWLIST:
        val = os.environ.get(key)
        if val is not None:
            env[key] = val
    if "PATH" not in env:
        env["PATH"] = "/usr/local/bin:/usr/bin:/bin"
    return env


def resolve_allowed_ssh_host(worker_or_node: str) -> Optional[str]:
    """Map a Diffuser worker_id or node name strictly onto the allowlisted SSH host table."""
    low = (worker_or_node or "").strip().lower()
    if not low:
        return None
    for prefix, ssh_host in ALLOWED_SSH_HOSTS.items():
        if low == prefix or low.startswith(f"{prefix}-"):
            return ssh_host
    return None


def validate_remote_image_path(path: str) -> Optional[str]:
    """Strictly validate a remote worker image path before passing to scp."""
    raw = (path or "").strip()
    if not raw or len(raw) > 512:
        return None
    if raw.startswith("-") or ".." in raw or "\n" in raw or "\r" in raw or "\x00" in raw:
        return None
    if any(ch.isspace() or ch in ";|&$`\"'\\<>()[]{}*?:" for ch in raw):
        return None
    if not _REMOTE_IMAGE_PATH_RE.fullmatch(raw):
        return None
    return raw


def _guess_bpm(sounds_like: str, requested: Any = None) -> int:
    if requested is not None and str(requested).strip() != "":
        try:
            return max(60, min(200, int(requested)))
        except (ValueError, TypeError):
            pass
    low = (sounds_like or "").lower()
    for key, bpm in VIBE_BPM_DEFAULTS.items():
        if key in low:
            return bpm
    return 122


def _default_title(about: str, sounds_like: str, mode: str) -> str:
    clean = " ".join((about or "").strip().split())
    if clean:
        words = clean.split()[:6]
        t = " ".join(words).strip(" .!?,;:")
        if t:
            return t[:1].upper() + t[1:72]
    vibe = " ".join((sounds_like or "").strip().split())
    if vibe:
        return f"{vibe[:40]} Track"
    return {
        "vocal_song": "Creator Theme Song",
        "instrumental_beat": "Studio Background Beat",
        "sfx": "Custom Sound Effect",
        "voice_intro": "Channel Voice Intro",
    }.get(mode, "AUX Creation")


def _extract_png_bytes_from_output(output: Dict[str, Any]) -> Optional[bytes]:
    target = output
    if isinstance(target.get("data"), list) and target["data"] and isinstance(target["data"][0], dict):
        target = target["data"][0]
    for key in ("image_b64", "image_base64", "b64_json", "png_b64"):
        raw = target.get(key)
        if isinstance(raw, str) and raw.strip():
            try:
                blob = base64.b64decode(raw.strip(), validate=True)
                if len(blob) >= 16:
                    return blob
            except Exception:
                continue
    return None


def _extract_remote_image_path(output: Dict[str, Any]) -> Optional[str]:
    target = output
    if isinstance(target.get("data"), list) and target["data"] and isinstance(target["data"][0], dict):
        target = target["data"][0]
    for key in ("output_path", "artifact_path", "image_path", "path"):
        val = target.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


class StudioProducer:
    def __init__(self, db: AuxDB, cfg: AuxConfig, vault: MediaVault):
        self.db = db
        self.cfg = cfg
        self.vault = vault
        self._gpu_dispatch_lock = threading.Lock()
        self._visualizer_sem = threading.Semaphore(1)
        self._retry_sleep_secs = 4.0
        self._max_busy_attempts = 4

    def _run_subprocess(self, cmd: List[str], *, timeout: int = 60) -> subprocess.CompletedProcess:
        return subprocess.run(
            cmd,
            capture_output=True,
            timeout=timeout,
            shell=False,
            check=False,
            env=build_clean_subprocess_env(),
        )

    def _http_json(
        self,
        url: str,
        method: str = "GET",
        payload: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        timeout: float = 15.0,
    ) -> Tuple[int, Any]:
        hdrs = {"Accept": "application/json"}
        if headers:
            hdrs.update(headers)
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return resp.status, (json.loads(raw) if raw.strip() else {})
        except urllib.error.HTTPError as exc:
            try:
                err_body = exc.read().decode("utf-8", errors="replace")
                return exc.code, json.loads(err_body)
            except Exception:
                return exc.code, {"error": f"http_{exc.code}"}
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
            return 0, {"error": f"transport_error:{type(exc).__name__}"}

    def _http_bytes(self, url: str, headers: Optional[Dict[str, str]] = None, timeout: float = 30.0) -> Optional[bytes]:
        req = urllib.request.Request(url, headers=headers or {}, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if 200 <= resp.status < 300:
                    return resp.read()
        except (urllib.error.URLError, TimeoutError, OSError):
            return None
        return None

    def _active_capability_workers(self) -> Dict[str, List[str]]:
        tok = self.cfg.read_diffuser_bearer()
        hdrs = {"Authorization": f"Bearer {tok}"} if tok else {}
        code, data = self._http_json(f"{self.cfg.diffuser_url}/v1/fleet/workers", "GET", headers=hdrs, timeout=5.0)
        if code != 200 or not isinstance(data, dict):
            return {}
        cap_workers: Dict[str, List[str]] = {}
        for w in data.get("workers", []):
            if not isinstance(w, dict):
                continue
            status = str(w.get("status", "")).lower()
            accepting = w.get("accepting", True)
            wid = str(w.get("worker_id") or "")
            if status == "active" and accepting:
                for c in w.get("capabilities", []):
                    cid = ""
                    if isinstance(c, dict):
                        cid = str(c.get("capability") or c.get("capability_id") or c.get("id") or "")
                    elif isinstance(c, str):
                        cid = c
                    if cid:
                        cap_workers.setdefault(cid, []).append(wid)
        return cap_workers

    def _active_diffuser_capabilities(self) -> set[str]:
        return set(self._active_capability_workers().keys())

    def _wake_gpu_for_capability(self, capability: str) -> bool:
        bearer = self.cfg.read_powerd_bearer()
        if not bearer:
            return False
        code, data = self._http_json(
            f"{self.cfg.diffuser_powerd_url}/v1/power/wake-for-job",
            "POST",
            payload={
                "capability": capability,
                "reason": "aux_studio_studio",
                "wait": True,
                "timeout_secs": 90,
            },
            headers={"Authorization": f"Bearer {bearer}"},
            timeout=95.0,
        )
        return code == 200 and isinstance(data, dict) and bool(data.get("woke", True))

    def _fetch_remote_image_scp(self, worker_or_node: str, remote_path: str, dest_path: Path) -> bool:
        ssh_host = resolve_allowed_ssh_host(worker_or_node)
        valid_path = validate_remote_image_path(remote_path)
        if not ssh_host or not valid_path:
            return False
        cmd = [
            "scp",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=15",
            "--",
            f"{ssh_host}:{valid_path}",
            str(dest_path),
        ]
        try:
            proc = self._run_subprocess(cmd, timeout=45)
        except (OSError, subprocess.TimeoutExpired):
            return False
        return proc.returncode == 0 and dest_path.is_file() and not dest_path.is_symlink() and dest_path.stat().st_size > 0

    def _normalize_thumbnail_16x9_png(self, src_path: Path, dst_png: Path) -> bool:
        """Crop-scale any image cleanly to 1280x720 16:9 PNG using ffmpeg with shell=False and clean env."""
        cmd = [
            self.cfg.ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(src_path),
            "-vf",
            "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720",
            "-frames:v",
            "1",
            str(dst_png),
        ]
        try:
            proc = self._run_subprocess(cmd, timeout=45)
        except (OSError, subprocess.TimeoutExpired):
            return False
        if proc.returncode != 0 or not dst_png.is_file() or dst_png.is_symlink():
            return False
        try:
            with dst_png.open("rb") as fp:
                head = fp.read(len(PNG_MAGIC))
            return head == PNG_MAGIC
        except OSError:
            return False

    def _serialize_job(self, row: Any) -> Dict[str, Any]:
        vault_item_id = row["vault_item_id"]
        vault_item = self.vault.get_item(str(vault_item_id)) if vault_item_id else None
        return {
            "id": str(row["id"]),
            "kind": str(row["kind"]),
            "title": str(row["title"]),
            "status": str(row["status"]),
            "stage_label": str(row["stage_label"]),
            "progress_pct": int(row["progress_pct"]),
            "wol_triggered": bool(row["wol_triggered"]),
            "vault_item_id": vault_item_id,
            "vault_item": vault_item,
            "project_id": row["project_id"],
            "error": row["error"],
            "created_at": utc_now_iso(int(row["created_at"])),
            "updated_at": utc_now_iso(int(row["updated_at"])),
        }

    def _update_job(
        self,
        job_id: str,
        *,
        status: str,
        stage_label: str,
        progress_pct: int,
        wol_triggered: Optional[bool] = None,
        vault_item_id: Optional[str] = None,
        error: Optional[str] = None,
    ) -> None:
        ts = int(time.time())
        with self.db.transaction() as conn:
            if wol_triggered is not None:
                conn.execute(
                    "UPDATE studio_jobs SET status=?, stage_label=?, progress_pct=?, wol_triggered=?, "
                    "vault_item_id=COALESCE(?, vault_item_id), error=?, updated_at=? WHERE id=?",
                    (status, stage_label, progress_pct, 1 if wol_triggered else 0, vault_item_id, error, ts, job_id),
                )
            else:
                conn.execute(
                    "UPDATE studio_jobs SET status=?, stage_label=?, progress_pct=?, "
                    "vault_item_id=COALESCE(?, vault_item_id), error=?, updated_at=? WHERE id=?",
                    (status, stage_label, progress_pct, vault_item_id, error, ts, job_id),
                )

    def list_jobs(self, limit: int = 25) -> Dict[str, Any]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM studio_jobs ORDER BY created_at DESC LIMIT ?",
                (max(1, min(100, int(limit))),),
            ).fetchall()
        return {"ok": True, "jobs": [self._serialize_job(r) for r in rows]}

    def get_job(self, job_id: str) -> Tuple[int, Dict[str, Any]]:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM studio_jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return 404, {"ok": False, "error": "not_found", "message": "Studio job not found."}
        return 200, {"ok": True, "job": self._serialize_job(row)}

    def generate_lyrics(
        self,
        body: Dict[str, Any],
        llm_fn: Optional[Callable[[str, str], Optional[str]]] = None,
    ) -> Tuple[int, Dict[str, Any]]:
        sounds_like = " ".join(str(body.get("sounds_like", "Upbeat Chiptune")).strip().split())[:180]
        about = " ".join(str(body.get("about", "")).strip().split())[:300]
        if not about:
            return 400, {"ok": False, "error": "about_required", "message": "Tell AUX what your song is about!"}
        safety = check_kid_safe(f"{sounds_like} {about} {body.get('title', '')}")
        if not safety.allowed:
            return 400, {"ok": False, "blocked": True, "error": safety.category, "message": safety.friendly_message}

        title = str(body.get("title") or "").strip() or _default_title(about, sounds_like, "vocal_song")
        bpm = _guess_bpm(sounds_like, body.get("bpm"))

        fallback_lyrics = (
            "[Verse 1]\n"
            "Loading up the world, got my diamond gear bright,\n"
            f"Story of {about[:64]}, jumping straight into the fight!\n"
            "Torches on the wall, hear the rhythm start to climb,\n"
            "Every single block is shining right on time!\n\n"
            "[Chorus]\n"
            f"Whoa, turn it up, {title}!\n"
            "Hands on the controls, we are ready to go!\n"
            "Pixel skies glowing in purple and teal,\n"
            "MyCraft legend, you know how we feel!\n\n"
            "[Verse 2]\n"
            "Half a heart left, gotta make the big leap,\n"
            "Secrets in the shadows while the echoes go deep!\n"
            "Hit the clutch play and we land on our feet,\n"
            "Victory anthem on an unstoppable beat!\n\n"
            "[Chorus]\n"
            f"Whoa, turn it up, {title}!\n"
            "Hands on the controls, we are ready to go!\n"
            "Pixel skies glowing in purple and teal,\n"
            "MyCraft legend, you know how we feel!\n"
        )

        lyrics = fallback_lyrics
        if llm_fn is not None:
            sys_prompt = (
                "You are AUX, a kid-safe songwriter for an 11-year-old gaming & YouTube creator. "
                "Write catchy, upbeat, 100% clean song lyrics with [Verse 1], [Chorus], [Verse 2], [Chorus] tags. "
                "Keep it short (12 to 18 lines), fun, and singable. Zero profanity, zero em dashes or en dashes."
            )
            generated = llm_fn(sys_prompt, f"Style: {sounds_like}. Song topic: {about}. Title: {title}.")
            if generated and len(generated.strip()) >= 40:
                if check_kid_safe(generated).allowed:
                    lyrics = generated.strip()[:2500]

        return 200, {
            "ok": True,
            "title": title,
            "lyrics": lyrics,
            "bpm": bpm,
            "style_tags": sounds_like,
        }

    def _normalize_audio_with_ffmpeg(self, raw_path: Path, item_dir: Path) -> Tuple[bool, List[str], float]:
        """Master raw audio into normalized track.mp3 and track.wav using ffmpeg with shell=False and clean env."""
        mp3_path = item_dir / "track.mp3"
        wav_path = item_dir / "track.wav"

        cmd_wav = [
            self.cfg.ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(raw_path),
            "-af",
            "loudnorm=I=-14:TP=-1.5:LRA=11",
            "-ar",
            "44100",
            "-ac",
            "2",
            str(wav_path),
        ]
        cmd_mp3 = [
            self.cfg.ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(wav_path),
            "-c:a",
            "libmp3lame",
            "-b:a",
            "192k",
            str(mp3_path),
        ]
        try:
            p1 = self._run_subprocess(cmd_wav, timeout=90)
            if p1.returncode != 0 or not wav_path.is_file():
                return False, [], 0.0
            p2 = self._run_subprocess(cmd_mp3, timeout=90)
            formats = ["wav"]
            if p2.returncode == 0 and mp3_path.is_file():
                formats.insert(0, "mp3")
        except (OSError, subprocess.TimeoutExpired):
            return False, [], 0.0

        dur = 0.0
        try:
            data_bytes = max(0, wav_path.stat().st_size - 44)
            dur = round(data_bytes / 176400.0, 2)
        except OSError:
            pass
        return True, formats, dur

    def _execute_music_job(self, job_id: str, params: Dict[str, Any]) -> None:
        mode = params["mode"]
        sounds_like = params["sounds_like"]
        about = params["about"]
        duration_secs = float(params["duration_secs"])
        lyrics = params.get("lyrics", "")
        bpm = int(params["bpm"])
        title = params["title"]
        project_id = params.get("project_id")

        needed_caps = {
            "vocal_song": ["voice.music.hq/v1"],
            "instrumental_beat": ["voice.music.hq/v1", "gen.music.musicgen/v1"],
            "sfx": ["voice.sfx.local/v1"],
            "voice_intro": ["voice.tts.qwen/v1", "voice.tts.kokoro/v1", "audio.tts.kokoro/v1"],
        }[mode]

        with self._gpu_dispatch_lock:
            active_caps = self._active_diffuser_capabilities()
            wol_triggered = False
            if not any(cap in active_caps for cap in needed_caps):
                wol_triggered = True
                self._update_job(
                    job_id,
                    status="WAKING_GPU",
                    stage_label="Starting studio computer...",
                    progress_pct=18,
                    wol_triggered=True,
                )
                self._wake_gpu_for_capability(needed_caps[0])
                active_caps = self._active_diffuser_capabilities()

            gen_label = {
                "vocal_song": "Writing the music...",
                "instrumental_beat": "Cooking up your beat...",
                "sfx": "Creating your sound effect...",
                "voice_intro": "Recording your voice intro...",
            }[mode]
            self._update_job(
                job_id,
                status="GENERATING",
                stage_label=gen_label,
                progress_pct=45,
                wol_triggered=wol_triggered,
            )

            if mode == "vocal_song":
                final_lyrics = lyrics.strip()
                if not final_lyrics:
                    _, lyr_res = self.generate_lyrics({"sounds_like": sounds_like, "about": about, "title": title})
                    final_lyrics = lyr_res.get("lyrics", "")
                url = f"{self.cfg.voice_studio_url}/api/v1/music/generate"
                req_payload = {
                    "prompt": f"{sounds_like}, upbeat kid-friendly song about {about}",
                    "backend": "voice.music.hq/v1",
                    "duration_secs": duration_secs,
                    "instrumental": False,
                    "lyrics": final_lyrics,
                    "style_tags": sounds_like,
                    "bpm": bpm,
                    "vocal_language": "en",
                }
                req_timeout = 360.0
            elif mode == "instrumental_beat":
                backend = "voice.music.hq/v1" if "voice.music.hq/v1" in active_caps else "auto"
                url = f"{self.cfg.voice_studio_url}/api/v1/music/generate"
                req_payload = {
                    "prompt": f"{sounds_like}, background gaming underscore inspired by {about}",
                    "backend": backend,
                    "duration_secs": duration_secs,
                    "instrumental": True,
                    "style_tags": sounds_like,
                    "bpm": bpm,
                }
                req_timeout = 360.0
            elif mode == "sfx":
                prompt = f"{about}, {sounds_like} sound effect" if sounds_like else about
                url = f"{self.cfg.voice_studio_url}/api/v1/sfx/generate"
                req_payload = {
                    "prompt": prompt,
                    "backend": "voice.sfx.local/v1",
                    "duration_secs": min(30.0, max(2.0, duration_secs)),
                }
                req_timeout = 240.0
            else:
                speech_text = lyrics.strip() or about
                engine = "voice.tts.qwen/v1" if "voice.tts.qwen/v1" in active_caps else "voice.tts.kokoro/v1"
                url = f"{self.cfg.voice_studio_url}/api/v1/tts/generate"
                req_payload = {
                    "text": speech_text[:1000],
                    "engine": engine,
                    "voice_description": f"Energetic friendly gaming announcer, {sounds_like}",
                    "output_format": "wav",
                    "language": "English",
                }
                req_timeout = 180.0

            code = 0
            resp: Any = {}
            for attempt in range(1, self._max_busy_attempts + 1):
                code, resp = self._http_json(url, "POST", payload=req_payload, timeout=req_timeout)
                if code in BUSY_HTTP_STATUSES and attempt < self._max_busy_attempts:
                    self._update_job(
                        job_id,
                        status="GENERATING",
                        stage_label="Waiting for studio GPU turn...",
                        progress_pct=35,
                        wol_triggered=wol_triggered,
                    )
                    time.sleep(self._retry_sleep_secs)
                    continue
                break

            if code != 200 or not isinstance(resp, dict) or not resp.get("ok", True):
                detail = ""
                if isinstance(resp, dict):
                    detail = str(resp.get("detail") or resp.get("error") or "")
                self._update_job(
                    job_id,
                    status="FAILED",
                    stage_label="Studio computer is taking a nap right now.",
                    progress_pct=100,
                    error=detail or "Could not reach music engine right now. Try again in a minute!",
                )
                return

            audio_bytes: Optional[bytes] = None
            audio_url = str(resp.get("audio_url") or "").strip()
            if audio_url:
                full_url = audio_url if audio_url.startswith("http") else f"{self.cfg.voice_studio_url}{audio_url}"
                audio_bytes = self._http_bytes(full_url, timeout=30.0)
            if audio_bytes is None and resp.get("artifact_path"):
                ap = Path(str(resp["artifact_path"]))
                if ap.is_file() and not ap.is_symlink():
                    try:
                        audio_bytes = ap.read_bytes()
                    except OSError:
                        audio_bytes = None

        if not audio_bytes:
            self._update_job(
                job_id,
                status="FAILED",
                stage_label="Audio file could not be downloaded.",
                progress_pct=100,
                error="Music engine finished, but audio download was empty.",
            )
            return

        self._update_job(job_id, status="MASTERING", stage_label="Polishing audio...", progress_pct=82)
        item_id, item_dir = self.vault.create_item_dir()
        raw_path = item_dir / "raw_input.audio"
        raw_path.write_bytes(audio_bytes)
        ok_norm, formats, measured_dur = self._normalize_audio_with_ffmpeg(raw_path, item_dir)
        try:
            raw_path.unlink()
        except OSError:
            pass

        if not ok_norm or not formats:
            self._update_job(
                job_id,
                status="FAILED",
                stage_label="Audio polishing failed.",
                progress_pct=100,
                error="Could not master audio into MP3 and WAV.",
            )
            return

        final_dur = float(resp.get("duration_secs") or measured_dur or duration_secs)
        self.vault.register_item(
            item_id=item_id,
            kind=mode,
            title=title,
            prompt=f"{sounds_like} | {about}",
            sounds_like=sounds_like,
            about=about,
            duration_secs=final_dur,
            formats=formats,
            project_id=project_id,
        )
        self._update_job(
            job_id,
            status="READY",
            stage_label="Ready!",
            progress_pct=100,
            vault_item_id=item_id,
        )

    def start_music_job(self, body: Dict[str, Any], *, async_run: bool = True) -> Tuple[int, Dict[str, Any]]:
        mode = str(body.get("mode", "vocal_song")).strip().lower()
        if mode not in VALID_AUDIO_MODES:
            return 400, {"ok": False, "error": "invalid_mode", "message": "Mode must be vocal_song, instrumental_beat, sfx, or voice_intro."}

        sounds_like = " ".join(str(body.get("sounds_like", "Chiptune Boss")).strip().split())[:200]
        about = " ".join(str(body.get("about", "")).strip().split())[:400]
        lyrics = str(body.get("lyrics") or "").strip()[:3000]
        if not about and not lyrics:
            return 400, {"ok": False, "error": "about_required", "message": "Tell AUX what your creation is about!"}

        title = " ".join(str(body.get("title") or "").strip().split())[:100] or _default_title(about, sounds_like, mode)
        safety = check_kid_safe(f"{sounds_like} {about} {lyrics} {title}")
        if not safety.allowed:
            return 400, {"ok": False, "blocked": True, "error": safety.category, "message": safety.friendly_message}

        raw_dur = body.get("duration_secs", 30 if mode in ("vocal_song", "instrumental_beat") else 8)
        try:
            dur = float(raw_dur)
        except (ValueError, TypeError):
            dur = 30.0
        if mode in ("vocal_song", "instrumental_beat"):
            dur = max(15.0, min(90.0, dur))
        elif mode == "sfx":
            dur = max(2.0, min(30.0, dur))
        else:
            dur = max(3.0, min(60.0, dur))

        bpm = _guess_bpm(sounds_like, body.get("bpm"))
        project_id = str(body.get("project_id") or "").strip() or None
        if project_id:
            with self.db.read() as conn:
                if not conn.execute("SELECT id FROM youtube_projects WHERE id = ?", (project_id,)).fetchone():
                    project_id = None

        job_id = f"job_{uuid.uuid4().hex[:12]}"
        ts = int(time.time())
        params = {
            "mode": mode,
            "sounds_like": sounds_like,
            "about": about,
            "duration_secs": dur,
            "lyrics": lyrics,
            "bpm": bpm,
            "title": title,
            "project_id": project_id,
        }
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO studio_jobs(id, kind, title, status, stage_label, progress_pct, wol_triggered, project_id, payload_json, created_at, updated_at) "
                "VALUES (?, ?, ?, 'QUEUED', 'Getting the studio ready...', 5, 0, ?, ?, ?, ?)",
                (job_id, mode, title, project_id, json.dumps(params), ts, ts),
            )
            row = conn.execute("SELECT * FROM studio_jobs WHERE id = ?", (job_id,)).fetchone()

        if async_run:
            t = threading.Thread(target=self._execute_music_job, args=(job_id, params), daemon=True)
            t.start()
        else:
            self._execute_music_job(job_id, params)
            with self.db.read() as conn:
                row = conn.execute("SELECT * FROM studio_jobs WHERE id = ?", (job_id,)).fetchone()

        return 202, {"ok": True, "job": self._serialize_job(row)}

    def _execute_thumbnail_job(self, job_id: str, params: Dict[str, Any]) -> None:
        prompt = params["prompt"]
        title = params["title"]
        style = params.get("style", "")
        project_id = params.get("project_id")

        needed_caps = ["gen.image.hq/v1", "gen.image.sdxl/v1"]

        with self._gpu_dispatch_lock:
            cap_workers = self._active_capability_workers()
            active_caps = set(cap_workers.keys())
            wol_triggered = False
            if not any(cap in active_caps for cap in needed_caps):
                wol_triggered = True
                self._update_job(
                    job_id,
                    status="WAKING_GPU",
                    stage_label="Starting studio computer...",
                    progress_pct=18,
                    wol_triggered=True,
                )
                self._wake_gpu_for_capability("gen.image.sdxl/v1")
                cap_workers = self._active_capability_workers()
                active_caps = set(cap_workers.keys())

            self._update_job(
                job_id,
                status="GENERATING",
                stage_label="Drawing your 16:9 thumbnail...",
                progress_pct=50,
                wol_triggered=wol_triggered,
            )

            cap = "gen.image.hq/v1" if "gen.image.hq/v1" in active_caps else "gen.image.sdxl/v1"
            candidate_worker = (cap_workers.get(cap) or [""])[0]
            steps = 20 if cap == "gen.image.hq/v1" else 4
            full_prompt = (
                f"Vibrant 16:9 YouTube gaming thumbnail artwork, {style + ', ' if style else ''}"
                f"{prompt}, crisp dramatic lighting, vivid colors, kid-friendly adventure style, zero text"
            )
            tok = self.cfg.read_diffuser_bearer()

            code = 0
            resp: Any = {}
            for attempt in range(1, self._max_busy_attempts + 1):
                hdrs = {"Idempotency-Key": f"aux-thumb-{job_id}-a{attempt}"}
                if tok:
                    hdrs["Authorization"] = f"Bearer {tok}"
                code, resp = self._http_json(
                    f"{self.cfg.diffuser_url}/v1/fleet/jobs",
                    "POST",
                    payload={
                        "capability": cap,
                        "timeout_secs": 180,
                        "input": {
                            "prompt": full_prompt,
                            "width": 1024,
                            "height": 576,
                            "steps": steps,
                        },
                    },
                    headers=hdrs,
                    timeout=190.0,
                )
                if code in BUSY_HTTP_STATUSES and attempt < self._max_busy_attempts:
                    self._update_job(
                        job_id,
                        status="GENERATING",
                        stage_label="Waiting for art GPU turn...",
                        progress_pct=40,
                        wol_triggered=wol_triggered,
                    )
                    time.sleep(self._retry_sleep_secs)
                    continue
                break

        if code not in (200, 201) or not isinstance(resp, dict):
            detail = ""
            if isinstance(resp, dict):
                err_obj = resp.get("error")
                if isinstance(err_obj, dict):
                    detail = str(err_obj.get("message") or err_obj.get("code") or "")
                elif err_obj:
                    detail = str(err_obj)
            self._update_job(
                job_id,
                status="FAILED",
                stage_label="Thumbnail painter is resting right now.",
                progress_pct=100,
                error=detail or "Image GPU was not available right now. Try again in a minute!",
            )
            return

        output = resp.get("output") or resp.get("result") or resp
        if not isinstance(output, dict):
            output = {}

        self._update_job(job_id, status="MASTERING", stage_label="Formatting 16:9 PNG for My Vault...", progress_pct=85)
        item_id, item_dir = self.vault.create_item_dir()
        raw_img = item_dir / "raw_img.bin"
        png_path = item_dir / "thumb.png"

        fetched = False
        img_bytes = _extract_png_bytes_from_output(output)
        if img_bytes:
            raw_img.write_bytes(img_bytes)
            fetched = True
        else:
            remote_path = _extract_remote_image_path(output)
            if remote_path:
                worker_hint = str(
                    resp.get("worker_id")
                    or output.get("worker_id")
                    or output.get("node")
                    or candidate_worker
                    or ""
                )
                fetched = self._fetch_remote_image_scp(worker_hint, remote_path, raw_img)

        if not fetched or not raw_img.is_file():
            try:
                if raw_img.exists():
                    raw_img.unlink()
                item_dir.rmdir()
            except OSError:
                pass
            self._update_job(
                job_id,
                status="FAILED",
                stage_label="Thumbnail image could not be fetched.",
                progress_pct=100,
                error="Image worker did not return fetchable image data.",
            )
            return

        ok_png = self._normalize_thumbnail_16x9_png(raw_img, png_path)
        try:
            raw_img.unlink()
        except OSError:
            pass

        if not ok_png:
            try:
                if png_path.exists():
                    png_path.unlink()
                item_dir.rmdir()
            except OSError:
                pass
            self._update_job(
                job_id,
                status="FAILED",
                stage_label="Could not format 16:9 thumbnail PNG.",
                progress_pct=100,
                error="Thumbnail 16:9 PNG normalization failed.",
            )
            return

        self.vault.register_item(
            item_id=item_id,
            kind="thumbnail",
            title=title,
            prompt=prompt,
            sounds_like=style,
            about=prompt,
            duration_secs=0.0,
            formats=["png"],
            project_id=project_id,
        )
        self._update_job(
            job_id,
            status="READY",
            stage_label="Ready!",
            progress_pct=100,
            vault_item_id=item_id,
        )

    def start_thumbnail_job(self, body: Dict[str, Any], *, async_run: bool = True) -> Tuple[int, Dict[str, Any]]:
        prompt = " ".join(str(body.get("prompt", "")).strip().split())[:500]
        if not prompt:
            return 400, {"ok": False, "error": "prompt_required", "message": "Describe the cool thumbnail scene you want!"}
        style = " ".join(str(body.get("style", "")).strip().split())[:120]
        title = " ".join(str(body.get("title") or "").strip().split())[:100] or _default_title(prompt, style, "thumbnail")
        safety = check_kid_safe(f"{prompt} {style} {title}")
        if not safety.allowed:
            return 400, {"ok": False, "blocked": True, "error": safety.category, "message": safety.friendly_message}

        project_id = str(body.get("project_id") or "").strip() or None
        if project_id:
            with self.db.read() as conn:
                if not conn.execute("SELECT id FROM youtube_projects WHERE id = ?", (project_id,)).fetchone():
                    project_id = None

        job_id = f"job_{uuid.uuid4().hex[:12]}"
        ts = int(time.time())
        params = {"prompt": prompt, "style": style, "title": title, "project_id": project_id}
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO studio_jobs(id, kind, title, status, stage_label, progress_pct, wol_triggered, project_id, payload_json, created_at, updated_at) "
                "VALUES (?, 'thumbnail', ?, 'QUEUED', 'Getting the art studio ready...', 5, 0, ?, ?, ?, ?)",
                (job_id, title, project_id, json.dumps(params), ts, ts),
            )
            row = conn.execute("SELECT * FROM studio_jobs WHERE id = ?", (job_id,)).fetchone()

        if async_run:
            t = threading.Thread(target=self._execute_thumbnail_job, args=(job_id, params), daemon=True)
            t.start()
        else:
            self._execute_thumbnail_job(job_id, params)
            with self.db.read() as conn:
                row = conn.execute("SELECT * FROM studio_jobs WHERE id = ?", (job_id,)).fetchone()

        return 202, {"ok": True, "job": self._serialize_job(row)}

    def _execute_visualizer_job(self, job_id: str, params: Dict[str, Any]) -> None:
        item_id = params["item_id"]
        aspect = params["aspect"]
        mode = params["mode"]
        cover_item_id = params.get("cover_item_id")

        item_row = self.vault.get_item_row(item_id)
        if not item_row:
            self._update_job(job_id, status="FAILED", stage_label="Song not found in Vault.", progress_pct=100, error="item_not_found")
            return

        rel_dir = str(item_row["rel_dir"])
        audio_path = None
        for cand in ("track.wav", "track.mp3"):
            p = safe_resolve_under_media(self.vault.media_dir, rel_dir, cand)
            if p is not None and p.is_file() and not p.is_symlink():
                audio_path = p
                break
        if audio_path is None:
            self._update_job(job_id, status="FAILED", stage_label="Audio file missing.", progress_pct=100, error="audio_missing")
            return

        out_fmt = "shorts_mp4" if aspect == "9:16" else "mp4"
        out_name = "visualizer_9x16.mp4" if aspect == "9:16" else "visualizer_16x9.mp4"
        final_mp4 = safe_resolve_under_media(self.vault.media_dir, rel_dir, out_name)
        tmp_mp4 = safe_resolve_under_media(self.vault.media_dir, rel_dir, f"tmp_viz_{uuid.uuid4().hex[:10]}.mp4")
        if final_mp4 is None or tmp_mp4 is None:
            self._update_job(job_id, status="FAILED", stage_label="Unsafe media path.", progress_pct=100, error="invalid_media_path")
            return

        cover_path: Optional[Path] = None
        cover_row: Optional[Any] = None
        temp_cover_path: Optional[Path] = None
        if cover_item_id:
            crow = self.vault.get_item_row(str(cover_item_id))
            if crow and str(crow["category"]) == "thumbnail":
                cp = safe_resolve_under_media(self.vault.media_dir, str(crow["rel_dir"]), "thumb.png")
                if cp is not None and cp.is_file() and not cp.is_symlink():
                    cover_path = cp
                    cover_row = crow
        if cover_path is None:
            linked_crow = self.vault.find_linked_thumbnail_row(item_row)
            if linked_crow is not None:
                cp = safe_resolve_under_media(self.vault.media_dir, str(linked_crow["rel_dir"]), "thumb.png")
                if cp is not None and cp.is_file() and not cp.is_symlink():
                    cover_path = cp
                    cover_row = linked_crow
        if cover_path is None:
            temp_cover_path = safe_resolve_under_media(self.vault.media_dir, rel_dir, f"tmp_cover_{uuid.uuid4().hex[:8]}.png")
            if temp_cover_path is not None:
                temp_cover_path.write_bytes(build_astra_gradient_png(320, 180 if aspect == "16:9" else 320))
                cover_path = temp_cover_path

        if cover_path is None:
            self._update_job(job_id, status="FAILED", stage_label="Cover setup failed.", progress_pct=100, error="cover_failed")
            return

        filter_complex = VISUALIZER_FILTER_GRAPHS[(aspect, mode)]
        max_secs = "60" if aspect == "9:16" else "180"
        stage_msg = "Rendering 9:16 Short..." if aspect == "9:16" else "Rendering 16:9 music video..."

        with self._visualizer_sem:
            self._update_job(job_id, status="GENERATING", stage_label=stage_msg, progress_pct=45)
            cmd = [
                self.cfg.ffmpeg_bin,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-loop",
                "1",
                "-framerate",
                "25",
                "-i",
                str(cover_path),
                "-i",
                str(audio_path),
                "-filter_complex",
                filter_complex,
                "-map",
                "[vout]",
                "-map",
                "1:a",
                "-t",
                max_secs,
                "-af",
                "loudnorm=I=-14:TP=-1.5:LRA=11",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "21",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
                "-shortest",
                str(tmp_mp4),
            ]
            try:
                proc = self._run_subprocess(cmd, timeout=180)
                if proc.returncode != 0 or not tmp_mp4.is_file() or tmp_mp4.is_symlink() or tmp_mp4.stat().st_size == 0:
                    raise RuntimeError(f"rc_{proc.returncode}")
                os.replace(str(tmp_mp4), str(final_mp4))
            except subprocess.TimeoutExpired:
                self._cleanup_file(tmp_mp4)
                self._cleanup_file(temp_cover_path)
                self._update_job(
                    job_id,
                    status="FAILED",
                    stage_label="Video render timed out.",
                    progress_pct=100,
                    error="ffmpeg_failed:TimeoutExpired",
                )
                return
            except Exception as exc:
                self._cleanup_file(tmp_mp4)
                self._cleanup_file(temp_cover_path)
                err_tag = str(exc) if str(exc).startswith("rc_") else type(exc).__name__
                self._update_job(
                    job_id,
                    status="FAILED",
                    stage_label="Video render failed.",
                    progress_pct=100,
                    error=f"ffmpeg_failed:{err_tag}",
                )
                return
            finally:
                self._cleanup_file(temp_cover_path)

        # R6-C: Record visualizer cover binding + effective min(song.expires_at, cover.expires_at) atomically.
        effective_expires_at = int(item_row["expires_at"])
        resolved_cover_id = ""
        if cover_row is not None:
            effective_expires_at = min(effective_expires_at, int(cover_row["expires_at"]))
            resolved_cover_id = str(cover_row["id"])
        meta_name = "visualizer_9x16.meta.json" if aspect == "9:16" else "visualizer_16x9.meta.json"
        meta_final = safe_resolve_under_media(self.vault.media_dir, rel_dir, meta_name)
        meta_tmp = safe_resolve_under_media(self.vault.media_dir, rel_dir, f"tmp_vmeta_{uuid.uuid4().hex[:8]}.json")
        if meta_final is not None and meta_tmp is not None:
            meta_payload = json.dumps(
                {
                    "cover_item_id": resolved_cover_id,
                    "expires_at": effective_expires_at,
                    "rendered_at": int(time.time()),
                },
                sort_keys=True,
            ).encode("utf-8")
            mflags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
            try:
                mfd = os.open(str(meta_tmp), mflags, 0o600)
                try:
                    with os.fdopen(mfd, "wb") as mfp:
                        mfp.write(meta_payload)
                        mfp.flush()
                        os.fsync(mfp.fileno())
                except Exception:
                    try:
                        os.close(mfd)
                    except OSError:
                        pass
                    raise
                os.replace(str(meta_tmp), str(meta_final))
            except Exception:
                self._cleanup_file(meta_tmp)

        self.vault.add_format(item_id, out_fmt)
        award_milestone(self.db, "video_ready", ref_id=item_id, ref_kind="vault", ref_title=str(item_row["title"]))
        self._update_job(
            job_id,
            status="READY",
            stage_label="Ready!",
            progress_pct=100,
            vault_item_id=item_id,
        )

    @staticmethod
    def _cleanup_file(path: Optional[Path]) -> None:
        if path is not None:
            try:
                if path.exists() or path.is_symlink():
                    path.unlink()
            except OSError:
                pass

    def find_active_visualizer_job(
        self,
        item_id: str,
        *,
        aspect: str = "16:9",
        cover_item_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Return an in-flight visualizer job for the same (item_id, aspect, cover_item_id) to prevent duplicate renders."""
        kind = "visualizer_9x16" if aspect == "9:16" else "visualizer_16x9"
        target_cover = str(cover_item_id or "").strip()
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM studio_jobs WHERE kind = ? AND vault_item_id = ? "
                "AND status IN ('QUEUED', 'WAKING_GPU', 'GENERATING', 'MASTERING') "
                "ORDER BY created_at DESC LIMIT 5",
                (kind, item_id),
            ).fetchall()
        for r in rows:
            try:
                payload = json.loads(str(r["payload_json"] or "{}"))
            except ValueError:
                payload = {}
            job_cover = str(payload.get("cover_item_id") or "").strip()
            if job_cover == target_cover:
                return self._serialize_job(r)
        return None

    def start_visualizer_job(
        self,
        item_id: str,
        body: Dict[str, Any],
        *,
        async_run: bool = True,
    ) -> Tuple[int, Dict[str, Any]]:
        row = self.vault.get_item_row(item_id)
        if not row:
            return 404, {"ok": False, "error": "not_found", "message": "Vault item not found."}
        if str(row["category"]) in ("thumbnail", "pack_icon"):
            return 400, {"ok": False, "error": "audio_required", "message": "Visualizer videos can only be rendered from audio tracks."}

        aspect = str(body.get("aspect", "16:9")).strip()
        if aspect not in VALID_VIZ_ASPECTS:
            return 400, {"ok": False, "error": "invalid_aspect", "message": "Aspect must be 16:9 or 9:16."}

        mode = str(body.get("mode") or body.get("style") or "bars").strip().lower()
        if mode not in VALID_VIZ_MODES:
            return 400, {"ok": False, "error": "invalid_mode", "message": "Visualizer mode must be bars or wave."}

        cover_item_id = str(body.get("cover_item_id") or "").strip() or None
        kind = "visualizer_9x16" if aspect == "9:16" else "visualizer_16x9"
        title = f"{str(row['title'])} ({'Short 9:16' if aspect == '9:16' else 'Video 16:9'})"
        job_id = f"job_{uuid.uuid4().hex[:12]}"
        ts = int(time.time())
        params = {
            "item_id": item_id,
            "aspect": aspect,
            "mode": mode,
            "cover_item_id": cover_item_id,
        }
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO studio_jobs(id, kind, title, status, stage_label, progress_pct, wol_triggered, vault_item_id, project_id, payload_json, created_at, updated_at) "
                "VALUES (?, ?, ?, 'QUEUED', 'Queued for video studio...', 10, 0, ?, ?, ?, ?, ?)",
                (job_id, kind, title[:120], item_id, row["project_id"], json.dumps(params), ts, ts),
            )
            jrow = conn.execute("SELECT * FROM studio_jobs WHERE id = ?", (job_id,)).fetchone()

        if async_run:
            t = threading.Thread(target=self._execute_visualizer_job, args=(job_id, params), daemon=True)
            t.start()
        else:
            self._execute_visualizer_job(job_id, params)
            with self.db.read() as conn:
                jrow = conn.execute("SELECT * FROM studio_jobs WHERE id = ?", (job_id,)).fetchone()

        return 202, {"ok": True, "job": self._serialize_job(jrow)}

    def _find_audio_source(self, item_row: Any) -> Optional[Path]:
        rel_dir = str(item_row["rel_dir"])
        for cand in ("track.wav", "track.mp3"):
            p = safe_resolve_under_media(self.vault.media_dir, rel_dir, cand)
            if p is not None and p.is_file() and not p.is_symlink():
                return p
        return None

    def create_seamless_loop(self, item_id: str, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        """R2-A: Render a mathematically sample-continuous seamless loop into a NEW Vault item inheriting expires_at."""
        src_row = self.vault.get_item_row(item_id)
        if not src_row:
            return 404, {"ok": False, "error": "not_found", "message": "Vault audio item not found."}
        if str(src_row["category"]) in ("thumbnail", "pack_icon"):
            return 400, {"ok": False, "error": "audio_required", "message": "Loops can only be made from audio items."}

        src_path = self._find_audio_source(src_row)
        if src_path is None:
            return 404, {"ok": False, "error": "audio_missing", "message": "Source audio file is missing."}

        source_dur = self.vault.probe_audio_duration(src_row)
        if source_dur < 1.0:
            return 400, {"ok": False, "error": "source_too_short", "message": "Audio clip must be at least 1 second long to loop."}

        try:
            start = float(body.get("start", 0.0))
            end = float(body.get("end", source_dur))
            crossfade = float(body.get("crossfade", 0.5))
        except (TypeError, ValueError):
            return 400, {"ok": False, "error": "invalid_loop_params", "message": "Start, end, and crossfade must be valid numbers."}

        if not (math.isfinite(start) and math.isfinite(end) and math.isfinite(crossfade)):
            return 400, {"ok": False, "error": "invalid_loop_params", "message": "Start, end, and crossfade must be finite numbers."}

        if start < 0.0 or end > (source_dur + 0.05) or start >= end:
            return 400, {"ok": False, "error": "invalid_loop_params", "message": f"Loop range must stay between 0 and {source_dur:.2f}s."}

        end = min(end, source_dur)
        span = end - start
        if span < 1.0 or span > 180.0:
            return 400, {"ok": False, "error": "invalid_loop_params", "message": "Loop selection must be between 1.0s and 180.0s."}

        max_fade = min(2.5, span / 3.0)
        if crossfade < 0.05 or crossfade > max_fade + 1e-6:
            return 400, {
                "ok": False,
                "error": "invalid_loop_params",
                "message": f"Crossfade must be between 0.05s and {max_fade:.2f}s for this loop length.",
            }
        crossfade = min(crossfade, max_fade)

        raw_title = " ".join(str(body.get("title") or "").strip().split())[:100]
        if raw_title:
            safety = check_kid_safe(raw_title)
            if not safety.allowed:
                return 400, {"ok": False, "blocked": True, "error": safety.category, "message": safety.friendly_message}
            new_title = raw_title
        else:
            new_title = f"{str(src_row['title'])[:88]} (Loop)"

        # Static numeric-only filtergraph (ZERO user strings!):
        # rest = C[S+F .. E], head = C[S .. S+F+0.005], acrossfade(rest, head, d=F, qsin)
        split_pt = start + crossfade
        head_end = min(source_dur, split_pt + 0.005)
        filter_complex = (
            f"[0:a]atrim=start={split_pt:.3f}:end={end:.3f},asetpts=PTS-STARTPTS[rest];"
            f"[0:a]atrim=start={start:.3f}:end={head_end:.3f},asetpts=PTS-STARTPTS[head];"
            f"[rest][head]acrossfade=d={crossfade:.3f}:c1=qsin:c2=qsin,"
            "loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
        )

        new_id, new_dir = self.vault.create_item_dir()
        tmp_wav = new_dir / f"tmp_loop_{uuid.uuid4().hex[:8]}.wav"
        tmp_mp3 = new_dir / f"tmp_loop_{uuid.uuid4().hex[:8]}.mp3"
        final_wav = new_dir / "track.wav"
        final_mp3 = new_dir / "track.mp3"

        with self._visualizer_sem:
            cmd_wav = [
                self.cfg.ffmpeg_bin,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(src_path),
                "-filter_complex",
                filter_complex,
                "-map",
                "[aout]",
                "-t",
                "180",
                "-ar",
                "44100",
                "-ac",
                "2",
                str(tmp_wav),
            ]
            try:
                p1 = self._run_subprocess(cmd_wav, timeout=90)
                if p1.returncode != 0 or not tmp_wav.is_file() or tmp_wav.stat().st_size <= 44:
                    raise RuntimeError(f"rc_{p1.returncode}")
                cmd_mp3 = [
                    self.cfg.ffmpeg_bin,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(tmp_wav),
                    "-c:a",
                    "libmp3lame",
                    "-b:a",
                    "192k",
                    str(tmp_mp3),
                ]
                p2 = self._run_subprocess(cmd_mp3, timeout=90)
                formats = ["wav"]
                os.replace(str(tmp_wav), str(final_wav))
                if p2.returncode == 0 and tmp_mp3.is_file() and tmp_mp3.stat().st_size > 0:
                    os.replace(str(tmp_mp3), str(final_mp3))
                    formats.insert(0, "mp3")
                else:
                    self._cleanup_file(tmp_mp3)
            except Exception as exc:
                self._cleanup_file(tmp_wav)
                self._cleanup_file(tmp_mp3)
                self._cleanup_file(final_wav)
                self._cleanup_file(final_mp3)
                try:
                    new_dir.rmdir()
                except OSError:
                    pass
                err_tag = str(exc) if str(exc).startswith("rc_") else type(exc).__name__
                return 500, {"ok": False, "error": f"ffmpeg_failed:{err_tag}", "message": "Could not render seamless loop."}

        # TOCTOU recheck: verify source item still exists and is unexpired before publishing
        fresh_src = self.vault.get_item_row(item_id)
        if not fresh_src:
            self._cleanup_file(final_wav)
            self._cleanup_file(final_mp3)
            try:
                new_dir.rmdir()
            except OSError:
                pass
            return 404, {"ok": False, "error": "source_expired", "message": "Source clip expired before loop finished."}

        out_dur = round(max(0.0, (final_wav.stat().st_size - 44) / 176400.0), 2)
        new_item = self.vault.register_item(
            item_id=new_id,
            kind=str(fresh_src["kind"]),
            title=new_title,
            prompt=str(fresh_src["prompt"]),
            sounds_like=str(fresh_src["sounds_like"]),
            about=f"Seamless loop ({start:.2f}s to {end:.2f}s)",
            duration_secs=out_dur,
            formats=formats,
            project_id=fresh_src["project_id"],
            expires_at=int(fresh_src["expires_at"]),
        )
        award_milestone(self.db, "seamless_looper", ref_id=new_id, ref_kind="vault", ref_title=new_title)
        return 201, {
            "ok": True,
            "item": new_item,
            "loop_meta": {
                "source_id": item_id,
                "start": round(start, 3),
                "end": round(end, 3),
                "crossfade": round(crossfade, 3),
                "duration_secs": out_dur,
            },
        }

    def mix_channel_intro(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        """R2-D: Vault-only local CPU FFmpeg sidechain-ducked channel intro mixer inheriting min(expires_at)."""
        voice_id = str(body.get("voice_id") or "").strip()
        bed_id = str(body.get("bed_id") or "").strip()
        if not voice_id or not bed_id:
            return 400, {"ok": False, "error": "ids_required", "message": "Pick both a Voice clip and a Beat from My Vault."}

        voice_row = self.vault.get_item_row(voice_id)
        bed_row = self.vault.get_item_row(bed_id)
        if not voice_row or not bed_row:
            return 404, {"ok": False, "error": "not_found", "message": "Selected voice or beat clip was not found in My Vault."}
        if str(voice_row["category"]) in ("thumbnail", "pack_icon") or str(bed_row["category"]) in ("thumbnail", "pack_icon"):
            return 400, {"ok": False, "error": "audio_required", "message": "Intro mixer requires two audio items."}

        voice_path = self._find_audio_source(voice_row)
        bed_path = self._find_audio_source(bed_row)
        if voice_path is None or bed_path is None:
            return 404, {"ok": False, "error": "audio_missing", "message": "Audio file missing for selected clip."}

        raw_title = " ".join(str(body.get("title") or "").strip().split())[:100]
        if raw_title:
            safety = check_kid_safe(raw_title)
            if not safety.allowed:
                return 400, {"ok": False, "blocked": True, "error": safety.category, "message": safety.friendly_message}
            new_title = raw_title
        else:
            new_title = f"{str(voice_row['title'])[:48]} + {str(bed_row['title'])[:40]} Intro"

        voice_dur = self.vault.probe_audio_duration(voice_row)
        bed_dur = self.vault.probe_audio_duration(bed_row)
        max_dur = min(60.0, max(voice_dur + 2.5, min(bed_dur, 12.0), 1.5))
        if bed_dur > 0.2:
            max_dur = min(max_dur, bed_dur)

        filter_complex = (
            "[1:a]asplit=2[sc][vox];"
            f"[0:a]atrim=0:{max_dur:.3f},asetpts=PTS-STARTPTS[bed];"
            "[bed][sc]sidechaincompress=threshold=0.03:ratio=7:attack=20:release=380[duck];"
            "[duck][vox]amix=inputs=2:duration=first:normalize=0,"
            "loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
        )

        new_id, new_dir = self.vault.create_item_dir()
        tmp_wav = new_dir / f"tmp_mix_{uuid.uuid4().hex[:8]}.wav"
        tmp_mp3 = new_dir / f"tmp_mix_{uuid.uuid4().hex[:8]}.mp3"
        final_wav = new_dir / "track.wav"
        final_mp3 = new_dir / "track.mp3"

        with self._visualizer_sem:
            cmd_wav = [
                self.cfg.ffmpeg_bin,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(bed_path),
                "-i",
                str(voice_path),
                "-filter_complex",
                filter_complex,
                "-map",
                "[aout]",
                "-t",
                "60",
                "-ar",
                "44100",
                "-ac",
                "2",
                str(tmp_wav),
            ]
            try:
                p1 = self._run_subprocess(cmd_wav, timeout=90)
                if p1.returncode != 0 or not tmp_wav.is_file() or tmp_wav.stat().st_size <= 44:
                    raise RuntimeError(f"rc_{p1.returncode}")
                cmd_mp3 = [
                    self.cfg.ffmpeg_bin,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(tmp_wav),
                    "-c:a",
                    "libmp3lame",
                    "-b:a",
                    "192k",
                    str(tmp_mp3),
                ]
                p2 = self._run_subprocess(cmd_mp3, timeout=90)
                formats = ["wav"]
                os.replace(str(tmp_wav), str(final_wav))
                if p2.returncode == 0 and tmp_mp3.is_file() and tmp_mp3.stat().st_size > 0:
                    os.replace(str(tmp_mp3), str(final_mp3))
                    formats.insert(0, "mp3")
                else:
                    self._cleanup_file(tmp_mp3)
            except Exception as exc:
                self._cleanup_file(tmp_wav)
                self._cleanup_file(tmp_mp3)
                self._cleanup_file(final_wav)
                self._cleanup_file(final_mp3)
                try:
                    new_dir.rmdir()
                except OSError:
                    pass
                err_tag = str(exc) if str(exc).startswith("rc_") else type(exc).__name__
                return 500, {"ok": False, "error": f"ffmpeg_failed:{err_tag}", "message": "Could not mix channel intro."}

        # TOCTOU recheck both sources still exist and inherit min(voice.expires_at, bed.expires_at)
        fresh_voice = self.vault.get_item_row(voice_id)
        fresh_bed = self.vault.get_item_row(bed_id)
        if not fresh_voice or not fresh_bed:
            self._cleanup_file(final_wav)
            self._cleanup_file(final_mp3)
            try:
                new_dir.rmdir()
            except OSError:
                pass
            return 404, {"ok": False, "error": "source_expired", "message": "A source clip expired before mix finished."}

        inherited_exp = min(int(fresh_voice["expires_at"]), int(fresh_bed["expires_at"]))
        out_dur = round(max(0.0, (final_wav.stat().st_size - 44) / 176400.0), 2)
        new_item = self.vault.register_item(
            item_id=new_id,
            kind="voice_intro",
            title=new_title,
            prompt="Sidechain-ducked channel intro mix",
            sounds_like=str(fresh_bed["sounds_like"]),
            about=f"Mixed {str(fresh_voice['title'])} over {str(fresh_bed['title'])}",
            duration_secs=out_dur,
            formats=formats,
            project_id=fresh_voice["project_id"] or fresh_bed["project_id"],
            expires_at=inherited_exp,
        )
        return 201, {
            "ok": True,
            "item": new_item,
            "mix_meta": {
                "voice_id": voice_id,
                "bed_id": bed_id,
                "duration_secs": out_dur,
            },
        }

    def _transcode_ogg_bytes_to_mp3(self, ogg_bytes: bytes) -> Tuple[int, Optional[bytes], str]:
        """Transcode exact extracted archive OGG bytes to iPad-safe MP3 via ffmpeg (shell=False, clean env, Semaphore(1))."""
        with self._visualizer_sem:
            with tempfile.TemporaryDirectory(prefix="aux_aud_") as td:
                td_path = Path(td)
                in_ogg = td_path / "cue.ogg"
                out_mp3 = td_path / "cue.mp3"
                in_ogg.write_bytes(ogg_bytes)
                cmd = [
                    self.cfg.ffmpeg_bin,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(in_ogg),
                    "-c:a",
                    "libmp3lame",
                    "-b:a",
                    "160k",
                    str(out_mp3),
                ]
                try:
                    proc = self._run_subprocess(cmd, timeout=45)
                except subprocess.TimeoutExpired:
                    return 500, None, "ffmpeg_failed:TimeoutExpired"
                except OSError as exc:
                    return 500, None, f"ffmpeg_failed:{type(exc).__name__}"
                if proc.returncode != 0 or not out_mp3.is_file() or out_mp3.is_symlink() or out_mp3.stat().st_size == 0:
                    return 500, None, f"ffmpeg_failed:rc_{proc.returncode}"
                return 200, out_mp3.read_bytes(), ""

    def audition_disc_cue(self, item_id: str, fmt: str = "java", disc: str = "cat") -> Tuple[int, Optional[bytes], Dict[str, str], str]:
        """R3-B: Build finished Java/Bedrock disc pack, parse manifest, extract OGG, and transcode to iPad-safe MP3."""
        f = (fmt or "java").strip().lower()
        if f not in ("java", "bedrock"):
            return 400, None, {}, "Format must be java or bedrock."
        slot = validate_disc_slot(disc)
        if slot is None:
            return 400, None, {}, "Invalid disc slot."

        if f == "java":
            code, archive_bytes, _, err = self.vault.build_minecraft_pack_zip(item_id, disc=slot)
            cue_key = DISC_SLOT_MAP[slot]["java_sound"]
        else:
            code, archive_bytes, _, err = self.vault.build_minecraft_bedrock_mcpack(item_id, disc=slot)
            cue_key = DISC_SLOT_MAP[slot]["bedrock_sound"]
        if code != 200 or archive_bytes is None:
            return code, None, {}, err

        ecode, ogg_bytes, archive_entry, eerr = extract_cue_ogg_from_archive(archive_bytes, fmt=f, cue_key=cue_key)
        if ecode != 200 or ogg_bytes is None:
            return ecode, None, {}, eerr

        tcode, mp3_bytes, terr = self._transcode_ogg_bytes_to_mp3(ogg_bytes)
        if tcode != 200 or mp3_bytes is None:
            return tcode, None, {}, terr

        headers = {
            "X-Cue-Key": cue_key,
            "X-Archive-Entry": archive_entry,
            "X-Archive-Format": f,
        }
        return 200, mp3_bytes, headers, ""

    def audition_sfx_cue(self, *, fmt: str = "java", slot: str = "", item_id: str = "") -> Tuple[int, Optional[bytes], Dict[str, str], str]:
        """R3-B: Build finished Java/Bedrock 3-SFX pack, parse manifest, extract OGG, and transcode to iPad-safe MP3."""
        f = (fmt or "java").strip().lower()
        if f not in ("java", "bedrock"):
            return 400, None, {}, "Format must be java or bedrock."
        s = (slot or "").strip().lower()
        if s not in SFX_SLOT_MAP:
            return 400, None, {}, "Invalid SFX slot."
        iid = (item_id or "").strip()
        if not iid:
            return 400, None, {}, "item_id is required."

        if f == "java":
            code, archive_bytes, _, err = self.vault.build_sfx_pack_zip({s: iid})
            cue_key = SFX_SLOT_MAP[s]["java_sound"]
        else:
            code, archive_bytes, _, err = self.vault.build_sfx_pack_mcpack({s: iid})
            cue_key = SFX_SLOT_MAP[s]["bedrock_sound"]
        if code != 200 or archive_bytes is None:
            return code, None, {}, err

        ecode, ogg_bytes, archive_entry, eerr = extract_cue_ogg_from_archive(archive_bytes, fmt=f, cue_key=cue_key)
        if ecode != 200 or ogg_bytes is None:
            return ecode, None, {}, eerr

        tcode, mp3_bytes, terr = self._transcode_ogg_bytes_to_mp3(ogg_bytes)
        if tcode != 200 or mp3_bytes is None:
            return tcode, None, {}, terr

        headers = {
            "X-Cue-Key": cue_key,
            "X-Archive-Entry": archive_entry,
            "X-Archive-Format": f,
        }
        return 200, mp3_bytes, headers, ""


    def list_voice_fx_presets(self) -> Dict[str, Any]:
        """R8-C: Return static metadata for all 4 Voice Intro Preset FX Studio presets."""
        return {
            "ok": True,
            "audition_secs": VOICE_FX_AUDITION_SECS,
            "max_secs": VOICE_FX_MAX_SECS,
            "presets": [dict(p) for p in VOICE_FX_PRESET_CATALOG],
        }

    def _find_audio_source_nofollow(self, item_row: Any) -> Optional[Path]:
        rel_dir = str(item_row["rel_dir"])
        for cand in ("track.wav", "track.mp3"):
            opened = open_regular_nofollow(self.vault.media_dir, rel_dir, cand)
            if opened is None:
                continue
            fd, st, resolved = opened
            try:
                os.close(fd)
            except OSError:
                pass
            if 0 < st.st_size <= MAX_VOICE_FX_INPUT_BYTES:
                return resolved
        return None

    @staticmethod
    def _read_regular_file_bounded(path: Path, max_bytes: int) -> Tuple[int, Optional[bytes]]:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        fd = -1
        try:
            fd = os.open(str(path), flags)
            st = os.fstat(fd)
            if st.st_size <= 0:
                return 500, None
            if st.st_size > max_bytes:
                return 413, None
            with os.fdopen(fd, "rb") as fp:
                fd = -1
                data = fp.read(max_bytes + 1)
            if len(data) > max_bytes or len(data) == 0:
                return (413 if len(data) > max_bytes else 500), None
            return 200, data
        except OSError:
            return 500, None
        finally:
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass

    def apply_voice_fx(
        self,
        item_id: str,
        body: Dict[str, Any],
    ) -> Tuple[int, Any, Dict[str, str]]:
        """R8-C: Apply a static CPU FFmpeg Voice FX preset (audition 8s MP3 or save <=60s Vault item inheriting expires_at)."""
        preset = str(body.get("preset") or "").strip().lower()
        if preset not in VOICE_FX_FILTER_GRAPHS:
            return (
                400,
                {
                    "ok": False,
                    "error": "invalid_preset",
                    "message": "Choose a valid Voice FX preset: " + ", ".join(VOICE_FX_FILTER_GRAPHS.keys()),
                    "allowed_presets": list(VOICE_FX_FILTER_GRAPHS.keys()),
                },
                {},
            )

        raw_audition = body.get("audition", False)
        if not isinstance(raw_audition, bool):
            return 400, {"ok": False, "error": "invalid_audition", "message": "audition must be true or false."}, {}
        audition = raw_audition

        src_row = self.vault.get_item_row(item_id)
        if not src_row:
            return 404, {"ok": False, "error": "not_found", "message": "Vault audio item not found or expired."}, {}
        if str(src_row["category"]) in ("thumbnail", "pack_icon"):
            return 400, {"ok": False, "error": "audio_required", "message": "Voice FX presets can only be applied to audio items."}, {}

        src_path = self._find_audio_source_nofollow(src_row)
        if src_path is None:
            return 404, {"ok": False, "error": "audio_missing", "message": "Source audio file is missing or too large."}, {}

        preset_spec = VOICE_FX_PRESET_BY_ID[preset]
        preset_label = str(preset_spec["label"])
        filter_complex = VOICE_FX_FILTER_GRAPHS[preset]

        if audition:
            tmp_dir = self.vault.media_dir.parent / "tmp"
            tmp_dir.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(tmp_dir, 0o700)
            except OSError:
                pass
            tfd, tname = tempfile.mkstemp(prefix="aux_vfx_", suffix=".mp3", dir=str(tmp_dir))
            os.close(tfd)
            tmp_mp3 = Path(tname)
            try:
                os.chmod(tmp_mp3, 0o600)
            except OSError:
                pass

            cmd = [
                self.cfg.ffmpeg_bin,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(src_path),
                "-filter_complex",
                filter_complex,
                "-map",
                "[aout]",
                "-t",
                str(VOICE_FX_AUDITION_SECS),
                "-ar",
                "44100",
                "-ac",
                "2",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "192k",
                str(tmp_mp3),
            ]
            try:
                with self._visualizer_sem:
                    proc = self._run_subprocess(cmd, timeout=60)
                if proc.returncode != 0:
                    return 500, {"ok": False, "error": f"ffmpeg_failed:rc_{proc.returncode}", "message": "Could not render Voice FX audition."}, {}
                rc_read, mp3_bytes = self._read_regular_file_bounded(tmp_mp3, MAX_VOICE_FX_AUDITION_BYTES)
                if rc_read == 413:
                    return 413, {"ok": False, "error": "output_too_large", "message": "Voice FX audition exceeded size limit."}, {}
                if rc_read != 200 or not mp3_bytes:
                    return 500, {"ok": False, "error": "ffmpeg_failed:empty_output", "message": "Voice FX audition produced no audio."}, {}
                return (
                    200,
                    mp3_bytes,
                    {
                        "X-Voice-FX-Preset": preset,
                        "X-Voice-FX-Audition-Secs": str(VOICE_FX_AUDITION_SECS),
                    },
                )
            except subprocess.TimeoutExpired:
                return 500, {"ok": False, "error": "ffmpeg_failed:TimeoutExpired", "message": "Voice FX audition timed out."}, {}
            except Exception as exc:
                return 500, {"ok": False, "error": f"ffmpeg_failed:{type(exc).__name__}", "message": "Voice FX audition failed."}, {}
            finally:
                self._cleanup_file(tmp_mp3)

        # Save mode: validate optional title, render <=60s WAV + MP3 atomically, inherit expires_at <= source.expires_at
        raw_title = str(body.get("title") or "").replace("\u2014", " - ").replace("\u2013", "-")
        raw_title = " ".join(raw_title.replace("\r", " ").replace("\n", " ").replace("\x00", "").split())[:100]
        if raw_title:
            tsafe = check_kid_safe(raw_title)
            if not tsafe.allowed:
                return 400, {"ok": False, "blocked": True, "error": tsafe.category, "message": tsafe.friendly_message}, {}
            new_title = raw_title
        else:
            base_title = str(src_row["title"] or "Clip").replace("\u2014", " - ").replace("\u2013", "-")
            new_title = f"{base_title[:68]} ({preset_label})"

        new_id, new_dir = self.vault.create_item_dir()
        tmp_wav = safe_resolve_under_media(self.vault.media_dir, new_id, f"tmp_vfx_{uuid.uuid4().hex[:8]}.wav")
        tmp_mp3 = safe_resolve_under_media(self.vault.media_dir, new_id, f"tmp_vfx_{uuid.uuid4().hex[:8]}.mp3")
        final_wav = safe_resolve_under_media(self.vault.media_dir, new_id, "track.wav")
        final_mp3 = safe_resolve_under_media(self.vault.media_dir, new_id, "track.mp3")
        if tmp_wav is None or tmp_mp3 is None or final_wav is None or final_mp3 is None:
            try:
                if not any(new_dir.iterdir()):
                    new_dir.rmdir()
            except OSError:
                pass
            return 500, {"ok": False, "error": "invalid_media_path", "message": "Unsafe media path."}, {}

        cmd_wav = [
            self.cfg.ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(src_path),
            "-filter_complex",
            filter_complex,
            "-map",
            "[aout]",
            "-t",
            str(VOICE_FX_MAX_SECS),
            "-ar",
            "44100",
            "-ac",
            "2",
            str(tmp_wav),
        ]
        try:
            with self._visualizer_sem:
                p1 = self._run_subprocess(cmd_wav, timeout=90)
                if p1.returncode != 0:
                    raise RuntimeError(f"rc_{p1.returncode}")
                rc_w, _ = self._read_regular_file_bounded(tmp_wav, MAX_VOICE_FX_WAV_BYTES)
                if rc_w == 413:
                    raise OverflowError("wav_too_large")
                if rc_w != 200 or tmp_wav.stat().st_size <= 44:
                    raise RuntimeError("empty_wav")

                cmd_mp3 = [
                    self.cfg.ffmpeg_bin,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(tmp_wav),
                    "-c:a",
                    "libmp3lame",
                    "-b:a",
                    "192k",
                    str(tmp_mp3),
                ]
                p2 = self._run_subprocess(cmd_mp3, timeout=90)
                if p2.returncode != 0:
                    raise RuntimeError(f"mp3_rc_{p2.returncode}")
                rc_m, _ = self._read_regular_file_bounded(tmp_mp3, MAX_VOICE_FX_MP3_BYTES)
                if rc_m == 413:
                    raise OverflowError("mp3_too_large")
                if rc_m != 200:
                    raise RuntimeError("empty_mp3")

                os.replace(str(tmp_wav), str(final_wav))
                os.replace(str(tmp_mp3), str(final_mp3))
        except OverflowError:
            self._cleanup_file(tmp_wav)
            self._cleanup_file(tmp_mp3)
            self._cleanup_file(final_wav)
            self._cleanup_file(final_mp3)
            try:
                if not any(new_dir.iterdir()):
                    new_dir.rmdir()
            except OSError:
                pass
            return 413, {"ok": False, "error": "output_too_large", "message": "Rendered Voice FX clip exceeded safety size limit."}, {}
        except Exception as exc:
            self._cleanup_file(tmp_wav)
            self._cleanup_file(tmp_mp3)
            self._cleanup_file(final_wav)
            self._cleanup_file(final_mp3)
            try:
                if not any(new_dir.iterdir()):
                    new_dir.rmdir()
            except OSError:
                pass
            err_tag = str(exc) if str(exc).startswith(("rc_", "mp3_rc_")) else type(exc).__name__
            return 500, {"ok": False, "error": f"ffmpeg_failed:{err_tag}", "message": "Could not render Voice FX clip."}, {}

        # TOCTOU recheck: source item must still exist & be unexpired; inherit expires_at <= source.expires_at
        fresh_src = self.vault.get_item_row(item_id)
        if not fresh_src:
            self._cleanup_file(final_wav)
            self._cleanup_file(final_mp3)
            try:
                if not any(new_dir.iterdir()):
                    new_dir.rmdir()
            except OSError:
                pass
            return 404, {"ok": False, "error": "source_expired", "message": "Source clip expired before Voice FX finished."}, {}

        out_dur = round(max(0.0, (final_wav.stat().st_size - 44) / 176400.0), 2)
        effective_expires_at = min(int(fresh_src["expires_at"]), int(time.time()) + self.cfg.retention_secs)
        src_title_clean = str(fresh_src["title"] or "Clip").replace("\u2014", " - ").replace("\u2013", "-")[:64]
        new_item = self.vault.register_item(
            item_id=new_id,
            kind=str(fresh_src["kind"]),
            title=new_title,
            prompt=str(fresh_src["prompt"]),
            sounds_like=str(fresh_src["sounds_like"]),
            about=f"Voice FX ({preset_label}) from {src_title_clean}",
            duration_secs=out_dur,
            formats=["mp3", "wav"],
            project_id=fresh_src["project_id"],
            expires_at=effective_expires_at,
        )
        return (
            201,
            {
                "ok": True,
                "item": new_item,
                "fx_meta": {
                    "preset": preset,
                    "label": preset_label,
                    "source_id": item_id,
                    "duration_secs": out_dur,
                    "inherits_expires_at": new_item["expires_at"],
                },
            },
            {},
        )
