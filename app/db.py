"""SQLite persistence for the queue and settings."""
from __future__ import annotations

import sqlite3
import threading
import time
from typing import Any, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    url         TEXT NOT NULL,
    ident       TEXT NOT NULL,
    name        TEXT,
    size        INTEGER,
    folder      TEXT NOT NULL DEFAULT '',
    pw_hash     TEXT,
    status      TEXT NOT NULL,
    error       TEXT,
    attempts    INTEGER NOT NULL DEFAULT 0,
    position    REAL NOT NULL,
    final_path  TEXT,
    added_at    REAL NOT NULL,
    finished_at REAL
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""

DEFAULT_SETTINGS = {
    "ws_username": "",
    "ws_password": "",
    "max_retries": "10",
    "last_folder": "",
    "paused": "0",
}

# Statuses
VALIDATING = "validating"
NEEDS_PASSWORD = "needs_password"
QUEUED = "queued"
DOWNLOADING = "downloading"
WAITING_SLOT = "waiting_slot"
RETRY_WAIT = "retry_wait"
COMPLETED = "completed"
FAILED = "failed"
ACTIVE = (DOWNLOADING, WAITING_SLOT, RETRY_WAIT)


class DB:
    def __init__(self, path: str) -> None:
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.conn.executescript(SCHEMA)
            self.conn.execute("PRAGMA journal_mode=WAL")
            for k, v in DEFAULT_SETTINGS.items():
                self.conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (k, v))
            self.conn.commit()

    # --- settings ---
    def get_setting(self, key: str) -> str:
        with self.lock:
            row = self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row and row["value"] is not None else DEFAULT_SETTINGS.get(key, "")

    def set_setting(self, key: str, value: str) -> None:
        with self.lock:
            self.conn.execute(
                "INSERT INTO settings(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )
            self.conn.commit()

    # --- items ---
    def add_item(self, url: str, ident: str, folder: str) -> int:
        with self.lock:
            row = self.conn.execute("SELECT COALESCE(MAX(position), 0) AS p FROM items").fetchone()
            cur = self.conn.execute(
                "INSERT INTO items(url, ident, folder, status, position, added_at) VALUES (?,?,?,?,?,?)",
                (url, ident, folder, VALIDATING, row["p"] + 1, time.time()),
            )
            self.conn.commit()
            return int(cur.lastrowid)

    def get(self, item_id: int) -> Optional[dict]:
        with self.lock:
            row = self.conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
        return dict(row) if row else None

    def all_items(self) -> list[dict]:
        with self.lock:
            rows = self.conn.execute("SELECT * FROM items ORDER BY position").fetchall()
        return [dict(r) for r in rows]

    def items_with_status(self, *statuses: str) -> list[dict]:
        q = "SELECT * FROM items WHERE status IN (%s) ORDER BY position" % ",".join("?" * len(statuses))
        with self.lock:
            rows = self.conn.execute(q, statuses).fetchall()
        return [dict(r) for r in rows]

    def next_queued(self) -> Optional[dict]:
        with self.lock:
            row = self.conn.execute(
                "SELECT * FROM items WHERE status=? ORDER BY position LIMIT 1", (QUEUED,)
            ).fetchone()
        return dict(row) if row else None

    def update(self, item_id: int, **fields: Any) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k}=?" for k in fields)
        with self.lock:
            self.conn.execute(f"UPDATE items SET {cols} WHERE id=?", (*fields.values(), item_id))
            self.conn.commit()

    def delete(self, item_id: int) -> None:
        with self.lock:
            self.conn.execute("DELETE FROM items WHERE id=?", (item_id,))
            self.conn.commit()

    def clear_completed(self) -> None:
        with self.lock:
            self.conn.execute("DELETE FROM items WHERE status=?", (COMPLETED,))
            self.conn.commit()

    def reorder(self, ids: list[int]) -> None:
        """Give the listed items consecutive positions, keeping them in the slots they occupied."""
        with self.lock:
            rows = self.conn.execute(
                "SELECT id, position FROM items WHERE id IN (%s)" % ",".join("?" * len(ids)), ids
            ).fetchall()
            slots = sorted(r["position"] for r in rows)
            known = {r["id"] for r in rows}
            ordered = [i for i in ids if i in known]
            for pos, item_id in zip(slots, ordered):
                self.conn.execute("UPDATE items SET position=? WHERE id=?", (pos, item_id))
            self.conn.commit()
