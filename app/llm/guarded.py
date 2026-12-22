"""Wraps any classifier with the safety rules: a confidence floor and a circuit breaker.

On any failure, a low confidence, or an open breaker the caller gets a result with no intent, and the
conversation carries on with the deterministic rules alone. The classifier is never required.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import replace

from app.llm.intent import IntentClassifier, IntentRequest, IntentResult


class GuardedClassifier:
    def __init__(
        self,
        inner: IntentClassifier,
        *,
        min_confidence: float = 0.6,
        breaker_after: int = 3,
        cooldown_seconds: float = 30.0,
        max_per_minute: int = 0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._inner, self._floor = inner, min_confidence
        self._after, self._cooldown, self._clock = breaker_after, cooldown_seconds, clock
        self._fails, self._open_until = 0, 0.0
        self._max_rpm, self._stamps = max_per_minute, deque()  # type: ignore[var-annotated]
        self._lock = threading.Lock()  # guards the counters only, never the model call itself

    def classify(self, req: IntentRequest) -> IntentResult:
        with self._lock:
            if self._clock() < self._open_until:
                return IntentResult(None, status="circuit_open")  # recently failing: do not wait for it again
            if self._max_rpm:  # over our own budget: do not call, do not wait, let the rules answer
                now = self._clock()
                while self._stamps and now - self._stamps[0] >= 60:
                    self._stamps.popleft()
                if len(self._stamps) >= self._max_rpm:
                    return IntentResult(None, status="skipped", detail="local_rate_limit")
                self._stamps.append(now)
        try:
            res = self._inner.classify(req)  # outside the lock: a slow call must not hold up the others
        except Exception:
            res = IntentResult(None, status="error")
        with self._lock:
            if res.status in ("timeout", "error", "invalid"):
                self._fails += 1
                if self._fails >= self._after:
                    self._open_until, self._fails = self._clock() + self._cooldown, 0
                return replace(res, intent=None)
            self._fails = 0
        if res.intent is not None and res.confidence < self._floor:
            return replace(
                res, intent=None, status="low_confidence", low_intent=res.intent, text=None, chat=False
            )
        return res
