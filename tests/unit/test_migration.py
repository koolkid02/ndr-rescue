"""The migration and docs/schema.dbml must say the same thing."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pytest

from app.db.migrate import apply_migrations, connect

ROOT = Path(__file__).resolve().parents[2]


def _dbml_columns() -> dict[str, set[str]]:
    tables: dict[str, set[str]] = {}
    current: str | None = None
    in_indexes = False
    for line in (ROOT / "docs" / "schema.dbml").read_text().splitlines():
        if m := re.match(r"Table (\w+) \{", line):
            current, in_indexes = m.group(1), False
            tables[current] = set()
        elif current and line.strip().startswith("indexes"):
            in_indexes = True
        elif current and line == "}":
            current = None
        elif current and not in_indexes and (m := re.match(r"  (\w+) (text|integer|real)\b", line)):
            tables[current].add(m.group(1))
    return tables


@pytest.fixture
def db() -> sqlite3.Connection:
    conn = connect()
    apply_migrations(conn)
    return conn


def test_every_table_and_column_in_the_dbml_exists(db: sqlite3.Connection) -> None:
    for table, cols in _dbml_columns().items():
        actual = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
        assert actual == cols, f"{table}: dbml and migration differ: {actual ^ cols}"


def test_pragmas_and_rerun(db: sqlite3.Connection) -> None:
    assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert apply_migrations(db) == []  # already applied, nothing to do


def _case(db: sqlite3.Connection) -> None:
    db.execute("INSERT INTO pii_customers VALUES ('c1','n','p','h',NULL,'t')")
    db.execute("INSERT INTO shipments VALUES ('a1','b','c1','cod',100,'[]','t')")
    db.execute("INSERT INTO ndr_events VALUES ('n1','a1','R',NULL,1,'t','t')")
    db.execute("INSERT INTO cases (id,ndr_id,state,created_at) VALUES ('k1','n1','new','t')")


def test_blocked_message_cannot_carry_text(db: sqlite3.Connection) -> None:
    _case(db)
    ok = "INSERT INTO messages (id,case_id,sender,masked_text,guard_status,created_at) VALUES (?,?,?,?,?,?)"
    db.execute(ok, ("m1", "k1", "customer", None, "blocked", "t"))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(ok, ("m2", "k1", "customer", "some text", "blocked", "t"))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(ok, ("m3", "k1", "customer", "x", "maybe", "t"))


def test_pii_entities_cannot_store_a_value(db: sqlite3.Connection) -> None:
    _case(db)
    db.execute("INSERT INTO messages (id,case_id,sender,created_at) VALUES ('m1','k1','customer','t')")
    sql = "INSERT INTO entities VALUES (?,?,?,?,?,?,?,NULL)"
    db.execute(sql, ("e1", "m1", "slot", 0, "morning", "rules", "SLOT-01"))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(sql, ("e2", "m1", "pincode", 1, "560038", "regex", "PIN-IN-01"))


def test_foreign_keys_are_enforced(db: sqlite3.Connection) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO messages (id,case_id,sender,created_at) VALUES ('m1','nope','customer','t')")
