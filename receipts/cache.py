"""A tiny SQLite cache for HTTP responses.

Public APIs (Wikipedia, Crossref, OpenAlex) are free but rate limited, and
audits re-check the same entities often, so responses are cached by URL.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

DEFAULT_TTL = 7 * 24 * 3600


class HttpCache:
    def __init__(self, path: str | Path = ":memory:", ttl: float = DEFAULT_TTL) -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        self.ttl = ttl
        with self._lock:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS responses ("
                " key TEXT PRIMARY KEY, status INTEGER NOT NULL,"
                " body TEXT NOT NULL, fetched_at REAL NOT NULL)"
            )
            self._conn.commit()

    def get(self, key: str) -> tuple[int, str] | None:
        with self._lock:
            row = self._conn.execute("SELECT status, body, fetched_at FROM responses WHERE key = ?", (key,)).fetchone()
        if row is None:
            return None
        status, body, fetched_at = row
        if time.time() - fetched_at > self.ttl:
            return None
        return status, body

    def set(self, key: str, status: int, body: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO responses (key, status, body, fetched_at) VALUES (?, ?, ?, ?)",
                (key, status, body, time.time()),
            )
            self._conn.commit()

    def __len__(self) -> int:
        with self._lock:
            return self._conn.execute("SELECT COUNT(*) FROM responses").fetchone()[0]

    def close(self) -> None:
        with self._lock:
            self._conn.close()
