"""The poller: read the TMS's open NDRs (paginated) and start each case once.

Off unless POLLER_ENABLED is set. It uses the TMS key from the environment (TMS_API_KEY) through the same
per-key client as everything else, so the 30-requests-a-minute limit and the retries apply. Each run starts at
most `max_per_run` cases; the rest wait for the next run. A case that already exists (started before, by the
poller or by a tester through the eval hook) is skipped, so nobody is opened twice. The poller only starts and
opens: it writes nothing to the TMS. Logs carry counts and exception class names, never the key or data.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from app.agent.service import ConversationService
from app.tms.errors import TmsError

log = logging.getLogger("ndr.poller")


@dataclass(frozen=True)
class RunResult:
    listed: int = 0  # open NDRs seen this run
    started: int = 0
    already_started: int = 0
    pages: int = 0
    capped: bool = False  # stopped at the cap with more still to start
    error: str = ""  # the class of the TMS error that ended the run, if any


class Poller:
    def __init__(
        self, service: ConversationService, api_key: str, *, max_per_run: int = 20, status: str = "open"
    ) -> None:
        self._service, self._key = service, api_key
        self._max, self._status = max(1, max_per_run), status

    def __repr__(self) -> str:
        return "Poller(<key hidden>)"

    def run_once(self) -> RunResult:
        listed = started = already = pages = 0
        capped, error = False, ""
        client = self._service.client_for(self._key)
        try:
            for ndr in client.list_ndr(status=self._status):
                listed += 1
                if self._service.start_from_ndr(ndr, self._key) is None:
                    already += 1
                    continue
                started += 1
                if started >= self._max:
                    capped = True
                    break
            pages = -(-listed // 50)  # the client reads 50 to a page
        except TmsError as e:
            error = type(e).__name__
        log.info(
            "poll run: listed=%d started=%d already=%d capped=%s error=%s",
            listed,
            started,
            already,
            capped,
            error,
        )
        return RunResult(listed, started, already, pages, capped, error)
