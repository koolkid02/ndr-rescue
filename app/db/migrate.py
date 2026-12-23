"""Versioned SQL migrations for SQLite. Each file in migrations/ runs once, in name order."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


class _Rows:
    """The rows of a finished SELECT, read inside the connection lock, so nothing is fetched lazily from
    a cursor while another thread uses the connection."""

    def __init__(self, rows: list[Any]) -> None:
        self._rows, self._i = rows, 0

    def fetchone(self) -> Any:
        if self._i >= len(self._rows):
            return None
        self._i += 1
        return self._rows[self._i - 1]

    def fetchall(self) -> list[Any]:
        out, self._i = self._rows[self._i :], len(self._rows)
        return out

    def fetchmany(self, size: int = 1) -> list[Any]:
        out = self._rows[self._i : self._i + size]
        self._i += len(out)
        return out

    def __iter__(self) -> Iterator[Any]:
        return iter(self.fetchall())


class SharedConnection(sqlite3.Connection):
    """One SQLite connection used by many threads: every statement and every commit holds one lock, and a
    SELECT is read to the end before the lock is released. Each write is committed at once by its caller,
    so another thread's commit can only ever persist work that was already meant to be saved."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._lock = threading.RLock()

    def execute(self, sql: str, parameters: Any = (), /) -> Any:
        with self._lock:
            cur = super().execute(sql, parameters)
            return _Rows(cur.fetchall()) if cur.description is not None else cur

    def executemany(self, sql: str, seq: Any, /) -> sqlite3.Cursor:
        with self._lock:
            return super().executemany(sql, seq)

    def executescript(self, sql_script: str, /) -> sqlite3.Cursor:
        with self._lock:
            return super().executescript(sql_script)

    def commit(self) -> None:
        with self._lock:
            super().commit()

    def rollback(self) -> None:
        with self._lock:
            super().rollback()


def connect(path: str = ":memory:", *, shared: bool = False) -> sqlite3.Connection:
    """`shared=True` lets a web server's worker threads use the one connection (see SharedConnection)."""
    if shared:
        conn: sqlite3.Connection = sqlite3.connect(path, check_same_thread=False, factory=SharedConnection)
    else:
        conn = sqlite3.connect(path, check_same_thread=True)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def apply_migrations(conn: sqlite3.Connection, directory: Path = MIGRATIONS_DIR) -> list[str]:
    """Apply any migration not yet recorded. Returns the names applied this call."""
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT)")
    done = {row[0] for row in conn.execute("SELECT name FROM schema_migrations")}
    applied: list[str] = []
    for path in sorted(directory.glob("*.sql")):
        if path.name in done:
            continue
        conn.commit()
        conn.execute(
            "PRAGMA foreign_keys = OFF"
        )  # a table rebuild needs this; it cannot change inside a transaction
        try:
            conn.executescript(f"BEGIN;\n{path.read_text()}\nCOMMIT;")
            broken = conn.execute("PRAGMA foreign_key_check").fetchall()
        finally:
            conn.execute("PRAGMA foreign_keys = ON")
        if broken:
            raise RuntimeError(f"migration {path.name} left broken foreign keys")
        conn.execute(
            "INSERT INTO schema_migrations VALUES (?, datetime('now'))",
            (path.name,),
        )
        conn.commit()
        applied.append(path.name)
    return applied
