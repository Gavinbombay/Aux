"""Isolated 5-layer Thaladex memory hub for Creator. Never touches operator vaults."""

from __future__ import annotations

import json
import re
import time
from typing import Any, Dict, List, Optional, Tuple
import urllib.error
import urllib.request
import uuid

from .config import AuxConfig
from .db import AuxDB, utc_now_iso
from .safety import check_kid_safe

CREATOR_LAYERS: Tuple[Dict[str, str], ...] = (
    {
        "id": "creator_profile",
        "label": "About Me",
        "color": "purple",
        "description": "Favorites, nicknames, and what makes Creator unique",
    },
    {
        "id": "music_taste",
        "label": "Music Vibe",
        "color": "teal",
        "description": "Favorite beats, instruments, tempos, and song styles",
    },
    {
        "id": "youtube_channel",
        "label": "YouTube",
        "color": "pink",
        "description": "Channel style, video series, intro lines, and thumbnail ideas",
    },
    {
        "id": "mycraft_world",
        "label": "MyCraft World",
        "color": "amber",
        "description": "Base coordinates, builds, worlds, friends, and adventures",
    },
    {
        "id": "ideas_and_goals",
        "label": "Ideas & Goals",
        "color": "lavender",
        "description": "Big creative dreams, next projects, and cool challenges",
    },
)

VALID_LAYER_IDS = frozenset(layer["id"] for layer in CREATOR_LAYERS)

_REMEMBER_PATTERNS = (
    re.compile(r"(?:^|\b)(?:please\s+)?remember\s+(?:that\s+)?(.{4,240})", re.IGNORECASE),
    re.compile(r"(?:^|\b)don'?t\s+forget\s+(?:that\s+)?(.{4,240})", re.IGNORECASE),
    re.compile(r"(?:^|\b)save\s+(?:this\s+)?(?:to\s+(?:your\s+)?memory|in\s+memory)\s*:?\s*(.{4,240})", re.IGNORECASE),
)


def infer_layer(statement: str) -> str:
    low = statement.lower()
    if any(k in low for k in ("coord", "base", "mycraft", "minecraft", "warden", "nether", "biome", "portal", "server", "creeper", "castle", "village")):
        return "mycraft_world"
    if any(k in low for k in ("youtube", "channel", "video", "thumbnail", "subscriber", "upload", "intro", "outro", "shorts", "episode")):
        return "youtube_channel"
    if any(k in low for k in ("song", "music", "beat", "chiptune", "lo-fi", "lofi", "synth", "bpm", "guitar", "drum", "rock", "orchestral", "phonk", "melody")):
        return "music_taste"
    if any(k in low for k in ("goal", "want to build", "want to make", "idea", "plan to", "someday", "dream", "next project", "challenge")):
        return "ideas_and_goals"
    return "creator_profile"


def extract_remember_facts(text: str) -> List[Tuple[str, str]]:
    """Detect explicit remember/don't-forget statements and map to Creator's 5 layers."""
    cleaned = (text or "").strip()
    if not cleaned:
        return []
    found: List[Tuple[str, str]] = []
    for pat in _REMEMBER_PATTERNS:
        m = pat.search(cleaned)
        if m:
            stmt = m.group(1).strip().rstrip(".!? ")
            if len(stmt) >= 4:
                found.append((infer_layer(stmt), stmt))
                break
    return found


class MemoryHub:
    def __init__(self, db: AuxDB, cfg: AuxConfig):
        self.db = db
        self.cfg = cfg

    def _http_json(
        self,
        method: str,
        path: str,
        payload: Optional[Dict[str, Any]] = None,
        timeout: float = 3.5,
    ) -> Tuple[bool, Any]:
        url = f"{self.cfg.thaladex_url}{path}"
        # Strict loopback isolation guard: never connect to non-loopback or operator port 18640
        if not (url.startswith("http://127.0.0.1:") or url.startswith("http://localhost:")):
            return False, {"error": "non_loopback_blocked"}
        if ":18640/" in url or url.endswith(":18640"):
            return False, {"error": "operator_vault_isolated"}

        data = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return True, json.loads(raw) if raw.strip() else {}
        except (urllib.error.URLError, TimeoutError, ValueError, OSError):
            return False, None

    def health(self) -> Dict[str, Any]:
        ok, data = self._http_json("GET", "/health", timeout=2.0)
        if ok and isinstance(data, dict):
            return {
                "online": True,
                "status": data.get("status", "ok"),
                "degraded": bool(data.get("degraded", False)),
            }
        return {"online": False, "status": "offline", "degraded": True}

    def ensure_layers_seeded(self) -> None:
        """Ensure Creator's 5 cognitive layers are registered in isolated Thaladex without fake user facts."""
        for layer in CREATOR_LAYERS:
            self._http_json(
                "PUT",
                "/v1/memory/blocks",
                {
                    "namespace": "creator_aux",
                    "block_key": layer["id"],
                    "content": f"{layer['label']}: {layer['description']}",
                },
                timeout=2.0,
            )

    def add_memory(self, layer: str, statement: str, source: str = "manual") -> Tuple[int, Dict[str, Any]]:
        layer_id = (layer or "").strip()
        if layer_id not in VALID_LAYER_IDS:
            return 400, {
                "ok": False,
                "error": "invalid_layer",
                "message": "Layer must be one of: " + ", ".join(sorted(VALID_LAYER_IDS)),
            }
        stmt = " ".join((statement or "").strip().split())
        if len(stmt) < 2 or len(stmt) > 400:
            return 400, {
                "ok": False,
                "error": "invalid_statement",
                "message": "Memory note must be between 2 and 400 characters.",
            }
        safety = check_kid_safe(stmt)
        if not safety.allowed:
            return 400, {
                "ok": False,
                "blocked": True,
                "error": safety.category,
                "message": safety.friendly_message,
            }

        ts = int(time.time())
        fact_id = f"mem_{uuid.uuid4().hex[:12]}"
        th_ep_id: Optional[int] = None
        th_fact_id: Optional[int] = None

        ok_ep, ep_data = self._http_json(
            "POST",
            "/v1/memory/episodes",
            {
                "layer": layer_id,
                "corpus": "creator_aux",
                "title": f"{layer_id}:{fact_id}",
                "content": stmt,
                "source": source,
            },
        )
        if ok_ep and isinstance(ep_data, dict) and ep_data.get("id") is not None:
            th_ep_id = int(ep_data["id"])
            ok_f, f_data = self._http_json(
                "POST",
                "/v1/memory/facts",
                {
                    "episode_id": th_ep_id,
                    "statement": stmt,
                    "confidence": 0.95,
                    "status": "active",
                    "subject": "Creator",
                    "predicate": layer_id,
                    "object": stmt[:160],
                },
            )
            if ok_f and isinstance(f_data, dict) and f_data.get("id") is not None:
                th_fact_id = int(f_data["id"])

        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO memories(id, layer, statement, source, thaladex_episode_id, thaladex_fact_id, active, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
                (fact_id, layer_id, stmt, source, th_ep_id, th_fact_id, ts),
            )

        item = {
            "id": fact_id,
            "layer": layer_id,
            "statement": stmt,
            "source": source,
            "created_at": utc_now_iso(ts),
        }
        return 201, {"ok": True, "item": item}

    def list_memories(self, layer_filter: Optional[str] = None) -> Dict[str, Any]:
        if layer_filter and layer_filter not in VALID_LAYER_IDS:
            layer_filter = None

        with self.db.read() as conn:
            if layer_filter:
                rows = conn.execute(
                    "SELECT id, layer, statement, source, created_at FROM memories "
                    "WHERE active = 1 AND layer = ? ORDER BY created_at DESC",
                    (layer_filter,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, layer, statement, source, created_at FROM memories "
                    "WHERE active = 1 ORDER BY created_at DESC"
                ).fetchall()

        by_layer: Dict[str, List[Dict[str, Any]]] = {layer["id"]: [] for layer in CREATOR_LAYERS}
        all_items: List[Dict[str, Any]] = []
        for r in rows:
            item = {
                "id": str(r["id"]),
                "layer": str(r["layer"]),
                "statement": str(r["statement"]),
                "source": str(r["source"]),
                "created_at": utc_now_iso(int(r["created_at"])),
            }
            all_items.append(item)
            if item["layer"] in by_layer:
                by_layer[item["layer"]].append(item)

        layers_out = []
        for meta in CREATOR_LAYERS:
            lid = meta["id"]
            if layer_filter and lid != layer_filter:
                continue
            items = by_layer.get(lid, [])
            layers_out.append(
                {
                    "id": lid,
                    "label": meta["label"],
                    "color": meta["color"],
                    "description": meta["description"],
                    "count": len(items),
                    "items": items,
                }
            )

        th_health = self.health()
        return {
            "ok": True,
            "thaladex_online": bool(th_health["online"]),
            "layers": layers_out,
            "items": all_items,
        }

    def forget_memory(self, fact_id: str) -> Tuple[int, Dict[str, Any]]:
        fid = (fact_id or "").strip()
        if not fid:
            return 400, {"ok": False, "error": "missing_id"}
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT id, layer, thaladex_episode_id, thaladex_fact_id, active FROM memories WHERE id = ?",
                (fid,),
            ).fetchone()
        if not row or int(row["active"]) == 0:
            return 404, {"ok": False, "error": "not_found", "message": "Memory not found."}

        ts = int(time.time())
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE memories SET active = 0, superseded_at = ? WHERE id = ?",
                (ts, fid),
            )

        th_ep_id = row["thaladex_episode_id"]
        th_fact_id = row["thaladex_fact_id"]
        if th_ep_id is not None and th_fact_id is not None:
            self._http_json(
                "POST",
                "/v1/memory/facts",
                {
                    "episode_id": int(th_ep_id),
                    "statement": f"[FORGOTTEN:{fid}]",
                    "confidence": 1.0,
                    "status": "retracted",
                    "supersedes_fact_id": int(th_fact_id),
                },
            )

        return 200, {"ok": True, "deleted": True, "id": fid}

    def compile_context(self, query: str, token_budget: int = 600) -> str:
        """Compile Creator's active 5-layer memories for chat/planning context."""
        lines: List[str] = []
        ok, data = self._http_json(
            "POST",
            "/v1/context/compile",
            {
                "query": (query or "Creator preferences and projects")[:500],
                "token_budget": token_budget,
                "corpus": "creator_aux",
                "include_vault": False,
                "include_core_blocks": False,
            },
            timeout=2.5,
        )
        if ok and isinstance(data, dict):
            rendered = data.get("rendered") or data.get("context") or ""
            if isinstance(rendered, str) and rendered.strip():
                kept = [ln for ln in rendered.splitlines() if "[FORGOTTEN:" not in ln]
                if kept:
                    lines.append("\n".join(kept[:25]))

        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT layer, statement FROM memories WHERE active = 1 ORDER BY created_at DESC LIMIT 15"
            ).fetchall()
        if rows:
            mirror_lines = [f"- [{r['layer']}] {r['statement']}" for r in rows]
            lines.append("Creator saved memories:\n" + "\n".join(mirror_lines))
        return "\n\n".join(lines).strip()
