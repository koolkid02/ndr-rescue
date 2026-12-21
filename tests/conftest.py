"""Shared fixtures: a fake TMS on a fake clock, an in-memory database, and a writer."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

import pytest

from app.db.migrate import apply_migrations, connect
from app.tms.client import HttpTmsClient
from app.tms.ratelimit import RateLimiter
from app.tms.writes import RescheduleWriter
from tests.fake_tms import FakeClock, FakeTms

KEY = "sandbox-key"
MON = date(2026, 12, 21)  # IST "today" in the writer tests: Tue 22nd and Wed 23rd are in the window
AWB, NDR, CASE = "DLVTEST0001", "NDRTEST0001", "case-1"


def ist_morning(day: date) -> datetime:
    """A UTC instant that is 11:30 on `day` in India."""
    return datetime(day.year, day.month, day.day, 6, 0, tzinfo=UTC)


@dataclass
class World:
    clock: FakeClock
    fake: FakeTms
    conn: sqlite3.Connection
    client: HttpTmsClient
    writer: RescheduleWriter
    today: list[date] = field(default_factory=lambda: [MON])

    def set_today(self, day: date) -> None:
        self.today[0] = day
        self.fake.today = day

    def restart(self) -> RescheduleWriter:
        """A new process: fresh client and writer, same database and same TMS."""
        self.client = make_client(self.fake, self.clock)
        self.writer = RescheduleWriter(self.client, self.conn, now=lambda: ist_morning(self.today[0]))
        return self.writer

    def book(self, day: date, slot: str = "evening"):  # type: ignore[no-untyped-def]
        return self.writer.reschedule(CASE, NDR, AWB, day, slot)


def make_client(fake: FakeTms, clock: FakeClock) -> HttpTmsClient:
    return HttpTmsClient(
        fake,
        KEY,
        limiter=RateLimiter(clock=clock.now, sleep=clock.sleep),
        sleep=clock.sleep,
        jitter=lambda: 1.0,  # no randomness in tests: delays are exactly 0.5, 1, 2, 4
    )


@pytest.fixture
def world() -> World:
    clock = FakeClock()
    fake = FakeTms(today=MON, clock=clock, api_key=KEY)
    fake.add_shipment(AWB)
    fake.add_ndr(AWB, NDR)
    conn = connect()
    apply_migrations(conn)
    conn.execute("INSERT INTO pii_customers VALUES ('c1', 'n', 'p', 'h', NULL, 't')")
    conn.execute(f"INSERT INTO shipments VALUES ('{AWB}', 'b', 'c1', 'cod', 399, '[]', 't')")
    conn.execute(f"INSERT INTO ndr_events VALUES ('{NDR}', '{AWB}', 'R', NULL, 1, 't', 't')")
    conn.execute(
        f"INSERT INTO cases (id, ndr_id, state, created_at) VALUES ('{CASE}', '{NDR}', 'confirming', 't')"
    )
    conn.commit()
    client = make_client(fake, clock)
    today = [MON]
    writer = RescheduleWriter(client, conn, now=lambda: ist_morning(today[0]))
    return World(clock, fake, conn, client, writer, today)
