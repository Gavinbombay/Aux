"""R11-A + R16-B MyCraft World Journal & Base Coords Timeline (local SQLite only; zero coord logging)."""

from __future__ import annotations

import json
import re
import time
from typing import Any, Dict, List, Optional, Tuple
import uuid

from .db import AuxDB, utc_now_iso
from .safety import check_kid_safe

VALID_DIMENSIONS: Tuple[str, ...] = ("overworld", "nether", "end")
VALID_TAGS: Tuple[str, ...] = ("base", "portal", "biome", "farm", "cave", "boss", "other")
COORD_XZ_MIN = -30_000_000
COORD_XZ_MAX = 30_000_000
COORD_Y_MIN = -64
COORD_Y_MAX = 320
MAX_LABEL_CHARS = 80
MAX_NOTES_CHARS = 240
WORLD_NEXT_NOTE_META_KEY = "world_next_time_note"
MAX_NEXT_NOTE_CHARS = 200

_SAFE_GROUP_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
_LAN_IP_RE = re.compile(
    r"\b(?:10(?:\.\d{1,3}){3}|127(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2})\b"
)
_MAC_RE = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")
_UNIX_PATH_RE = re.compile(r"(?<!\w)/(?:srv|var|etc|home|Users|tmp|opt|root|proc|sys)(?:/[^\s,;)\]]*)*")


def _scrub_text(raw: str, max_len: int) -> str:
    s = (raw or "").replace("\u2014", " - ").replace("\u2013", "-")
    s = s.replace("\r", " ").replace("\n", " ").replace("\x00", "")
    s = _LAN_IP_RE.sub("", s)
    s = _MAC_RE.sub("", s)
    s = _UNIX_PATH_RE.sub("", s)
    s = " ".join(s.split())
    return s[:max_len]


def _parse_bounded_int(val: Any, min_val: int, max_val: int, field_name: str) -> Tuple[Optional[int], Optional[str]]:
    if isinstance(val, bool) or val is None:
        return None, f"{field_name} must be a whole number between {min_val} and {max_val}."
    if isinstance(val, int):
        n = val
    elif isinstance(val, str):
        s = val.strip()
        if not s or not re.fullmatch(r"-?\d+", s):
            return None, f"{field_name} must be a whole number between {min_val} and {max_val}."
        n = int(s)
    else:
        return None, f"{field_name} must be a whole number between {min_val} and {max_val}."
    if n < min_val or n > max_val:
        return None, f"{field_name} must be between {min_val} and {max_val}."
    return n, None


def compute_portal_twin(dimension: str, x: int, z: int) -> Optional[Dict[str, Any]]:
    """Pure-math Overworld <-> Nether portal twin coordinates (floor division by 8 or multiply by 8)."""
    if dimension == "overworld":
        return {"dimension": "nether", "x": x // 8, "z": z // 8}
    if dimension == "nether":
        return {"dimension": "overworld", "x": x * 8, "z": z * 8}
    return None


def serialize_world_coord(row: Any, *, history: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    dim = str(row["dimension"])
    x_val = int(row["x"])
    y_val = int(row["y"])
    z_val = int(row["z"])
    upd_ts = int(row["updated_at"])
    sup = row["superseded_at"]
    arch = row["archived_at"] if "archived_at" in row.keys() else None
    return {
        "id": str(row["id"]),
        "entry_group_id": str(row["entry_group_id"]),
        "label": str(row["label"]),
        "dimension": dim,
        "x": x_val,
        "y": y_val,
        "z": z_val,
        "tag": str(row["tag"]),
        "notes": str(row["notes"]),
        "revision": int(row["revision"]),
        "created_at": utc_now_iso(int(row["created_at"])),
        "updated_at": utc_now_iso(upd_ts),
        "updated_at_ts": upd_ts,
        "superseded_at": utc_now_iso(int(sup)) if sup is not None else None,
        "archived": arch is not None,
        "archived_at": utc_now_iso(int(arch)) if arch is not None else None,
        "portal_twin": compute_portal_twin(dim, x_val, z_val),
        "history": list(history) if history is not None else [],
    }


def _check_cas_match(head: Any, body: Dict[str, Any]) -> Tuple[bool, bool]:
    """Return (has_expected, matched) for expected_updated_at / expected_revision CAS."""
    has_exp_ts = "expected_updated_at" in body and body.get("expected_updated_at") is not None and body.get("expected_updated_at") != ""
    has_exp_rev = "expected_revision" in body and body.get("expected_revision") is not None and body.get("expected_revision") != ""
    if not (has_exp_ts or has_exp_rev):
        return False, False

    if has_exp_rev:
        er = body.get("expected_revision")
        if isinstance(er, bool) or not isinstance(er, int) or er != int(head["revision"]):
            return True, False
    if has_exp_ts:
        et = body.get("expected_updated_at")
        head_ts = int(head["updated_at"])
        head_iso = utc_now_iso(head_ts)
        if isinstance(et, bool):
            return True, False
        if isinstance(et, int):
            if et != head_ts:
                return True, False
        elif isinstance(et, str):
            ets = et.strip()
            if ets != head_iso and ets != str(head_ts):
                return True, False
        else:
            return True, False
    return True, True


class WorldJournal:
    """Append-only MyCraft base & landmark coordinate journal backed strictly by local SQLite."""

    def __init__(self, db: AuxDB):
        self.db = db

    def _validate_payload(
        self,
        body: Dict[str, Any],
        *,
        defaults: Optional[Any] = None,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[Tuple[int, Dict[str, Any]]]]:
        raw_label = body.get("label") if "label" in body else (str(defaults["label"]) if defaults is not None else "")
        raw_notes = body.get("notes") if "notes" in body else (str(defaults["notes"]) if defaults is not None else "")
        raw_dim = body.get("dimension") if "dimension" in body else (str(defaults["dimension"]) if defaults is not None else "overworld")
        raw_tag = body.get("tag") if "tag" in body else (str(defaults["tag"]) if defaults is not None else "other")

        if len(" ".join(str(raw_label or "").split())) > MAX_LABEL_CHARS:
            return None, (400, {"ok": False, "error": "invalid_label", "message": f"Location name must be 1 to {MAX_LABEL_CHARS} characters."})
        if len(" ".join(str(raw_notes or "").split())) > MAX_NOTES_CHARS:
            return None, (400, {"ok": False, "error": "invalid_notes", "message": f"Notes must be at most {MAX_NOTES_CHARS} characters."})

        pre_safe = check_kid_safe(f"{raw_label} {raw_notes}")
        if not pre_safe.allowed:
            return None, (400, {"ok": False, "blocked": True, "error": pre_safe.category, "message": pre_safe.friendly_message})

        label = _scrub_text(str(raw_label or ""), MAX_LABEL_CHARS)
        notes = _scrub_text(str(raw_notes or ""), MAX_NOTES_CHARS)
        if not label:
            return None, (400, {"ok": False, "error": "invalid_label", "message": "Give this location a name (1 to 80 characters)."})

        dim = str(raw_dim or "").strip().lower()
        if dim not in VALID_DIMENSIONS:
            return None, (400, {"ok": False, "error": "invalid_dimension", "message": "Dimension must be overworld, nether, or end."})

        tag = str(raw_tag or "other").strip().lower() or "other"
        if tag not in VALID_TAGS:
            return None, (400, {"ok": False, "error": "invalid_tag", "message": "Invalid location tag."})

        x_in = body.get("x") if "x" in body else (int(defaults["x"]) if defaults is not None else None)
        y_in = body.get("y") if "y" in body else (int(defaults["y"]) if defaults is not None else None)
        z_in = body.get("z") if "z" in body else (int(defaults["z"]) if defaults is not None else None)

        x_val, x_err = _parse_bounded_int(x_in, COORD_XZ_MIN, COORD_XZ_MAX, "X")
        if x_err is not None or x_val is None:
            return None, (400, {"ok": False, "error": "invalid_coords", "message": x_err or "Invalid X coordinate."})
        y_val, y_err = _parse_bounded_int(y_in, COORD_Y_MIN, COORD_Y_MAX, "Y")
        if y_err is not None or y_val is None:
            return None, (400, {"ok": False, "error": "invalid_coords", "message": y_err or "Invalid Y coordinate."})
        z_val, z_err = _parse_bounded_int(z_in, COORD_XZ_MIN, COORD_XZ_MAX, "Z")
        if z_err is not None or z_val is None:
            return None, (400, {"ok": False, "error": "invalid_coords", "message": z_err or "Invalid Z coordinate."})

        return {
            "label": label,
            "dimension": dim,
            "x": x_val,
            "y": y_val,
            "z": z_val,
            "tag": tag,
            "notes": notes,
        }, None

    @staticmethod
    def _resolve_head_row(conn: Any, target_id: str) -> Tuple[int, Optional[Any], str, str]:
        """Resolve a coordinate head row by row id or entry_group_id, strictly rejecting superseded revisions."""
        by_id = conn.execute("SELECT * FROM world_coords WHERE id = ? LIMIT 1", (target_id,)).fetchone()
        if by_id is not None:
            if by_id["superseded_at"] is not None:
                return (
                    409,
                    None,
                    "superseded_revision",
                    "Only the latest version of a location can be archived or restored.",
                )
            return 200, by_id, "", ""

        by_group = conn.execute(
            "SELECT * FROM world_coords WHERE entry_group_id = ? AND superseded_at IS NULL LIMIT 1",
            (target_id,),
        ).fetchone()
        if by_group is not None:
            return 200, by_group, "", ""

        any_group = conn.execute(
            "SELECT id FROM world_coords WHERE entry_group_id = ? LIMIT 1",
            (target_id,),
        ).fetchone()
        if any_group is not None:
            return (
                409,
                None,
                "superseded_revision",
                "Only the latest version of a location can be archived or restored.",
            )
        return 404, None, "not_found", "World coordinate entry not found."

    def list_coords(
        self,
        *,
        tag: Optional[str] = None,
        dimension: Optional[str] = None,
        include_history: bool = False,
        include_archived: bool = False,
    ) -> Dict[str, Any]:
        base_clauses: List[str] = ["superseded_at IS NULL"]
        params: List[Any] = []
        clean_tag = (tag or "").strip().lower()
        clean_dim = (dimension or "").strip().lower()
        if clean_tag and clean_tag in VALID_TAGS:
            base_clauses.append("tag = ?")
            params.append(clean_tag)
        if clean_dim and clean_dim in VALID_DIMENSIONS:
            base_clauses.append("dimension = ?")
            params.append(clean_dim)

        active_sql = (
            "SELECT * FROM world_coords WHERE "
            + " AND ".join(base_clauses + ["archived_at IS NULL"])
            + " ORDER BY updated_at DESC, revision DESC"
        )
        archived_sql = (
            "SELECT * FROM world_coords WHERE "
            + " AND ".join(base_clauses + ["archived_at IS NOT NULL"])
            + " ORDER BY archived_at DESC, updated_at DESC"
        )

        with self.db.read() as conn:
            active_rows = conn.execute(active_sql, tuple(params)).fetchall()
            archived_count = int(
                conn.execute(
                    "SELECT COUNT(*) FROM world_coords WHERE superseded_at IS NULL AND archived_at IS NOT NULL"
                ).fetchone()[0]
            )
            archived_rows = conn.execute(archived_sql, tuple(params)).fetchall() if include_archived else []

            history_map: Dict[str, List[Dict[str, Any]]] = {}
            if include_history and (active_rows or archived_rows):
                gids = sorted({str(r["entry_group_id"]) for r in list(active_rows) + list(archived_rows)})
                placeholders = ",".join("?" for _ in gids)
                hrows = conn.execute(
                    f"SELECT * FROM world_coords WHERE entry_group_id IN ({placeholders}) "
                    "AND superseded_at IS NOT NULL ORDER BY revision DESC",
                    tuple(gids),
                ).fetchall()
                for hr in hrows:
                    gid = str(hr["entry_group_id"])
                    history_map.setdefault(gid, []).append(serialize_world_coord(hr))

        entries = [
            serialize_world_coord(r, history=history_map.get(str(r["entry_group_id"]), []) if include_history else [])
            for r in active_rows
        ]
        archived_entries = [
            serialize_world_coord(r, history=history_map.get(str(r["entry_group_id"]), []) if include_history else [])
            for r in archived_rows
        ]
        return {
            "ok": True,
            "dimensions": list(VALID_DIMENSIONS),
            "tags": list(VALID_TAGS),
            "entries": entries,
            "archived_entries": archived_entries,
            "archived_count": archived_count,
        }

    def create_coord(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        clean, err = self._validate_payload(body)
        if err is not None or clean is None:
            return err or (400, {"ok": False, "error": "invalid_payload", "message": "Invalid coordinate data."})

        row_id = f"wc_{uuid.uuid4().hex[:12]}"
        group_id = f"wg_{uuid.uuid4().hex[:10]}"
        ts = int(time.time())
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO world_coords"
                "(id, entry_group_id, label, dimension, x, y, z, tag, notes, revision, created_at, updated_at, superseded_at, archived_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, NULL, NULL)",
                (
                    row_id,
                    group_id,
                    clean["label"],
                    clean["dimension"],
                    clean["x"],
                    clean["y"],
                    clean["z"],
                    clean["tag"],
                    clean["notes"],
                    ts,
                    ts,
                ),
            )
            row = conn.execute("SELECT * FROM world_coords WHERE id = ?", (row_id,)).fetchone()
        return 201, {"ok": True, "entry": serialize_world_coord(row)}

    def update_coord(self, entry_group_id: str, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        gid = str(entry_group_id or "").strip()
        if not _SAFE_GROUP_ID_RE.fullmatch(gid):
            return 400, {"ok": False, "error": "invalid_id", "message": "Invalid coordinate group ID."}

        has_exp_ts = "expected_updated_at" in body and body.get("expected_updated_at") is not None and body.get("expected_updated_at") != ""
        has_exp_rev = "expected_revision" in body and body.get("expected_revision") is not None and body.get("expected_revision") != ""
        if not (has_exp_ts or has_exp_rev):
            return 400, {
                "ok": False,
                "error": "expected_version_required",
                "message": "Provide expected_updated_at or expected_revision to update safely.",
            }

        with self.db.transaction() as conn:
            head = conn.execute(
                "SELECT * FROM world_coords WHERE entry_group_id = ? AND superseded_at IS NULL LIMIT 1",
                (gid,),
            ).fetchone()
            if not head:
                return 404, {"ok": False, "error": "not_found", "message": "World coordinate entry not found."}

            if head["archived_at"] is not None:
                return 409, {
                    "ok": False,
                    "error": "archived",
                    "message": "Restore this archived location before editing it.",
                    "current": serialize_world_coord(head),
                }

            _, cas_ok = _check_cas_match(head, body)
            if not cas_ok:
                hrows = conn.execute(
                    "SELECT * FROM world_coords WHERE entry_group_id = ? AND superseded_at IS NOT NULL ORDER BY revision DESC",
                    (gid,),
                ).fetchall()
                return 409, {
                    "ok": False,
                    "error": "conflict",
                    "message": "This location was updated elsewhere. Review the latest coordinates before saving.",
                    "current": serialize_world_coord(head, history=[serialize_world_coord(hr) for hr in hrows]),
                }

            clean, err = self._validate_payload(body, defaults=head)
            if err is not None or clean is None:
                return err or (400, {"ok": False, "error": "invalid_payload", "message": "Invalid coordinate data."})

            now_ts = max(int(time.time()), int(head["updated_at"]) + 1)
            new_rev = int(head["revision"]) + 1
            new_id = f"wc_{uuid.uuid4().hex[:12]}"
            cur = conn.execute(
                "UPDATE world_coords SET superseded_at = ? WHERE id = ? AND superseded_at IS NULL AND archived_at IS NULL",
                (now_ts, str(head["id"])),
            )
            if cur.rowcount != 1:
                return 409, {
                    "ok": False,
                    "error": "conflict",
                    "message": "Concurrent update detected. Reload and try again.",
                    "current": serialize_world_coord(head),
                }
            conn.execute(
                "INSERT INTO world_coords"
                "(id, entry_group_id, label, dimension, x, y, z, tag, notes, revision, created_at, updated_at, superseded_at, archived_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL)",
                (
                    new_id,
                    gid,
                    clean["label"],
                    clean["dimension"],
                    clean["x"],
                    clean["y"],
                    clean["z"],
                    clean["tag"],
                    clean["notes"],
                    new_rev,
                    int(head["created_at"]),
                    now_ts,
                ),
            )
            new_row = conn.execute("SELECT * FROM world_coords WHERE id = ?", (new_id,)).fetchone()
            hrows = conn.execute(
                "SELECT * FROM world_coords WHERE entry_group_id = ? AND superseded_at IS NOT NULL ORDER BY revision DESC",
                (gid,),
            ).fetchall()

        return 200, {
            "ok": True,
            "entry": serialize_world_coord(new_row, history=[serialize_world_coord(hr) for hr in hrows]),
        }

    def set_archived_state(
        self,
        target_id: str,
        body: Dict[str, Any],
        *,
        archive: bool,
        confirmed_query: bool = False,
    ) -> Tuple[int, Dict[str, Any]]:
        """R16-B: Soft-archive or restore a head coordinate row with confirm=true and BEGIN IMMEDIATE CAS."""
        tid = str(target_id or "").strip()
        if not _SAFE_GROUP_ID_RE.fullmatch(tid):
            return 400, {"ok": False, "error": "invalid_id", "message": "Invalid coordinate ID."}

        confirmed = bool(confirmed_query) or (body.get("confirm") is True)
        if not confirmed:
            return 400, {
                "ok": False,
                "error": "confirm_required",
                "message": "Confirmation is required before changing archive state.",
            }

        has_exp_ts = "expected_updated_at" in body and body.get("expected_updated_at") is not None and body.get("expected_updated_at") != ""
        has_exp_rev = "expected_revision" in body and body.get("expected_revision") is not None and body.get("expected_revision") != ""
        if not (has_exp_ts or has_exp_rev):
            return 400, {
                "ok": False,
                "error": "expected_version_required",
                "message": "Provide expected_updated_at or expected_revision to update safely.",
            }

        with self.db.transaction() as conn:
            rc, head, err_code, err_msg = self._resolve_head_row(conn, tid)
            if rc != 200 or head is None:
                return rc, {"ok": False, "error": err_code, "message": err_msg}

            gid = str(head["entry_group_id"])
            hrows = conn.execute(
                "SELECT * FROM world_coords WHERE entry_group_id = ? AND superseded_at IS NOT NULL ORDER BY revision DESC",
                (gid,),
            ).fetchall()
            hist = [serialize_world_coord(hr) for hr in hrows]

            _, cas_ok = _check_cas_match(head, body)
            if not cas_ok:
                return 409, {
                    "ok": False,
                    "error": "conflict",
                    "message": "This location changed elsewhere. Reload before trying again.",
                    "current": serialize_world_coord(head, history=hist),
                }

            is_currently_archived = head["archived_at"] is not None
            if archive and is_currently_archived:
                return 409, {
                    "ok": False,
                    "error": "already_archived",
                    "message": "This location is already archived.",
                    "current": serialize_world_coord(head, history=hist),
                }
            if (not archive) and (not is_currently_archived):
                return 409, {
                    "ok": False,
                    "error": "not_archived",
                    "message": "This location is already active.",
                    "current": serialize_world_coord(head, history=hist),
                }

            now_ts = max(int(time.time()), int(head["updated_at"]) + 1)
            new_rev = int(head["revision"]) + 1
            if archive:
                cur = conn.execute(
                    "UPDATE world_coords SET archived_at = ?, updated_at = ?, revision = ? "
                    "WHERE id = ? AND superseded_at IS NULL AND archived_at IS NULL",
                    (now_ts, now_ts, new_rev, str(head["id"])),
                )
            else:
                cur = conn.execute(
                    "UPDATE world_coords SET archived_at = NULL, updated_at = ?, revision = ? "
                    "WHERE id = ? AND superseded_at IS NULL AND archived_at IS NOT NULL",
                    (now_ts, new_rev, str(head["id"])),
                )
            if cur.rowcount != 1:
                return 409, {
                    "ok": False,
                    "error": "conflict",
                    "message": "Concurrent update detected. Reload and try again.",
                    "current": serialize_world_coord(head, history=hist),
                }
            updated = conn.execute("SELECT * FROM world_coords WHERE id = ?", (str(head["id"]),)).fetchone()

        return 200, {"ok": True, "entry": serialize_world_coord(updated, history=hist)}


    @staticmethod
    def _scrub_next_note(raw: str) -> str:
        s = (raw or "").replace("\u2014", "-").replace("\u2013", "-")
        s = "".join(" " if (ord(ch) < 32 or ord(ch) == 127) else ch for ch in s)
        s = _LAN_IP_RE.sub("", s)
        s = _MAC_RE.sub("", s)
        s = _UNIX_PATH_RE.sub("", s)
        return " ".join(s.strip().split())

    def get_next_note(self) -> Dict[str, Any]:
        """R23-D: Load Creator's 'Remember for next time' note from SQLite meta (zero migrations)."""
        raw = self.db.get_meta(WORLD_NEXT_NOTE_META_KEY, "")
        if not raw:
            return {"ok": True, "note": "", "updated_at": None, "max_chars": MAX_NEXT_NOTE_CHARS}
        try:
            doc = json.loads(raw)
            if isinstance(doc, dict):
                note = self._scrub_next_note(str(doc.get("note") or ""))[:MAX_NEXT_NOTE_CHARS]
                upd = doc.get("updated_at")
                return {
                    "ok": True,
                    "note": note,
                    "updated_at": str(upd) if upd else None,
                    "max_chars": MAX_NEXT_NOTE_CHARS,
                }
        except ValueError:
            pass
        return {"ok": True, "note": "", "updated_at": None, "max_chars": MAX_NEXT_NOTE_CHARS}

    def clear_next_note(self) -> Tuple[int, Dict[str, Any]]:
        """R23-D: Clear the world_next_time_note meta key."""
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM meta WHERE key = ?", (WORLD_NEXT_NOTE_META_KEY,))
        return 200, {
            "ok": True,
            "note": "",
            "updated_at": None,
            "cleared": True,
            "max_chars": MAX_NEXT_NOTE_CHARS,
        }

    def set_next_note(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        """R23-D: Validate, scrub, and persist 'Remember for next time' note (0..200 chars; empty clears)."""
        raw_val = body.get("note", "")
        if raw_val is not None and not isinstance(raw_val, str):
            return 400, {
                "ok": False,
                "error": "invalid_note",
                "message": "Next-time note must be plain text.",
                "max_chars": MAX_NEXT_NOTE_CHARS,
            }
        raw_str = raw_val or ""
        pre_norm = raw_str.replace("\u2014", "-").replace("\u2013", "-")
        pre_norm = "".join(" " if (ord(ch) < 32 or ord(ch) == 127) else ch for ch in pre_norm)
        pre_norm = " ".join(pre_norm.strip().split())

        if pre_norm:
            pre_safety = check_kid_safe(pre_norm, check_minecraft_cmd=False)
            if not pre_safety.allowed:
                return 400, {
                    "ok": False,
                    "blocked": True,
                    "error": pre_safety.category,
                    "message": pre_safety.friendly_message,
                }

        cleaned = self._scrub_next_note(raw_str)
        if len(cleaned) > MAX_NEXT_NOTE_CHARS:
            return 400, {
                "ok": False,
                "error": "note_too_long",
                "message": f"Next-time note must be at most {MAX_NEXT_NOTE_CHARS} characters.",
                "max_chars": MAX_NEXT_NOTE_CHARS,
            }
        if not cleaned:
            return self.clear_next_note()

        safety = check_kid_safe(cleaned, check_minecraft_cmd=False)
        if not safety.allowed:
            return 400, {
                "ok": False,
                "blocked": True,
                "error": safety.category,
                "message": safety.friendly_message,
            }

        upd_iso = utc_now_iso(int(time.time()))
        payload = json.dumps({"note": cleaned, "updated_at": upd_iso}, ensure_ascii=True, separators=(",", ":"))
        self.db.set_meta(WORLD_NEXT_NOTE_META_KEY, payload)
        return 200, {
            "ok": True,
            "note": cleaned,
            "updated_at": upd_iso,
            "cleared": False,
            "max_chars": MAX_NEXT_NOTE_CHARS,
        }
