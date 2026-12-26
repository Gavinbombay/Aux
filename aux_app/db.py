"""SQLite WAL persistence layer for AUX v2.0."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
import threading
from typing import Iterator


def utc_now_iso(ts: float | None = None) -> str:
    dt = datetime.fromtimestamp(ts, tz=timezone.utc) if ts is not None else datetime.now(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS challenges (
    nonce TEXT PRIMARY KEY,
    csrf_token TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    used INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    csrf_token TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    last_seen_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS auth_failures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_key TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_auth_failures_key_time ON auth_failures(client_key, created_at);

CREATE TABLE IF NOT EXISTS transcript (
    id TEXT PRIMARY KEY,
    role TEXT NOT NULL,
    text TEXT NOT NULL,
    action_cards_json TEXT NOT NULL DEFAULT '[]',
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS memories (
    id TEXT PRIMARY KEY,
    layer TEXT NOT NULL,
    statement TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'manual',
    thaladex_episode_id INTEGER,
    thaladex_fact_id INTEGER,
    active INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL,
    superseded_at INTEGER,
    archived_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_memories_layer_active ON memories(layer, active);

CREATE TABLE IF NOT EXISTS youtube_projects (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    topic TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'idea',
    hook TEXT NOT NULL DEFAULT '',
    title_ideas_json TEXT NOT NULL DEFAULT '[]',
    shots_json TEXT NOT NULL DEFAULT '[]',
    chapters_json TEXT NOT NULL DEFAULT '[]',
    notes TEXT NOT NULL DEFAULT '',
    video_vault_id TEXT,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS vault_items (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    prompt TEXT NOT NULL DEFAULT '',
    sounds_like TEXT NOT NULL DEFAULT '',
    about TEXT NOT NULL DEFAULT '',
    duration_secs REAL NOT NULL DEFAULT 0.0,
    formats_json TEXT NOT NULL DEFAULT '[]',
    rel_dir TEXT NOT NULL,
    project_id TEXT,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    deleted INTEGER NOT NULL DEFAULT 0,
    pinned INTEGER NOT NULL DEFAULT 0,
    pinned_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_vault_expires ON vault_items(deleted, expires_at);
CREATE INDEX IF NOT EXISTS idx_vault_project ON vault_items(project_id, deleted);

CREATE TABLE IF NOT EXISTS studio_jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL,
    stage_label TEXT NOT NULL,
    progress_pct INTEGER NOT NULL DEFAULT 0,
    wol_triggered INTEGER NOT NULL DEFAULT 0,
    vault_item_id TEXT,
    project_id TEXT,
    payload_json TEXT NOT NULL DEFAULT '{}',
    error TEXT,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS friends (
    id TEXT PRIMARY KEY,
    game_name TEXT NOT NULL,
    edition TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'whitelisted',
    created_at INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_friends_unique ON friends(lower(game_name), edition);

CREATE TABLE IF NOT EXISTS tickets (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'sent_to_admin',
    forwarded INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS action_intents (
    intent_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    confirmation_token TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    consumed INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS creator_milestones (
    id TEXT PRIMARY KEY,
    milestone_code TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    ref_id TEXT NOT NULL DEFAULT '',
    ref_kind TEXT NOT NULL DEFAULT 'vault',
    ref_title TEXT NOT NULL DEFAULT '',
    earned_at INTEGER NOT NULL,
    archive_reason TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_creator_milestones_ref ON creator_milestones(ref_id);

CREATE TABLE IF NOT EXISTS world_coords (
    id TEXT PRIMARY KEY,
    entry_group_id TEXT NOT NULL,
    label TEXT NOT NULL,
    dimension TEXT NOT NULL,
    x INTEGER NOT NULL,
    y INTEGER NOT NULL,
    z INTEGER NOT NULL,
    tag TEXT NOT NULL DEFAULT 'other',
    notes TEXT NOT NULL DEFAULT '',
    revision INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    superseded_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_world_coords_group ON world_coords(entry_group_id, superseded_at);
CREATE INDEX IF NOT EXISTS idx_world_coords_active ON world_coords(superseded_at, updated_at DESC);
"""


class AuxDB:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(SCHEMA_SQL)
                wc_cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(world_coords)").fetchall()}
                if "archived_at" not in wc_cols:
                    conn.execute("ALTER TABLE world_coords ADD COLUMN archived_at INTEGER")
                vi_cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(vault_items)").fetchall()}
                if "pinned" not in vi_cols:
                    conn.execute("ALTER TABLE vault_items ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0")
                if "pinned_at" not in vi_cols:
                    conn.execute("ALTER TABLE vault_items ADD COLUMN pinned_at INTEGER")
                yt_cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(youtube_projects)").fetchall()}
                if "video_vault_id" not in yt_cols:
                    conn.execute("ALTER TABLE youtube_projects ADD COLUMN video_vault_id TEXT")
            finally:
                conn.close()
        try:
            os.chmod(self.db_path, 0o600)
        except OSError:
            pass

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = self._connect()
            conn.isolation_level = None
            try:
                conn.execute("BEGIN IMMEDIATE")
                yield conn
                if conn.in_transaction:
                    conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                raise
            finally:
                conn.close()

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = self._connect()
            try:
                yield conn
            finally:
                conn.close()

    def get_meta(self, key: str, default: str = "") -> str:
        with self.read() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                "INSERT INTO meta(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )
