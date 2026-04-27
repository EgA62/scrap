"""Checkpoint SQLite para crawl con soporte de reanudación (--resume)."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path


class Checkpoint:
    """
    Estado persistente de un crawl en SQLite.

    Tablas:
      visited  — URLs ya procesadas con su status HTTP.
      queue    — URLs pendientes de procesar.
      items    — Items extraídos (JSONL).
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._conn = sqlite3.connect(self.path)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS visited (
                url     TEXT PRIMARY KEY,
                status  INTEGER,
                ts      TEXT DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS queue (
                url      TEXT PRIMARY KEY,
                added_at TEXT DEFAULT (datetime('now'))
            );
            CREATE TABLE IF NOT EXISTS items (
                id   INTEGER PRIMARY KEY AUTOINCREMENT,
                data TEXT,
                ts   TEXT DEFAULT (datetime('now'))
            );
        """)
        self._conn.commit()

    # --- visited ---

    def is_visited(self, url: str) -> bool:
        cur = self._conn.execute("SELECT 1 FROM visited WHERE url=?", (url,))
        return cur.fetchone() is not None

    def mark_visited(self, url: str, status: int) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO visited(url, status) VALUES(?,?)", (url, status)
        )
        self._conn.commit()

    def count_visited(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM visited").fetchone()[0]

    # --- queue ---

    def enqueue(self, url: str) -> None:
        self._conn.execute("INSERT OR IGNORE INTO queue(url) VALUES(?)", (url,))
        self._conn.commit()

    def dequeue(self) -> str | None:
        row = self._conn.execute(
            "SELECT url FROM queue ORDER BY added_at LIMIT 1"
        ).fetchone()
        if not row:
            return None
        url = row[0]
        self._conn.execute("DELETE FROM queue WHERE url=?", (url,))
        self._conn.commit()
        return url

    def queue_size(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM queue").fetchone()[0]

    def restore_queue(self) -> list[str]:
        return [r[0] for r in self._conn.execute("SELECT url FROM queue ORDER BY added_at")]

    # --- items ---

    def save_item(self, item: dict) -> None:
        self._conn.execute(
            "INSERT INTO items(data) VALUES(?)", (json.dumps(item, ensure_ascii=False),)
        )
        self._conn.commit()

    def get_items(self) -> list[dict]:
        rows = self._conn.execute("SELECT data FROM items ORDER BY id").fetchall()
        return [json.loads(r[0]) for r in rows]

    def count_items(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "Checkpoint":
        return self

    def __exit__(self, *_) -> None:
        self.close()
