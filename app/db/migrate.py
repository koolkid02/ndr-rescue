"""Versioned SQL migrations for SQLite. Each file in migrations/ runs once, in name order."""

from __future__ import annotations

import sqlite3
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def connect(path: str = ":memory:", *, shared: bool = False) -> sqlite3.Connection:
    """`shared=True` lets a web server's worker threads use the one connection (callers lock)."""
    conn = sqlite3.connect(path, check_same_thread=not shared)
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
        conn.executescript(f"BEGIN;\n{path.read_text()}\nCOMMIT;")
        conn.execute(
            "INSERT INTO schema_migrations VALUES (?, datetime('now'))",
            (path.name,),
        )
        conn.commit()
        applied.append(path.name)
    return applied
