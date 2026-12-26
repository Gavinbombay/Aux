"""Round 16 tests: R16-B MyCraft World Coords Soft-Archive & Restore with idempotent migration & CAS."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from aux_app import VERSION
from aux_app.auth import hash_pin
from aux_app.config import load_config
from aux_app.db import AuxDB
from aux_app.server import create_server


class Round16FeaturesTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.media_dir = self.root / "media"
        self.static_dir = self.root / "static"
        self.static_dir.mkdir(parents=True)
        (self.static_dir / "index.html").write_text("<html><body>AUX R16 Test</body></html>", encoding="utf-8")

        self.pin_file = self.root / "pin.json"
        self.pin_file.write_text(json.dumps(hash_pin("4242", iterations=10000)), encoding="utf-8")
        self.env_file = self.root / "empty.env"
        self.env_file.write_text("", encoding="utf-8")

        self.cfg = load_config(
            {
                "AUX_ENV_FILE": str(self.env_file),
                "AUX_BIND_HOST": "127.0.0.1",
                "AUX_BIND_PORT": "0",
                "AUX_DB_PATH": str(self.root / "aux.db"),
                "AUX_MEDIA_DIR": str(self.media_dir),
                "AUX_STATIC_DIR": str(self.static_dir),
                "AUX_PIN_FILE": str(self.pin_file),
                "AUX_THALADEX_URL": "http://127.0.0.1:19999",
                "AUX_NOD_URL": "http://127.0.0.1:19994",
                "AUX_NOD_TOKEN_FILE": str(self.root / "no_nod_tok"),
                "AUX_CODEX_BIN": str(self.root / "no_codex"),
                "AUX_LOCAL_LLM_URL": "http://127.0.0.1:19998/v1/chat/completions",
                "AUX_LOCAL_LLM_KEY_FILE": str(self.root / "no_llm_key"),
                "DIFFUSER_URL": "http://127.0.0.1:19997",
                "DIFFUSER_POWERD_URL": "http://127.0.0.1:19996",
                "DIFFUSER_POWERD_BEARER_FILE": str(self.root / "no_powerd_key"),
                "VOICE_STUDIO_URL": "http://127.0.0.1:19995",
                "AUX_PLUGIN_KEY": "test_plugin_secret_key_123",
                "AUX_SESSION_SECRET": "test_session_secret_456",
                "AUX_RETENTION_SECS": "864000",
            }
        )
        self.server, self.app = create_server(self.cfg, start_reaper=False)
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.app.close()
        self.server.server_close()
        self.thread.join(timeout=2.0)
        self.tmp.cleanup()

    def _req(self, method: str, path: str, body: dict | None = None, headers: dict | None = None):
        hdrs = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        req = urllib.request.Request(f"{self.base_url}{path}", data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20.0) as resp:
                return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()

    def _unlock(self) -> tuple[str, str]:
        _, _, raw = self._req("GET", "/api/aux/auth/challenge")
        ch = json.loads(raw)
        code, _, u_raw = self._req(
            "POST",
            "/api/aux/auth/unlock",
            {"pin": "4242", "nonce": ch["nonce"], "csrf_token": ch["csrf_token"]},
        )
        self.assertEqual(code, 200)
        data = json.loads(u_raw)
        return data["session_id"], data["csrf_token"]

    def test_01_r16b_migration_idempotency_auth_and_csrf(self) -> None:
        # 1. Legacy DB missing archived_at gets migrated cleanly & idempotently
        legacy_db = self.root / "legacy.db"
        conn = sqlite3.connect(str(legacy_db))
        conn.execute(
            "CREATE TABLE world_coords ("
            "id TEXT PRIMARY KEY, entry_group_id TEXT NOT NULL, label TEXT NOT NULL, "
            "dimension TEXT NOT NULL, x INTEGER NOT NULL, y INTEGER NOT NULL, z INTEGER NOT NULL, "
            "tag TEXT NOT NULL DEFAULT 'other', notes TEXT NOT NULL DEFAULT '', "
            "revision INTEGER NOT NULL DEFAULT 1, created_at INTEGER NOT NULL, "
            "updated_at INTEGER NOT NULL, superseded_at INTEGER)"
        )
        conn.commit()
        conn.close()

        db1 = AuxDB(legacy_db)
        db2 = AuxDB(legacy_db)
        with db2.read() as rconn:
            cols = {str(r[1]) for r in rconn.execute("PRAGMA table_info(world_coords)").fetchall()}
        self.assertIn("archived_at", cols)
        del db1, db2

        # 2. Version check + 401 empty body on unauth archive/restore
        ch, _, rh = self._req("GET", "/api/health")
        self.assertEqual(ch, 200)
        self.assertEqual(json.loads(rh)["version"], VERSION)

        for action in ("archive", "restore"):
            cu, _, bu = self._req(
                "POST",
                f"/api/aux/world/coords/wg_1234567890/{action}",
                {"confirm": True, "expected_revision": 1},
            )
            self.assertEqual(cu, 401)
            self.assertEqual(bu, b"")

        # 3. CSRF required on cookie-only archive/restore
        sid, csrf = self._unlock()
        c_no, _, r_no = self._req(
            "POST",
            "/api/aux/world/coords/wg_1234567890/archive",
            {"confirm": True, "expected_revision": 1},
            headers={"Cookie": f"aux_session={sid}"},
        )
        self.assertEqual(c_no, 403)
        self.assertEqual(json.loads(r_no)["error"], "csrf_required")

        c_bad, _, r_bad = self._req(
            "POST",
            "/api/aux/world/coords/wg_1234567890/restore",
            {"confirm": True, "expected_revision": 1},
            headers={"Cookie": f"aux_session={sid}", "X-CSRF-Token": "bad"},
        )
        self.assertEqual(c_bad, 403)
        self.assertEqual(json.loads(r_bad)["error"], "invalid_csrf")

    def test_02_r16b_archive_restore_happy_path_and_default_list_exclusion(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}

        c1, _, r1 = self._req(
            "POST",
            "/api/aux/world/coords",
            {"label": "Old Starter Hut", "dimension": "overworld", "x": 40, "y": 65, "z": -20, "tag": "base"},
            headers=hdrs,
        )
        self.assertEqual(c1, 201)
        e1 = json.loads(r1)["entry"]
        self.assertFalse(e1["archived"])
        self.assertIsNone(e1["archived_at"])

        c2, _, r2 = self._req(
            "POST",
            "/api/aux/world/coords",
            {"label": "Mountain Citadel", "dimension": "overworld", "x": 320, "y": 110, "z": 80, "tag": "base"},
            headers=hdrs,
        )
        self.assertEqual(c2, 201)
        e2 = json.loads(r2)["entry"]

        # Archive e1
        ca, _, ra = self._req(
            "POST",
            f"/api/aux/world/coords/{e1['entry_group_id']}/archive",
            {"confirm": True, "expected_updated_at": e1["updated_at_ts"]},
            headers=hdrs,
        )
        self.assertEqual(ca, 200)
        arch = json.loads(ra)["entry"]
        self.assertTrue(arch["archived"])
        self.assertIsNotNone(arch["archived_at"])
        self.assertEqual(arch["revision"], 2)
        self.assertGreater(arch["updated_at_ts"], e1["updated_at_ts"])

        # Default GET excludes archived row from entries while reporting archived_count=1
        cg0, _, rg0 = self._req("GET", "/api/aux/world/coords", headers=hdrs)
        self.assertEqual(cg0, 200)
        dg0 = json.loads(rg0)
        self.assertEqual([e["entry_group_id"] for e in dg0["entries"]], [e2["entry_group_id"]])
        self.assertEqual(dg0["archived_entries"], [])
        self.assertEqual(dg0["archived_count"], 1)

        # GET ?include_archived=1 returns archived row cleanly in archived_entries (still excluding from active entries!)
        cg1, _, rg1 = self._req("GET", "/api/aux/world/coords?include_archived=1", headers=hdrs)
        self.assertEqual(cg1, 200)
        dg1 = json.loads(rg1)
        self.assertEqual([e["entry_group_id"] for e in dg1["entries"]], [e2["entry_group_id"]])
        self.assertEqual([e["entry_group_id"] for e in dg1["archived_entries"]], [e1["entry_group_id"]])
        self.assertEqual(dg1["archived_count"], 1)

        # Editing archived row via PUT is blocked (409 archived)
        ce, _, re_raw = self._req(
            "PUT",
            f"/api/aux/world/coords/{e1['entry_group_id']}",
            {"expected_updated_at": arch["updated_at_ts"], "x": 50},
            headers=hdrs,
        )
        self.assertEqual(ce, 409)
        self.assertEqual(json.loads(re_raw)["error"], "archived")

        # Restore e1 cleanly
        cr, _, rr = self._req(
            "POST",
            f"/api/aux/world/coords/{e1['entry_group_id']}/restore",
            {"confirm": True, "expected_updated_at": arch["updated_at_ts"]},
            headers=hdrs,
        )
        self.assertEqual(cr, 200)
        restored = json.loads(rr)["entry"]
        self.assertFalse(restored["archived"])
        self.assertIsNone(restored["archived_at"])
        self.assertEqual(restored["revision"], 3)

        # Back in default active list, archived_count=0
        cg2, _, rg2 = self._req("GET", "/api/aux/world/coords", headers=hdrs)
        dg2 = json.loads(rg2)
        self.assertEqual(len(dg2["entries"]), 2)
        self.assertEqual(dg2["archived_count"], 0)

    def test_03_r16b_confirm_superseded_and_stale_cas_409_both_directions(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}

        c1, _, r1 = self._req(
            "POST",
            "/api/aux/world/coords",
            {"label": "Portal Outpost", "dimension": "nether", "x": 16, "y": 90, "z": -8, "tag": "portal"},
            headers=hdrs,
        )
        e1 = json.loads(r1)["entry"]
        gid = e1["entry_group_id"]
        rev1_row_id = e1["id"]

        # Move to rev 2 so rev1_row_id is now superseded
        c2, _, r2 = self._req(
            "PUT",
            f"/api/aux/world/coords/{gid}",
            {"expected_updated_at": e1["updated_at_ts"], "x": 24, "y": 95, "z": -12},
            headers=hdrs,
        )
        self.assertEqual(c2, 200)
        e2 = json.loads(r2)["entry"]

        # Missing confirm -> 400
        c_nc, _, r_nc = self._req(
            "POST",
            f"/api/aux/world/coords/{gid}/archive",
            {"confirm": False, "expected_updated_at": e2["updated_at_ts"]},
            headers=hdrs,
        )
        self.assertEqual(c_nc, 400)
        self.assertEqual(json.loads(r_nc)["error"], "confirm_required")

        # Targeting superseded rev 1 row id -> 409 superseded_revision!
        c_sup, _, r_sup = self._req(
            "POST",
            f"/api/aux/world/coords/{rev1_row_id}/archive",
            {"confirm": True, "expected_updated_at": e1["updated_at_ts"]},
            headers=hdrs,
        )
        self.assertEqual(c_sup, 409)
        self.assertEqual(json.loads(r_sup)["error"], "superseded_revision")

        # Stale CAS on archive (using e1 timestamp against e2 head) -> 409 conflict returning current e2!
        c_st1, _, r_st1 = self._req(
            "POST",
            f"/api/aux/world/coords/{gid}/archive",
            {"confirm": True, "expected_updated_at": e1["updated_at_ts"]},
            headers=hdrs,
        )
        self.assertEqual(c_st1, 409)
        d_st1 = json.loads(r_st1)
        self.assertEqual(d_st1["error"], "conflict")
        self.assertEqual(d_st1["current"]["revision"], 2)
        self.assertFalse(d_st1["current"]["archived"])

        # Archive cleanly (rev 2 -> rev 3)
        ca, _, ra = self._req(
            "POST",
            f"/api/aux/world/coords/{gid}/archive",
            {"confirm": True, "expected_updated_at": e2["updated_at_ts"]},
            headers=hdrs,
        )
        self.assertEqual(ca, 200)
        e3 = json.loads(ra)["entry"]

        # Double-archive with latest CAS -> 409 already_archived
        c_da, _, r_da = self._req(
            "POST",
            f"/api/aux/world/coords/{gid}/archive",
            {"confirm": True, "expected_updated_at": e3["updated_at_ts"]},
            headers=hdrs,
        )
        self.assertEqual(c_da, 409)
        self.assertEqual(json.loads(r_da)["error"], "already_archived")

        # Stale CAS on restore (using e2 timestamp against archived e3) -> 409 conflict preserving archived state!
        c_st2, _, r_st2 = self._req(
            "POST",
            f"/api/aux/world/coords/{gid}/restore",
            {"confirm": True, "expected_updated_at": e2["updated_at_ts"]},
            headers=hdrs,
        )
        self.assertEqual(c_st2, 409)
        d_st2 = json.loads(r_st2)
        self.assertEqual(d_st2["error"], "conflict")
        self.assertTrue(d_st2["current"]["archived"])
        self.assertEqual(d_st2["current"]["revision"], 3)

        # Restore cleanly (rev 3 -> rev 4)
        cr, _, rr = self._req(
            "POST",
            f"/api/aux/world/coords/{gid}/restore",
            {"confirm": True, "expected_updated_at": e3["updated_at_ts"]},
            headers=hdrs,
        )
        self.assertEqual(cr, 200)
        e4 = json.loads(rr)["entry"]

        # Double-restore -> 409 not_archived
        c_dr, _, r_dr = self._req(
            "POST",
            f"/api/aux/world/coords/{gid}/restore",
            {"confirm": True, "expected_updated_at": e4["updated_at_ts"]},
            headers=hdrs,
        )
        self.assertEqual(c_dr, 409)
        self.assertEqual(json.loads(r_dr)["error"], "not_archived")

    def test_04_r16b_zero_coord_logging(self) -> None:
        sid, csrf = self._unlock()
        hdrs = {"Cookie": f"aux_session={sid}", "X-CSRF-Token": csrf}

        out_buf = io.StringIO()
        err_buf = io.StringIO()
        with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
            c1, _, r1 = self._req(
                "POST",
                "/api/aux/world/coords",
                {"label": "Secret Vault Base", "dimension": "overworld", "x": 1234567, "y": 123, "z": -7654321, "tag": "base"},
                headers=hdrs,
            )
            self.assertEqual(c1, 201)
            e1 = json.loads(r1)["entry"]
            ca, _, ra = self._req(
                "POST",
                f"/api/aux/world/coords/{e1['entry_group_id']}/archive",
                {"confirm": True, "expected_updated_at": e1["updated_at_ts"]},
                headers=hdrs,
            )
            self.assertEqual(ca, 200)
            # Trigger bad coords error (must NOT echo coords in error message!)
            cb, _, rb = self._req(
                "POST",
                "/api/aux/world/coords",
                {"label": "Bad Coords", "dimension": "overworld", "x": 99999999, "y": 64, "z": -88888888},
                headers=hdrs,
            )
            self.assertEqual(cb, 400)

        combined_logs = out_buf.getvalue() + err_buf.getvalue()
        for secret_coord in ("1234567", "-7654321", "99999999", "-88888888"):
            self.assertNotIn(secret_coord, combined_logs)
        self.assertNotIn("99999999", rb.decode("utf-8"))
        self.assertNotIn("-88888888", rb.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
