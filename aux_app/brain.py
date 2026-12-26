"""AUX personal creator chat brain: 4-tier gpt-6-luna routing, 5-layer Thaladex context, and 1-tap action cards."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import selectors
import signal
import stat
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
import urllib.error
import urllib.request
import uuid

from .config import AuxConfig
from .db import AuxDB, utc_now_iso
from .memory_hub import MemoryHub, extract_remember_facts
from .onboarding import get_studio_profile
from .milestones import award_milestone
from .safety import check_kid_safe

_THINK_TAG_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_SOUNDS_LIKE_RE = re.compile(
    r"sounds?\s+like\s+([^,.!?;\n]+?)(?:\s+about\s+(.+))?$",
    re.IGNORECASE,
)
_ABOUT_RE = re.compile(r"\babout\s+(.+)$", re.IGNORECASE)
_UNIX_PATH_RE = re.compile(r"(?:^|[\s(`\"'])(/(?:home|srv|etc|var|opt|root|tmp|Users)/[A-Za-z0-9._/~-]+)")
_BEARER_SECRET_RE = re.compile(r"\b(?:Bearer\s+[A-Za-z0-9._-]{16,}|sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{16,}|[A-Fa-f0-9]{32,})\b")
_PRIVATE_LAN_RE = re.compile(r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b")

_CODEX_ENV_KEYS = ("PATH", "HOME", "TMPDIR", "LANG")
_TELEMETRY_CACHE_TTL = 10.0
CODEX_MAX_OUTPUT_BYTES = 256 * 1024

BRAIN_LABELS = {
    "aux-nod": "AUX Nod",
    "gpt-6-luna": "gpt-6-luna",
    "local": "Local",
    "starter": "Starter",
}


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "redirect_blocked", headers, fp)


def sanitize_no_dashes(text: str) -> str:
    return (text or "").replace("\u2014", " - ").replace("\u2013", "-")


def scrub_model_output(text: str) -> str:
    """Remove thinking blocks, typographic dashes, internal paths, private IPs, and token-like strings."""
    cleaned = _THINK_TAG_RE.sub("", text or "").strip()
    cleaned = sanitize_no_dashes(cleaned)
    cleaned = _BEARER_SECRET_RE.sub("[redacted]", cleaned)
    cleaned = _PRIVATE_LAN_RE.sub("[redacted]", cleaned)
    cleaned = _UNIX_PATH_RE.sub(lambda m: m.group(0).replace(m.group(1), "[path]"), cleaned)
    return cleaned.strip()


def build_codex_clean_env(codex_home: str) -> Dict[str, str]:
    """Minimal allowlisted environment for isolated read-only Codex gpt-6-luna sandbox."""
    env: Dict[str, str] = {}
    for key in _CODEX_ENV_KEYS:
        val = os.environ.get(key)
        if val is not None:
            env[key] = val
    env.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin")
    env.setdefault("HOME", str(Path.home()))
    env.setdefault("LANG", "C.UTF-8")
    env.setdefault("TMPDIR", "/tmp")
    env["CODEX_HOME"] = codex_home or str(Path.home() / ".codex")
    return env


def verify_empty_sandbox_dir(sandbox_dir: Path) -> bool:
    """Verify sandbox directory exists, is not a symlink (O_NOFOLLOW), and is completely empty."""
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(sandbox_dir), flags)
    except OSError:
        return False
    try:
        st = os.fstat(fd)
        if not stat.S_ISDIR(st.st_mode):
            return False
        return len(os.listdir(fd)) == 0
    except OSError:
        return False
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def _is_loopback_http_url(url: str) -> bool:
    return url.startswith("http://127.0.0.1:") or url.startswith("http://localhost:")


def _aux_nod_models_has_luna(data: Any) -> bool:
    """Detect whether aux-nod /api/models reports a connected gpt-6-luna model."""
    if not isinstance(data, dict):
        return False
    # Check active/selected model or connected providers/models
    connections = data.get("connections") or []
    connected_ids = set()
    has_connected_openai = False
    if isinstance(connections, list):
        for c in connections:
            if not isinstance(c, dict):
                continue
            status = str(c.get("status") or c.get("state") or "").lower()
            is_conn = bool(c.get("connected")) or status in ("connected", "ready", "active", "authenticated", "ok")
            if is_conn:
                if c.get("id"):
                    connected_ids.add(str(c["id"]))
                prov = str(c.get("provider") or "").lower()
                if prov in ("openai", "chatgpt", "codex", "openai-codex"):
                    has_connected_openai = True

    selection = data.get("selection") or {}
    if isinstance(selection, dict):
        sel_model = str(selection.get("modelId") or selection.get("model") or "").lower()
        sel_conn = str(selection.get("connectionId") or "")
        if "gpt-6-luna" in sel_model and (not connected_ids or sel_conn in connected_ids or has_connected_openai):
            return True

    models = data.get("models") or data.get("availableModels") or []
    if isinstance(models, list):
        for m in models:
            if isinstance(m, dict):
                mid = str(m.get("id") or m.get("model") or m.get("name") or "").lower()
                m_conn = str(m.get("connectionId") or "")
                ready = bool(m.get("available", True)) and bool(m.get("connected", has_connected_openai or (m_conn in connected_ids)))
                if "gpt-6-luna" in mid and ready:
                    return True
            elif isinstance(m, str) and "gpt-6-luna" in m.lower() and has_connected_openai:
                return True
    return False


def _parse_song_request(message: str) -> Optional[Dict[str, Any]]:
    low = message.lower()
    is_sfx = any(k in low for k in ("sound effect", "sfx", "whoosh", "explosion sound", "laser sound"))
    is_voice = any(k in low for k in ("voice intro", "announcer", "voiceover", "spoken intro"))
    is_beat = any(k in low for k in ("background beat", "instrumental", "beat for", "lo-fi beat", "lofi beat"))
    is_song = any(k in low for k in ("song", "music", "track", "theme", "anthem", "melody", "beat"))
    if not (is_sfx or is_voice or is_beat or is_song):
        return None

    mode = "vocal_song"
    duration = 30
    if is_sfx:
        mode = "sfx"
        duration = 6
    elif is_voice:
        mode = "voice_intro"
        duration = 15
    elif is_beat:
        mode = "instrumental_beat"
        duration = 45

    sounds_like = "Upbeat Chiptune"
    about = message.strip()

    m = _SOUNDS_LIKE_RE.search(message)
    if m:
        sounds_like = m.group(1).strip().rstrip(".")[:120]
        if m.group(2):
            about = m.group(2).strip().rstrip(".!?")[:240]
    else:
        for vibe in ("Chiptune Boss", "Epic Orchestral", "Chill Lo-Fi", "Arcade Synthwave", "Clean Gaming Phonk", "Acoustic Adventure", "Rock Energy"):
            if vibe.lower().split()[0] in low or vibe.lower() in low:
                sounds_like = vibe
                break
        ma = _ABOUT_RE.search(message)
        if ma:
            about = ma.group(1).strip().rstrip(".!?")[:240]

    words = [w for w in about.split() if len(w) > 1][:5]
    title = (" ".join(words).strip(" .!?,") or "AUX Custom Track")[:64]
    title = title[:1].upper() + title[1:]
    return {
        "sounds_like": sounds_like,
        "about": about,
        "mode": mode,
        "duration_secs": duration,
        "title": title,
    }


def _build_action_cards(message: str) -> List[Dict[str, Any]]:
    cards: List[Dict[str, Any]] = []
    low = message.lower()

    song = _parse_song_request(message)
    if song:
        cards.append(
            {
                "type": "produce_song",
                "label": f"Make It in Song Lab: {song['title']}",
                "summary": f"{song['sounds_like']} ({song['duration_secs']}s)",
                "payload": song,
            }
        )

    if any(k in low for k in ("thumbnail", "cover art", "youtube picture", "poster")):
        cards.append(
            {
                "type": "make_thumbnail",
                "label": "Create 16:9 Thumbnail",
                "summary": "Open Thumbnail Maker pre-filled with your idea",
                "payload": {
                    "prompt": message.strip()[:260],
                    "title": "New Video Thumbnail",
                    "project_id": None,
                },
            }
        )

    if any(k in low for k in ("youtube", "video idea", "plan a video", "hook", "script", "channel")):
        cards.append(
            {
                "type": "youtube_plan",
                "label": "Plan This YouTube Video",
                "summary": "Get title ideas, 15s hook, and shot checklist",
                "payload": {
                    "topic": message.strip()[:200],
                    "title": message.strip()[:72],
                },
            }
        )

    if any(k in low for k in ("mycraft challenge", "quest idea", "build idea", "minecraft challenge", "what should i build")):
        cards.append(
            {
                "type": "mycraft_quest",
                "label": "Generate MyCraft Quest",
                "summary": "Roll a fresh build or survival challenge",
                "payload": {"theme": message.strip()[:120]},
            }
        )

    if any(k in low for k in ("who's online", "whos online", "who is online", "server status", "is mycraft online", "is mycraft up")):
        cards.append(
            {
                "type": "check_worlds",
                "label": "Check MyCraft Server",
                "summary": "See live players and studio status",
                "payload": {},
            }
        )

    return cards


class AuxBrain:
    def __init__(self, db: AuxDB, cfg: AuxConfig, memory: MemoryHub):
        self.db = db
        self.cfg = cfg
        self.memory = memory
        self._codex_sem = threading.Semaphore(2)
        self._opener = urllib.request.build_opener(_NoRedirectHandler())
        self._telemetry_lock = threading.Lock()
        self._telemetry_cache: Tuple[float, Dict[str, Any]] = (0.0, {})
        self.last_error_class: Optional[str] = None

    def _http_json(
        self,
        url: str,
        method: str = "GET",
        payload: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        timeout: float = 5.0,
    ) -> Tuple[int, Any]:
        if not _is_loopback_http_url(url):
            return 0, {"error": "non_loopback_blocked"}
        hdrs = {"Accept": "application/json"}
        if headers:
            hdrs.update(headers)
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with self._opener.open(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return int(resp.status), (json.loads(raw) if raw.strip() else {})
        except urllib.error.HTTPError as exc:
            return int(exc.code), {"error": f"http_{exc.code}"}
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
            self.last_error_class = f"http_error:{type(exc).__name__}"
            return 0, {"error": self.last_error_class}

    def _probe_aux_nod(self) -> Tuple[bool, bool]:
        """Return (aux_nod_reachable, aux_nod_oauth_ready) strictly over loopback."""
        tok = self.cfg.read_aux_nod_token()
        if not self.cfg.aux_nod_url or not _is_loopback_http_url(self.cfg.aux_nod_url) or not tok:
            return False, False
        code, data = self._http_json(
            f"{self.cfg.aux_nod_url}/api/models",
            "GET",
            headers={"Authorization": f"Bearer {tok}"},
            timeout=2.0,
        )
        if code != 200:
            return False, False
        return True, _aux_nod_models_has_luna(data)

    def _codex_luna_ready(self) -> bool:
        if not self.cfg.codex_bin or not Path(self.cfg.codex_bin).is_file():
            return False
        if not verify_empty_sandbox_dir(self.cfg.codex_sandbox_dir):
            return False
        auth_file = Path(self.cfg.codex_home) / "auth.json"
        return auth_file.is_file()

    def _local_gateway_ready(self) -> bool:
        api_key = self.cfg.read_local_llm_key()
        if not self.cfg.local_llm_url or not api_key or not _is_loopback_http_url(self.cfg.local_llm_url):
            return False
        base = self.cfg.local_llm_url.split("/v1/")[0]
        code, _ = self._http_json(
            f"{base}/v1/models",
            "GET",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=1.5,
        )
        return code == 200

    def get_brain_telemetry(self, *, force_refresh: bool = False) -> Dict[str, Any]:
        now = time.monotonic()
        with self._telemetry_lock:
            cached_ts, cached_val = self._telemetry_cache
            if not force_refresh and cached_val and (now - cached_ts) < _TELEMETRY_CACHE_TTL:
                return dict(cached_val)

        aux_nod_reachable, aux_nod_oauth_ready = self._probe_aux_nod()
        if aux_nod_reachable and aux_nod_oauth_ready:
            engine = "aux-nod"
        elif self._codex_luna_ready():
            engine = "gpt-6-luna"
        elif self._local_gateway_ready():
            engine = "local"
        else:
            engine = "starter"

        result = {
            "brain_engine": engine,
            "brain_label": BRAIN_LABELS[engine],
            "aux_nod_reachable": aux_nod_reachable,
            "aux_nod_oauth_ready": aux_nod_oauth_ready,
            "zai_enabled": False,
        }
        with self._telemetry_lock:
            self._telemetry_cache = (now, result)
        return dict(result)

    def _call_aux_nod(self, system_prompt: str, user_prompt: str, *, timeout: float = 20.0) -> Optional[str]:
        """Tier 1: Call Creator's isolated aux-nod instance when gpt-6-luna OAuth is connected."""
        reachable, oauth_ready = self._probe_aux_nod()
        if not (reachable and oauth_ready):
            return None
        tok = self.cfg.read_aux_nod_token()
        hdrs = {"Authorization": f"Bearer {tok}"}

        code_s, state_before = self._http_json(f"{self.cfg.aux_nod_url}/api/state", "GET", headers=hdrs, timeout=2.5)
        if code_s != 200 or not isinstance(state_before, dict):
            return None
        thread_id = state_before.get("threadId")
        before_ids = {m.get("id") for m in (state_before.get("messages") or []) if isinstance(m, dict)}

        combined = f"{system_prompt}\n\n{user_prompt}"
        post_body: Dict[str, Any] = {"text": combined[:3000]}
        if thread_id:
            post_body["threadId"] = thread_id
        code_p, _ = self._http_json(
            f"{self.cfg.aux_nod_url}/api/messages",
            "POST",
            payload=post_body,
            headers=hdrs,
            timeout=4.0,
        )
        if code_p not in (200, 201, 202):
            return None

        deadline = time.monotonic() + min(timeout, 25.0)
        while time.monotonic() < deadline:
            time.sleep(0.5)
            code_n, state_now = self._http_json(f"{self.cfg.aux_nod_url}/api/state", "GET", headers=hdrs, timeout=2.5)
            if code_n != 200 or not isinstance(state_now, dict):
                continue
            msgs = [m for m in (state_now.get("messages") or []) if isinstance(m, dict)]
            new_asst = [m for m in msgs if m.get("id") not in before_ids and m.get("role") == "assistant"]
            if new_asst:
                raw = str(new_asst[-1].get("text") or new_asst[-1].get("content") or "").strip()
                if raw:
                    cleaned = scrub_model_output(raw)
                    if cleaned and check_kid_safe(cleaned).allowed:
                        return cleaned
                    return None
        return None

    def _spawn_codex(self, cmd: List[str], env: Dict[str, str]) -> subprocess.Popen:
        return subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            start_new_session=True,
            env=env,
        )

    def _call_codex_luna(self, system_prompt: str, user_prompt: str, *, timeout: Optional[float] = None) -> Optional[str]:
        """Tier 2: Isolated read-only Codex gpt-6-luna sandbox with empty-sandbox O_NOFOLLOW check and clean env."""
        if not self.cfg.codex_bin or not Path(self.cfg.codex_bin).is_file():
            return None
        if not verify_empty_sandbox_dir(self.cfg.codex_sandbox_dir):
            self.last_error_class = "codex_error:InvalidSandbox"
            return None
        if not check_kid_safe(user_prompt).allowed:
            return None

        acquired = self._codex_sem.acquire(timeout=2.0)
        if not acquired:
            self.last_error_class = "codex_error:Busy"
            return None

        proc: Optional[subprocess.Popen] = None
        try:
            cmd = [
                self.cfg.codex_bin,
                "exec",
                "--skip-git-repo-check",
                "-C",
                str(self.cfg.codex_sandbox_dir),
                "-m",
                self.cfg.codex_model,
                "-c",
                'model_reasoning_effort="low"',
                "-s",
                "read-only",
                "-",
            ]
            env = build_codex_clean_env(self.cfg.codex_home)
            proc = self._spawn_codex(cmd, env)
            full_prompt = (
                f"{system_prompt}\n\n"
                "Respond directly to Creator with plain text only (no shell commands, no file paths, no em or en dashes).\n\n"
                f"{user_prompt}\n"
            ).encode("utf-8")

            wait_secs = float(timeout if timeout is not None else self.cfg.codex_timeout_secs)
            deadline = time.monotonic() + wait_secs

            def _kill_and_reap(p: subprocess.Popen) -> None:
                if p.poll() is None:
                    try:
                        os.killpg(os.getpgid(p.pid), signal.SIGKILL)
                    except OSError:
                        try:
                            p.kill()
                        except OSError:
                            pass
                try:
                    p.wait(timeout=2.0)
                except Exception:
                    pass

            out_buf = bytearray()
            err_buf = bytearray()
            total_bytes = 0
            overflow = False
            timed_out = False
            stdin_view = memoryview(full_prompt)
            stdin_offset = 0

            def _close_stdin_safe() -> None:
                if proc.stdin is not None:
                    try:
                        proc.stdin.close()
                    except OSError:
                        pass

            sel = selectors.DefaultSelector()
            try:
                if proc.stdin is not None:
                    try:
                        in_fd = proc.stdin.fileno()
                        os.set_blocking(in_fd, False)
                        if len(stdin_view) > 0:
                            sel.register(in_fd, selectors.EVENT_WRITE, data="stdin")
                        else:
                            _close_stdin_safe()
                    except (AttributeError, OSError, ValueError):
                        # Fallback for unit-test FakeProc streams without real OS fileno()
                        try:
                            proc.stdin.write(full_prompt)
                            proc.stdin.flush()
                        except BrokenPipeError:
                            pass
                        finally:
                            _close_stdin_safe()

                for tag, stream in (("stdout", proc.stdout), ("stderr", proc.stderr)):
                    if stream is not None:
                        try:
                            fd = stream.fileno()
                            os.set_blocking(fd, False)
                            sel.register(fd, selectors.EVENT_READ, data=tag)
                        except (AttributeError, OSError, ValueError):
                            chunk = stream.read()
                            if chunk:
                                total_bytes += len(chunk)
                                if total_bytes > CODEX_MAX_OUTPUT_BYTES:
                                    overflow = True
                                elif tag == "stdout":
                                    out_buf.extend(chunk)
                                else:
                                    err_buf.extend(chunk)

                while sel.get_map() and not overflow:
                    rem = deadline - time.monotonic()
                    if rem <= 0:
                        timed_out = True
                        break
                    events = sel.select(timeout=min(0.2, rem))
                    for key, _mask in events:
                        if key.data == "stdin":
                            try:
                                written = os.write(key.fd, stdin_view[stdin_offset : stdin_offset + 8192])
                            except BlockingIOError:
                                continue
                            except OSError:
                                try:
                                    sel.unregister(key.fd)
                                except Exception:
                                    pass
                                _close_stdin_safe()
                                continue
                            if written <= 0:
                                try:
                                    sel.unregister(key.fd)
                                except Exception:
                                    pass
                                _close_stdin_safe()
                                continue
                            stdin_offset += written
                            if stdin_offset >= len(stdin_view):
                                try:
                                    sel.unregister(key.fd)
                                except Exception:
                                    pass
                                _close_stdin_safe()
                            continue

                        try:
                            chunk = os.read(key.fd, 8192)
                        except BlockingIOError:
                            continue
                        except OSError:
                            chunk = b""
                        if not chunk:
                            try:
                                sel.unregister(key.fd)
                            except Exception:
                                pass
                            continue
                        total_bytes += len(chunk)
                        if total_bytes > CODEX_MAX_OUTPUT_BYTES:
                            overflow = True
                            break
                        if key.data == "stdout":
                            out_buf.extend(chunk)
                        else:
                            err_buf.extend(chunk)
            finally:
                sel.close()
                _close_stdin_safe()

            if overflow:
                self.last_error_class = "codex_error:OutputLimitExceeded"
                _kill_and_reap(proc)
                return None

            if timed_out:
                self.last_error_class = "codex_error:TimeoutExpired"
                _kill_and_reap(proc)
                return None

            rem = max(0.05, deadline - time.monotonic())
            proc.wait(timeout=rem)
            if proc.returncode != 0:
                self.last_error_class = f"codex_error:rc_{proc.returncode}"
                return None

            raw_text = bytes(out_buf).decode("utf-8", errors="replace").strip()
            cleaned = scrub_model_output(raw_text)
            if not cleaned or not check_kid_safe(cleaned).allowed:
                return None
            return cleaned[:1600]
        except subprocess.TimeoutExpired:
            self.last_error_class = "codex_error:TimeoutExpired"
            if proc is not None:
                if proc.poll() is None:
                    try:
                        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                    except OSError:
                        try:
                            proc.kill()
                        except OSError:
                            pass
                try:
                    proc.wait(timeout=2.0)
                except Exception:
                    pass
            return None
        except Exception as exc:
            self.last_error_class = f"codex_error:{type(exc).__name__}"
            return None
        finally:
            if proc is not None:
                for stream in (proc.stdout, proc.stderr):
                    if stream is not None:
                        try:
                            stream.close()
                        except OSError:
                            pass
            self._codex_sem.release()

    def call_local_llm(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        max_tokens: int = 340,
        timeout: float = 10.0,
    ) -> Optional[str]:
        """Tier 3: Local diffuser/qwen3-8b OpenAI-compatible loopback gateway."""
        api_key = self.cfg.read_local_llm_key()
        if not self.cfg.local_llm_url or not api_key or not _is_loopback_http_url(self.cfg.local_llm_url):
            return None
        code, data = self._http_json(
            self.cfg.local_llm_url,
            "POST",
            payload={
                "model": self.cfg.local_llm_model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.7,
                "max_tokens": max_tokens,
            },
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
        )
        if code != 200 or not isinstance(data, dict):
            return None

        choices = data.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            return None
        msg = choices[0].get("message") or {}
        content = scrub_model_output(str(msg.get("content") or ""))
        if not content or not check_kid_safe(content).allowed:
            return None
        return content

    def call_best_llm(self, system_prompt: str, user_prompt: str) -> Tuple[Optional[str], str]:
        """4-tier router: Tier 1 aux-nod -> Tier 2 Codex gpt-6-luna -> Tier 3 local qwen3-8b -> None (starter)."""
        # Tier 1: aux-nod (when OAuth connected)
        r1 = self._call_aux_nod(system_prompt, user_prompt)
        if r1:
            return r1, "aux-nod"

        # Tier 2: Isolated read-only Codex gpt-6-luna sandbox
        r2 = self._call_codex_luna(system_prompt, user_prompt)
        if r2:
            return r2, "gpt-6-luna"

        # Tier 3: Local diffuser/qwen3-8b gateway
        r3 = self.call_local_llm(system_prompt, user_prompt)
        if r3:
            return r3, "local"

        return None, "starter"

    def call_best_llm_text(self, system_prompt: str, user_prompt: str) -> Optional[str]:
        text, _ = self.call_best_llm(system_prompt, user_prompt)
        return text

    def get_transcript(self, limit: int = 40) -> List[Dict[str, Any]]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT id, role, text, action_cards_json, created_at FROM transcript ORDER BY created_at DESC LIMIT ?",
                (max(1, min(100, int(limit))),),
            ).fetchall()
        out: List[Dict[str, Any]] = []
        for r in reversed(rows):
            try:
                cards = json.loads(str(r["action_cards_json"] or "[]"))
            except ValueError:
                cards = []
            out.append(
                {
                    "id": str(r["id"]),
                    "role": str(r["role"]),
                    "text": str(r["text"]),
                    "action_cards": cards,
                    "created_at": utc_now_iso(int(r["created_at"])),
                }
            )
        return out

    def _append_transcript(self, role: str, text: str, action_cards: Optional[List[Dict[str, Any]]] = None) -> None:
        ts = int(time.time())
        tid = f"msg_{uuid.uuid4().hex[:12]}"
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO transcript(id, role, text, action_cards_json, created_at) VALUES (?, ?, ?, ?, ?)",
                (tid, role, text[:2000], json.dumps(action_cards or []), ts),
            )

    def _deterministic_reply(
        self,
        message: str,
        cards: List[Dict[str, Any]],
        saved_memories: List[Dict[str, Any]],
        context_text: str,
    ) -> str:
        parts: List[str] = []
        if saved_memories:
            first = saved_memories[0]
            parts.append(f"Got it! I saved \"{first['statement']}\" into your {first['layer'].replace('_', ' ')} memory brain.")

        if cards:
            first_type = cards[0]["type"]
            if first_type == "produce_song":
                p = cards[0]["payload"]
                parts.append(
                    f"Ooh, a {p['sounds_like']} track about {p['about']} sounds awesome! "
                    "Tap the button below to jump straight into Song Lab with everything filled in."
                )
            elif first_type == "make_thumbnail":
                parts.append("That thumbnail idea is going to pop on YouTube! Tap below to open the 16:9 Thumbnail Maker.")
            elif first_type == "youtube_plan":
                parts.append("Let us map out an awesome video! Tap below to generate title ideas, a 15-second hook, and your shot checklist.")
            elif first_type == "mycraft_quest":
                parts.append("Adventure time in MyCraft! Tap below to roll a custom build or quest challenge.")
            elif first_type == "check_worlds":
                parts.append("Let us check who is exploring MyCraft right now! Tap below to open live server status.")
        elif not parts:
            low = message.lower()
            if "remember" in low or "memory" in low or "what do you know" in low:
                if context_text:
                    parts.append("Here is what I remember for you right now! You can also view or edit every note in the MyCraft & Brain tab.")
                else:
                    parts.append("My memory brain is fresh and ready! Tell me something like 'Remember my MyCraft base is at 120 64 -45' and I will keep it safe.")
            else:
                parts.append(
                    "Awesome! Tell me what you want to create next: a custom song or beat in Song Lab, a 16:9 YouTube thumbnail, "
                    "a video plan, or a MyCraft adventure!"
                )
        return sanitize_no_dashes(" ".join(parts))

    def chat(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        message = " ".join(str(body.get("message") or body.get("text") or "").strip().split())
        if not message:
            return 400, {"ok": False, "error": "message_required", "message": "Say something to AUX!"}
        if len(message) > 1200:
            message = message[:1200]

        safety = check_kid_safe(message)
        if not safety.allowed:
            return 200, {
                "ok": True,
                "blocked": True,
                "reply": safety.friendly_message,
                "message": safety.friendly_message,
                "source": "safety",
                "saved_memories": [],
                "action_cards": [],
            }

        self._append_transcript("user", message)

        saved_memories: List[Dict[str, Any]] = []
        for layer_id, stmt in extract_remember_facts(message):
            code, res = self.memory.add_memory(layer_id, stmt, source="chat")
            if code == 201 and res.get("item"):
                saved_memories.append(res["item"])

        cards = _build_action_cards(message)
        context_text = self.memory.compile_context(message, token_budget=500)

        sys_prompt = (
            "You are AUX, Creator's warm, upbeat, imaginative personal creator sidekick for an 11-year-old "
            "Minecraft player, young musician, and YouTube creator. Keep replies concise (2 to 4 short sentences), "
            "encouraging, fun, and completely kid-safe. Zero intimidating tech jargon, zero em dashes or en dashes. "
            "IMPORTANT: Chat cannot directly render audio or images. When Creator asks for a song, beat, SFX, "
            "voice intro, or thumbnail, NEVER claim you already made it or say 'I made you a song' or 'give it a listen'. "
            "Instead say something like 'I put together a track idea below - tap Open in Song Lab to create it!'"
        )
        user_prompt = message
        if context_text:
            user_prompt = f"Memory context:\n{context_text}\n\nCreator says: {message}"

        llm_reply, source = self.call_best_llm(sys_prompt, user_prompt)
        if llm_reply:
            reply = llm_reply
            if saved_memories and "saved" not in reply.lower() and "remember" not in reply.lower():
                reply = f"Saved to your memory brain! {reply}"
        else:
            reply = self._deterministic_reply(message, cards, saved_memories, context_text)
            source = "starter"

        self._append_transcript("assistant", reply, cards)
        return 200, {
            "ok": True,
            "blocked": False,
            "reply": reply,
            "message": reply,
            "source": source,
            "saved_memories": saved_memories,
            "action_cards": cards,
        }

    def cowrite_lyrics(self, body: Dict[str, Any], vault: Any = None) -> Tuple[int, Dict[str, Any]]:
        """R5-C: Co-write kid-safe [Verse]/[Chorus] ACE-Step lyrics via 4-tier gpt-6-luna brain. Never auto-dispatches GPU."""
        vibe = " ".join(str(body.get("vibe") or body.get("sounds_like") or "Upbeat Chiptune").strip().split())[:180]
        about = " ".join(str(body.get("about") or "").strip().split())[:300]
        remix_of_id = str(body.get("remix_of_id") or "").strip()

        remix_title = ""
        remix_prev_vibe = ""
        if remix_of_id and vault is not None:
            row = vault.get_item_row(remix_of_id)
            if not row:
                return 404, {"ok": False, "error": "remix_source_not_found", "message": "Original track not found in My Vault."}
            if str(row["category"]) in ("thumbnail", "pack_icon"):
                return 400, {"ok": False, "error": "audio_required", "message": "Remix source must be an audio track."}
            remix_title = sanitize_no_dashes(str(row["title"] or "")).strip()[:80]
            remix_prev_vibe = sanitize_no_dashes(str(row["sounds_like"] or "")).strip()[:120]
            if not about:
                about = sanitize_no_dashes(str(row["about"] or remix_title)).strip()[:300]

        if not about:
            return 400, {"ok": False, "error": "about_required", "message": "Tell AUX what your song is about!"}

        safety_in = check_kid_safe(f"{vibe} {about} {remix_title}")
        if not safety_in.allowed:
            return 400, {
                "ok": False,
                "blocked": True,
                "error": safety_in.category,
                "message": safety_in.friendly_message,
            }

        words = [w for w in about.split() if len(w) > 1][:5]
        base_title = (" ".join(words).strip(" .!?,;:") or "Creator Anthem")[:64]
        title = f"{remix_title} ({vibe[:24]} Remix)" if remix_title else (base_title[:1].upper() + base_title[1:])
        title = sanitize_no_dashes(title)[:80]

        vibe_low = vibe.lower()
        bpm = 126
        for key, val in (("chiptune", 138), ("boss", 144), ("lo-fi", 84), ("lofi", 84), ("chill", 88), ("synthwave", 118), ("orchestral", 112), ("rock", 134), ("phonk", 130)):
            if key in vibe_low:
                bpm = val
                break

        remix_prompt = (
            f"{vibe} remix of '{remix_title}' (originally {remix_prev_vibe or 'custom track'}), about {about}"
            if remix_title
            else f"{vibe}, catchy kid-friendly anthem about {about}"
        )
        remix_prompt = sanitize_no_dashes(remix_prompt)[:320]

        fallback_lyrics = (
            "[Verse 1]\n"
            f"Jump into the beat with that {vibe[:32]} glow,\n"
            f"Story of {about[:56]}, everybody ready to go!\n"
            "Diamond boots shining on a brand new trail,\n"
            "When the squad locks in, you know we never fail!\n\n"
            "[Chorus]\n"
            f"Turn it up loud for {title[:44]}!\n"
            "Hands in the air while the rhythm hits bright!\n"
            "Purple and teal lighting up the whole sky,\n"
            "Leveling up as the chorus flies high!\n\n"
            "[Verse 2]\n"
            "Twist up the tempo, drop a brand new sound,\n"
            "Secrets in the cavern waiting to be found!\n"
            "Clutch play ready on the final beat,\n"
            "Victory anthem spinning on repeat!\n\n"
            "[Chorus]\n"
            f"Turn it up loud for {title[:44]}!\n"
            "Hands in the air while the rhythm hits bright!\n"
            "Purple and teal lighting up the whole sky,\n"
            "Leveling up as the chorus flies high!\n"
        )

        sys_prompt = (
            "You are AUX, an upbeat kid-safe song co-writer for an 11-year-old gaming & YouTube creator. "
            "Write catchy, 100% clean, singable lyrics formatted strictly with [Verse 1], [Chorus], [Verse 2], [Chorus] "
            "tags for ACE-Step music generation (12 to 18 short rhyming lines). "
            "Zero profanity, zero em dashes or en dashes, zero file paths or prose explanations outside the lyrics."
        )
        usr_prompt = (
            f"Write song lyrics in the style of: {vibe}\n"
            f"Song topic: {about}\n"
            + (f"This is a remix of: {remix_title} (original vibe: {remix_prev_vibe})\n" if remix_title else "")
        )

        llm_text, source = self.call_best_llm(sys_prompt, usr_prompt)
        if llm_text and ("[Verse" in llm_text or "[Chorus" in llm_text) and len(llm_text) >= 40 and check_kid_safe(llm_text).allowed:
            lyrics = sanitize_no_dashes(llm_text)[:2500]
        else:
            lyrics = sanitize_no_dashes(fallback_lyrics)
            source = "starter"

        award_milestone(
            self.db,
            "lyric_cowriter",
            ref_id=remix_of_id if remix_of_id else "",
            ref_kind="vault" if remix_of_id else "studio",
            ref_title=remix_title or title,
        )
        return 200, {
            "ok": True,
            "lyrics": lyrics,
            "source": source,
            "remix_prompt": remix_prompt,
            "title": title,
            "bpm": bpm,
        }
