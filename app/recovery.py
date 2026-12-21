"""Runs the service's recover() on a timer, so a TMS write that could not be confirmed (an opt-out, a
booking, an address) is retried without waiting for the customer to write again."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

log = logging.getLogger("ndr.recovery")


class RecoveryLoop:
    def __init__(self, tick: Callable[[], None], interval: float) -> None:
        self._tick, self._interval = tick, interval
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="recovery", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                self._tick()
            except Exception as e:  # one bad pass must not end the loop; class only, never the content
                log.error("recovery pass failed: %s", type(e).__name__)
