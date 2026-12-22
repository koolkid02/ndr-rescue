"""One slow call must not hold up every other conversation, and the shared SQLite connection stays safe."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app.llm.intent import IntentResult
from tests.conftest import KEY
from tests.integration.helpers import Env


class Blocking:
    """A classifier that hangs on messages containing "last week" until released."""

    def __init__(self) -> None:
        self.entered, self.release = threading.Event(), threading.Event()

    def classify(self, req: Any) -> IntentResult:
        if "last week" in str(req.text):
            self.entered.set()
            self.release.wait(15)
        return IntentResult("other", 0.9, "ok", 1, 1, 1, 0.0, "fake")


def _add(env: Env, n: int) -> tuple[str, str]:
    awb, ndr = f"DLVCONC{n:04d}", f"NDRCONC{n:04d}"
    env.fake.add_shipment(awb)
    env.fake.add_ndr(awb, ndr)
    env.fake.ndrs[-1]["customer"]["phone"] = f"9{n:09d}"
    return awb, ndr


def _within(seconds: float, fn: Any, *args: Any) -> Any:
    """Run fn in a thread; fail the test if it does not finish in time."""
    out: list[Any] = []
    t = threading.Thread(target=lambda: out.append(fn(*args)), daemon=True)
    t.start()
    t.join(seconds)
    assert not t.is_alive(), "blocked behind another conversation"
    return out[0]


def test_a_slow_model_call_does_not_block_another_conversation() -> None:
    clf = Blocking()
    env = Env(lang="en", classifier=clf)
    svc = env.app.state.service
    a = env.start()["conversation_id"]
    awb2, _ = _add(env, 1)
    b, _opening = svc.start(awb2, KEY)

    slow = threading.Thread(target=lambda: svc.handle(a, "that thing from last week, you know"), daemon=True)
    slow.start()
    assert clf.entered.wait(5)  # conversation A is now stuck inside the model call
    try:
        reply = _within(3, svc.handle, b, "tomorrow evening")
        assert "Shall I book" in reply[0]
    finally:
        clf.release.set()
        slow.join(5)


def test_starting_a_conversation_is_not_blocked_by_a_slow_turn() -> None:
    clf = Blocking()
    env = Env(lang="en", classifier=clf)
    svc = env.app.state.service
    a = env.start()["conversation_id"]
    awb3, _ = _add(env, 2)
    slow = threading.Thread(target=lambda: svc.handle(a, "that thing from last week, you know"), daemon=True)
    slow.start()
    assert clf.entered.wait(5)
    try:
        _cid, texts = _within(3, svc.start, awb3, KEY)
        assert texts
    finally:
        clf.release.set()
        slow.join(5)


def test_the_background_pass_skips_a_busy_conversation_instead_of_waiting_for_it() -> None:
    clf = Blocking()
    env = Env(lang="en", classifier=clf)
    svc = env.app.state.service
    a = env.start()["conversation_id"]
    slow = threading.Thread(target=lambda: svc.handle(a, "that thing from last week, you know"), daemon=True)
    slow.start()
    assert clf.entered.wait(5)
    try:
        _within(3, svc.recover)
    finally:
        clf.release.set()
        slow.join(5)


def test_two_messages_to_the_same_conversation_are_handled_one_at_a_time() -> None:
    env = Env(lang="en")
    svc = env.app.state.service
    cid = env.start()["conversation_id"]
    with ThreadPoolExecutor(4) as pool:
        outs = list(pool.map(lambda _: svc.handle(cid, "tomorrow evening"), range(4)))
    assert sum("Shall I book" in o[0] for o in outs if o) >= 1
    assert env.fake.applied(next(iter(env.fake.shipments))) == 0  # nothing confirmed, nothing written twice


def test_many_conversations_at_once_each_book_exactly_once_and_the_database_stays_consistent() -> None:
    env = Env(lang="en")
    svc = env.app.state.service
    pairs = [_add(env, n) for n in range(10, 22)]
    keys = [f"tester-key-{n}" for n in range(len(pairs))]  # 30 requests a minute is per key
    for k in keys:
        env.fake.also_accept(k)
    cids = [svc.start(awb, k)[0] for (awb, _), k in zip(pairs, keys, strict=True)]
    stop = threading.Event()
    errors: list[BaseException] = []

    def console_reads() -> None:  # the desk console reads the same connection while turns write
        while not stop.is_set():
            try:
                env.app.state.conn.execute("SELECT state, COUNT(*) FROM cases GROUP BY state").fetchall()
                time.sleep(0.002)
            except BaseException as e:  # noqa: BLE001
                errors.append(e)
                return

    reader = threading.Thread(target=console_reads, daemon=True)
    reader.start()

    def book(cid: str) -> bool:
        svc.handle(cid, "tomorrow evening")
        return "booked" in svc.handle(cid, "yes")[0].lower()

    try:
        with ThreadPoolExecutor(12) as pool:
            done = list(pool.map(book, cids))
    finally:
        stop.set()
        reader.join(5)
    assert not errors and all(done)
    for awb, _ in pairs:
        assert env.fake.applied(awb) == 1
    row = env.app.state.conn.execute("SELECT COUNT(*) FROM tms_writes WHERE status = 'succeeded'").fetchone()
    assert row[0] == 12
