"""MyCraft V1-compatible Minecraft helpers, Source RCON, Powerd status scrubbing, Ask Admin, and Gamechat."""

from __future__ import annotations

import hmac
import json
import re
import secrets
import socket
import struct
import time
from typing import Any, Dict, List, Optional, Tuple
import urllib.error
import urllib.request
import uuid

from .config import AuxConfig
from .db import AuxDB, utc_now_iso
from .memory_hub import MemoryHub, extract_remember_facts
from .onboarding import get_studio_profile
from .safety import check_kid_safe, is_safe_rcon_command, validate_minecraft_username

INTENT_TTL_SECS = 600
RCON_SERVERDATA_AUTH = 3
RCON_SERVERDATA_EXECCOMMAND = 2

_LIST_PLAYERS_RE = re.compile(r"There are (\d+) of a max of (\d+) players online:(.*)", re.IGNORECASE)
_MAC_RE = re.compile(r"\b(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}\b")
_PRIVATE_IP_RE = re.compile(r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b")


def scrub_network_text(text: str) -> str:
    s = _MAC_RE.sub("[redacted]", str(text or ""))
    return _PRIVATE_IP_RE.sub("[redacted]", s)


class SourceRconClient:
    """Minimal pure-stdlib Minecraft Source RCON client with strict command allowlist."""

    def __init__(self, host: str, port: int, password: str, timeout: float = 2.5):
        self.host = host
        self.port = int(port)
        self.password = password
        self.timeout = timeout

    def _send_packet(self, sock: socket.socket, req_id: int, pkt_type: int, payload: str) -> None:
        data = payload.encode("utf-8")
        body = struct.pack("<ii", req_id, pkt_type) + data + b"\x00\x00"
        sock.sendall(struct.pack("<i", len(body)) + body)

    def _recv_exact(self, sock: socket.socket, n: int) -> bytes:
        chunks: List[bytes] = []
        remaining = n
        while remaining > 0:
            chunk = sock.recv(remaining)
            if not chunk:
                raise ConnectionError("RCON socket closed")
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def _recv_packet(self, sock: socket.socket) -> Tuple[int, int, str]:
        length_bytes = self._recv_exact(sock, 4)
        (length,) = struct.unpack("<i", length_bytes)
        if length < 10 or length > 65536:
            raise ValueError("Invalid RCON packet length")
        body = self._recv_exact(sock, length)
        req_id, pkt_type = struct.unpack("<ii", body[:8])
        text = body[8:-2].decode("utf-8", errors="replace")
        return req_id, pkt_type, text

    def execute(self, command: str) -> Tuple[bool, str]:
        if not is_safe_rcon_command(command):
            return False, "Blocked unsafe RCON command."
        if not self.host or not self.password:
            return False, "MyCraft RCON is not configured right now."
        try:
            with socket.create_connection((self.host, self.port), timeout=self.timeout) as sock:
                sock.settimeout(self.timeout)
                self._send_packet(sock, 1, RCON_SERVERDATA_AUTH, self.password)
                resp_id, _, _ = self._recv_packet(sock)
                if resp_id == -1:
                    return False, "Could not authenticate to MyCraft RCON."
                self._send_packet(sock, 2, RCON_SERVERDATA_EXECCOMMAND, command)
                _, _, text = self._recv_packet(sock)
                return True, text.strip()
        except (OSError, ValueError, ConnectionError):
            return False, "MyCraft server is asleep or unreachable right now."


class MinecraftService:
    def __init__(self, db: AuxDB, cfg: AuxConfig, memory: MemoryHub, rcon_client: Optional[SourceRconClient] = None):
        self.db = db
        self.cfg = cfg
        self.memory = memory
        self._rcon = rcon_client

    def _get_rcon(self) -> SourceRconClient:
        if self._rcon is not None:
            return self._rcon
        return SourceRconClient(
            self.cfg.minecraft_rcon_host,
            self.cfg.minecraft_rcon_port,
            self.cfg.rcon_password,
            timeout=2.5,
        )

    def _create_intent(self, kind: str, payload: Dict[str, Any]) -> Tuple[str, str]:
        intent_id = f"int_{uuid.uuid4().hex[:12]}"
        token = secrets.token_urlsafe(18)
        ts = int(time.time())
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM action_intents WHERE expires_at < ?", (ts,))
            conn.execute(
                "INSERT INTO action_intents(intent_id, kind, confirmation_token, payload_json, created_at, expires_at, consumed) "
                "VALUES (?, ?, ?, ?, ?, ?, 0)",
                (intent_id, kind, token, json.dumps(payload), ts, ts + INTENT_TTL_SECS),
            )
        return intent_id, token

    def _consume_intent(self, kind: str, intent_id: str, token: str) -> Optional[Dict[str, Any]]:
        iid = (intent_id or "").strip()
        tok = (token or "").strip()
        if not iid or not tok:
            return None
        ts = int(time.time())
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT intent_id, kind, confirmation_token, payload_json, expires_at, consumed "
                "FROM action_intents WHERE intent_id = ?",
                (iid,),
            ).fetchone()
            if (
                not row
                or str(row["kind"]) != kind
                or int(row["consumed"]) != 0
                or int(row["expires_at"]) < ts
                or not hmac.compare_digest(str(row["confirmation_token"]), tok)
            ):
                return None
            conn.execute("UPDATE action_intents SET consumed = 1 WHERE intent_id = ?", (iid,))
            try:
                return json.loads(str(row["payload_json"]))
            except ValueError:
                return None

    def _fetch_powerd_summary(self) -> Dict[str, Any]:
        bearer = self.cfg.read_powerd_bearer()
        if not bearer:
            return {"powerd_online": False, "summary": "Studio power control offline", "nodes": []}
        req = urllib.request.Request(
            f"{self.cfg.diffuser_powerd_url}/v1/power/status",
            headers={"Authorization": f"Bearer {bearer}", "Accept": "application/json"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
        except (urllib.error.URLError, TimeoutError, ValueError, OSError):
            return {"powerd_online": False, "summary": "Studio power control unavailable", "nodes": []}

        raw_nodes = data.get("nodes", {})
        nodes_out: List[Dict[str, Any]] = []
        iterable = raw_nodes.values() if isinstance(raw_nodes, dict) else (raw_nodes if isinstance(raw_nodes, list) else [])
        awake_count = 0
        for item in iterable:
            if not isinstance(item, dict):
                continue
            nid = str(item.get("id") or item.get("node") or "").strip()
            if not nid:
                continue
            state = str(item.get("state") or item.get("power_state") or "unknown").strip().lower()
            if state in ("idle", "busy", "online", "awake", "active"):
                awake_count += 1
            mode = str(item.get("power_mode") or "").lower()
            can_wake = mode in ("wol_s5", "wol") and state in ("sleeping", "offline", "asleep")
            nodes_out.append({"id": nid, "state": state, "can_wake": can_wake})
        summary = f"{awake_count} of {len(nodes_out)} studio computers awake" if nodes_out else "Studio ready"
        return {"powerd_online": True, "summary": summary, "nodes": nodes_out}

    def get_worlds_status(self) -> Dict[str, Any]:
        online = False
        players_online = 0
        players_max = 20
        players: List[str] = []
        status_text = "MyCraft server is sleeping or unreachable right now."

        ok, resp_text = self._get_rcon().execute("list")
        if ok:
            online = True
            m = _LIST_PLAYERS_RE.search(resp_text)
            if m:
                players_online = int(m.group(1))
                players_max = int(m.group(2))
                raw_names = m.group(3).strip()
                if raw_names:
                    players = [p.strip() for p in raw_names.split(",") if p.strip()]
            status_text = (
                f"Online! {players_online} player{'s' if players_online != 1 else ''} exploring MyCraft right now."
            )
        else:
            # Lightweight TCP fallback probe on public port
            try:
                with socket.create_connection(
                    (self.cfg.minecraft_public_host, self.cfg.minecraft_java_port), timeout=1.5
                ):
                    online = True
                    status_text = "MyCraft is online and ready to join!"
            except OSError:
                pass

        return {
            "ok": True,
            "server": {
                "name": get_studio_profile(self.db, self.cfg)["world_name"],
                "host": get_studio_profile(self.db, self.cfg)["mc_host"],
                "java_port": get_studio_profile(self.db, self.cfg)["mc_java_port"],
                "bedrock_port": get_studio_profile(self.db, self.cfg)["mc_bedrock_port"],
                "online": online,
                "players_online": players_online,
                "players_max": players_max,
                "players": players,
                "status_text": status_text,
            },
            "studio_hosts": self._fetch_powerd_summary(),
        }

    def list_friends(self) -> Dict[str, Any]:
        with self.db.read() as conn:
            rows = conn.execute("SELECT * FROM friends ORDER BY created_at DESC").fetchall()
        items = [
            {
                "id": str(r["id"]),
                "friend_id": str(r["id"]),
                "name": str(r["game_name"]),
                "game_name": str(r["game_name"]),
                "edition": str(r["edition"]),
                "status": str(r["status"]),
                "created_at": utc_now_iso(int(r["created_at"])),
            }
            for r in rows
        ]
        return {"ok": True, "items": items}

    def create_friend_intent(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        op = str(body.get("operation", "add")).strip().lower()
        if op not in ("add", "remove"):
            return 400, {"ok": False, "error": "invalid_operation", "message": "Operation must be add or remove."}
        edition = str(body.get("edition", "java")).strip().lower()
        ok, norm_name, err = validate_minecraft_username(str(body.get("game_name", "")), edition)
        if not ok:
            return 400, {"ok": False, "error": "invalid_username", "message": err}
        safety = check_kid_safe(norm_name)
        if not safety.allowed:
            return 400, {"ok": False, "blocked": True, "error": safety.category, "message": safety.friendly_message}

        intent_id, token = self._create_intent(
            "friend",
            {"operation": op, "edition": edition, "game_name": norm_name},
        )
        verb = "Add" if op == "add" else "Remove"
        return 200, {
            "ok": True,
            "intent_id": intent_id,
            "confirmation_token": token,
            "operation": op,
            "edition": edition,
            "game_name": norm_name,
            "summary": f"{verb} {norm_name} ({edition.title()}) on the MyCraft join list?",
        }

    def confirm_friend_intent(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        payload = self._consume_intent(
            "friend",
            str(body.get("intent_id", "")),
            str(body.get("confirmation_token", "")),
        )
        if payload is None:
            return 400, {"ok": False, "error": "invalid_intent", "message": "That confirmation expired. Please try again."}

        op = payload["operation"]
        edition = payload["edition"]
        game_name = payload["game_name"]
        ts = int(time.time())

        rcon_cmd = (
            f"fwhitelist {op} {game_name}" if edition == "bedrock" else f"whitelist {op} {game_name}"
        )
        rcon_ok, _ = self._get_rcon().execute(rcon_cmd)
        if not rcon_ok and edition == "bedrock":
            wl_name = game_name if game_name.startswith(".") else f".{game_name}"
            rcon_ok, _ = self._get_rcon().execute(f"whitelist {op} {wl_name}")

        if op == "add":
            fid = f"fr_{uuid.uuid4().hex[:10]}"
            status = "whitelisted" if rcon_ok else "saved_pending_sync"
            with self.db.transaction() as conn:
                conn.execute(
                    "INSERT INTO friends(id, game_name, edition, status, created_at) VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(lower(game_name), edition) DO UPDATE SET status = excluded.status",
                    (fid, game_name, edition, status, ts),
                )
                row = conn.execute(
                    "SELECT * FROM friends WHERE lower(game_name) = lower(?) AND edition = ?",
                    (game_name, edition),
                ).fetchone()
            friend_obj = {
                "id": str(row["id"]),
                "friend_id": str(row["id"]),
                "name": str(row["game_name"]),
                "game_name": str(row["game_name"]),
                "edition": str(row["edition"]),
                "status": str(row["status"]),
                "created_at": utc_now_iso(int(row["created_at"])),
            }
            msg = (
                f"{game_name} is now on the MyCraft join list! Welcome to the world!"
                if rcon_ok
                else f"Saved {game_name} to your MyCraft friends list! MyCraft is offline right now, so they will sync once it is up."
            )
            return 200, {"ok": True, "message": msg, "rcon_synced": rcon_ok, "friend": friend_obj}

        with self.db.transaction() as conn:
            conn.execute(
                "DELETE FROM friends WHERE lower(game_name) = lower(?) AND edition = ?",
                (game_name, edition),
            )
        msg = f"Removed {game_name} from the MyCraft join list."
        return 200, {"ok": True, "message": msg, "rcon_synced": rcon_ok, "friend": None}

    def create_rescue_intent(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        raw_name = str(body.get("game_name", "")).strip()
        edition = "bedrock" if raw_name.startswith(".") or " " in raw_name else "java"
        ok, norm_name, err = validate_minecraft_username(raw_name, edition)
        if not ok:
            return 400, {"ok": False, "error": "invalid_username", "message": err}
        intent_id, token = self._create_intent("rescue", {"game_name": norm_name})
        return 200, {
            "ok": True,
            "intent_id": intent_id,
            "confirmation_token": token,
            "game_name": norm_name,
            "summary": f"Teleport {norm_name} safely back to MyCraft spawn?",
        }

    def confirm_rescue_intent(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        payload = self._consume_intent(
            "rescue",
            str(body.get("intent_id", "")),
            str(body.get("confirmation_token", "")),
        )
        if payload is None:
            return 400, {"ok": False, "error": "invalid_intent", "message": "Rescue confirmation expired. Nobody was moved."}

        game_name = payload["game_name"]
        coords = self.cfg.minecraft_spawn_coords.strip() or "0 80 0"
        cmd = f"tp {game_name} {coords}"
        ok, resp_text = self._get_rcon().execute(cmd)
        if ok:
            if "no entity was found" in resp_text.lower() or "not found" in resp_text.lower():
                return 200, {
                    "ok": True,
                    "rescued": False,
                    "message": f"{game_name} does not look logged into MyCraft right now, so nobody was moved.",
                }
            return 200, {
                "ok": True,
                "rescued": True,
                "message": f"Woosh! Teleported {game_name} safely back to MyCraft spawn!",
            }
        return 200, {
            "ok": True,
            "rescued": False,
            "message": "MyCraft is offline or unreachable right now, so nobody was moved. Try again when the server is awake or use Ask Admin!",
        }

    def list_tickets(self) -> Dict[str, Any]:
        with self.db.read() as conn:
            rows = conn.execute("SELECT * FROM tickets ORDER BY created_at DESC").fetchall()
        items = [
            {
                "id": str(r["id"]),
                "title": str(r["title"]),
                "description": str(r["description"]),
                "status": str(r["status"]),
                "forwarded": bool(r["forwarded"]),
                "created_at": utc_now_iso(int(r["created_at"])),
            }
            for r in rows
        ]
        return {"ok": True, "items": items}

    def create_ticket_intent(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        title = " ".join(str(body.get("title", "")).strip().split())
        desc = " ".join(str(body.get("description", "")).strip().split())
        if not title or len(title) > 120:
            return 400, {"ok": False, "error": "invalid_title", "message": "Add a short title for Parent / Admin (1 to 120 characters)."}
        if len(desc) > 1000:
            desc = desc[:1000]
        safety = check_kid_safe(f"{title} {desc}")
        if not safety.allowed:
            return 400, {"ok": False, "blocked": True, "error": safety.category, "message": safety.friendly_message}

        intent_id, token = self._create_intent("ticket", {"title": title, "description": desc})
        return 200, {
            "ok": True,
            "intent_id": intent_id,
            "confirmation_token": token,
            "summary": f"Send '{title}' to Parent / Admin's request list?",
        }

    def _forward_ticket_to_intake(self, ticket_id: str, title: str, desc: str) -> bool:
        url = self.cfg.aux_intake_url.strip()
        if not url:
            return False
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.cfg.intake_token:
            headers["Authorization"] = f"Bearer {self.cfg.intake_token}"
        body = json.dumps(
            {
                "source": "aux_studio",
                "ticket_id": ticket_id,
                "title": title,
                "description": desc,
            }
        ).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                return 200 <= resp.status < 300
        except (urllib.error.URLError, TimeoutError, OSError):
            return False

    def confirm_ticket_intent(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        payload = self._consume_intent(
            "ticket",
            str(body.get("intent_id", "")),
            str(body.get("confirmation_token", "")),
        )
        if payload is None:
            return 400, {"ok": False, "error": "invalid_intent", "message": "Request confirmation expired. Nothing was sent."}

        tid = f"ask_{uuid.uuid4().hex[:10]}"
        ts = int(time.time())
        title = payload["title"]
        desc = payload["description"]
        forwarded = self._forward_ticket_to_intake(tid, title, desc)

        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO tickets(id, title, description, status, forwarded, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (tid, title, desc, "sent_to_admin", 1 if forwarded else 0, ts),
            )
        ticket = {
            "id": tid,
            "title": title,
            "description": desc,
            "status": "sent_to_admin",
            "forwarded": forwarded,
            "created_at": utc_now_iso(ts),
        }
        return 200, {
            "ok": True,
            "message": f"Got it! '{title}' is saved for Parent / Admin to check.",
            "ticket": ticket,
        }

    def generate_quest_idea(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        theme = " ".join(str(body.get("theme", "")).strip().split())
        mode = str(body.get("mode", "quest")).strip().lower()
        if mode not in ("build", "quest", "challenge"):
            mode = "quest"
        safety = check_kid_safe(theme)
        if not safety.allowed:
            return 400, {"ok": False, "blocked": True, "error": safety.category, "message": safety.friendly_message}

        focus = theme or "Deep Dark Ancient City"
        if mode == "build":
            idea = {
                "title": f"Secret {focus} Sky-Vault Base",
                "type": "build",
                "summary": f"Design a hidden base inspired by {focus} with a redstone secret door and a glowing lookout tower.",
                "steps": [
                    "Pick a dramatic cliff, cave ceiling, or mountain peak in MyCraft.",
                    "Build a hidden piston entrance disguised as regular stone or bookshelves.",
                    "Add a glowing purple and teal treasure room with an amethyst beacon.",
                    "Place a Jukebox right by the entrance to play your custom AUX music disc!",
                ],
                "bonus_challenge": "Build the whole base using only materials you gather in one Minecraft day!",
                "music_vibe": "Chill Lo-Fi",
            }
        elif mode == "challenge":
            idea = {
                "title": f"The {focus} Speedrun Survival Challenge",
                "type": "challenge",
                "summary": f"Can you conquer {focus} without losing a single piece of iron gear before sunset?",
                "steps": [
                    "Start at MyCraft spawn with empty pockets except a compass and 16 torches.",
                    f"Race toward {focus} while grabbing wood, food, and iron along the way.",
                    "Place a banner flag at your target spot and snap a screenshot for your YouTube thumbnail!",
                    "Make it back to base safely before the second nightfall.",
                ],
                "bonus_challenge": "No shields allowed, only parkour and snowballs!",
                "music_vibe": "Chiptune Boss",
            }
        else:
            idea = {
                "title": f"Quest for the {focus} Relic",
                "type": "quest",
                "summary": f"Explore MyCraft to uncover a legendary artifact hidden inside {focus} and build a museum pedestal for it.",
                "steps": [
                    "Gear up with a Spyglass, Water Bucket, and Wool blocks for sneaky travel.",
                    f"Chart a map route to {focus} and mark cool landmarks in AUX Memory Brain.",
                    "Collect 3 rare blocks or treasure items to bring home.",
                    "Build a trophy pedestal at base and record a quick victory clip for YouTube!",
                ],
                "bonus_challenge": "Invite a whitelisted friend and complete the quest as a 2-player co-op!",
                "music_vibe": "Epic Orchestral",
            }
        return 200, {"ok": True, "idea": idea}

    def handle_decide(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        text = str(body.get("text") or body.get("message") or "").strip()
        safety = check_kid_safe(text)
        if not safety.allowed:
            return 200, {
                "ok": True,
                "blocked": True,
                "intent": "blocked",
                "reply": safety.friendly_message,
                "message": safety.friendly_message,
                "action_cards": [],
            }
        low = text.lower()
        if any(k in low for k in ("song", "music", "beat", "sound effect", "sfx", "lyrics")):
            return 200, {
                "ok": True,
                "intent": "studio",
                "reply": "Awesome idea! Let us jump into Song Lab and make that track right now.",
                "message": "Awesome idea! Let us jump into Song Lab and make that track right now.",
                "action_cards": [
                    {
                        "type": "produce_song",
                        "label": "Open in Song Lab",
                        "summary": "Create a custom song or beat",
                        "payload": {"sounds_like": "Chiptune Boss", "about": text[:160], "mode": "vocal_song", "duration_secs": 30, "title": "New AUX Track"},
                    }
                ],
            }
        if any(k in low for k in ("friend", "whitelist", "join")):
            return 200, {
                "ok": True,
                "intent": "friends",
                "reply": "Head over to the MyCraft tab to add a friend to the join list!",
                "message": "Head over to the MyCraft tab to add a friend to the join list!",
                "action_cards": [],
            }
        if any(k in low for k in ("stuck", "rescue", "spawn", "teleport")):
            return 200, {
                "ok": True,
                "intent": "rescue",
                "reply": "Stuck in a cave? Use the Rescue to Spawn button in the MyCraft tab!",
                "message": "Stuck in a cave? Use the Rescue to Spawn button in the MyCraft tab!",
                "action_cards": [],
            }
        return 200, {
            "ok": True,
            "intent": "chat",
            "reply": "I am ready! Ask me to make a song, plan a YouTube video, generate a thumbnail, or remember something in MyCraft.",
            "message": "I am ready! Ask me to make a song, plan a YouTube video, generate a thumbnail, or remember something in MyCraft.",
            "action_cards": [],
        }

    def handle_gamechat(self, headers: Any, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        expected = self.cfg.plugin_key
        if not expected:
            return 503, {"ok": False, "error": "plugin_key_unconfigured"}

        supplied = (headers.get("X-Aux-Plugin-Key") or "").strip()
        if not supplied:
            auth_hdr = (headers.get("Authorization") or "").strip()
            if auth_hdr.lower().startswith("bearer "):
                supplied = auth_hdr[7:].strip()
        if not supplied or not hmac.compare_digest(supplied, expected):
            return 401, {"ok": False, "error": "unauthorized"}

        player = " ".join(str(body.get("player", "Player")).strip().split())[:32]
        message = " ".join(str(body.get("message", "")).strip().split())[:300]
        if not message:
            return 400, {"ok": False, "error": "message_required"}

        safety = check_kid_safe(message)
        if not safety.allowed:
            return 200, {"ok": True, "reply": safety.friendly_message[:220], "saved_memory": False}

        saved = False
        extracted = extract_remember_facts(message)
        if extracted:
            _, stmt = extracted[0]
            code, _ = self.memory.add_memory("mycraft_world", f"{player}: {stmt}", source="gamechat")
            saved = code == 201

        if saved:
            reply = f"Got it {player}! Saved that to Creator's MyCraft memory brain."
        elif "coord" in message.lower() or "base" in message.lower():
            mem_list = self.memory.list_memories("mycraft_world").get("items", [])
            if mem_list:
                reply = f"Latest MyCraft note: {mem_list[0]['statement']}"[:220]
            else:
                reply = "No base coords saved yet! Say 'remember my base is at X Y Z' and I will save it."
        else:
            reply = f"Hey {player}! AUX hears you in MyCraft. Say 'remember ...' to save world notes!"

        return 200, {"ok": True, "reply": reply[:220], "saved_memory": saved}
