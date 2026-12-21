"""The TMS client: retries with backoff, rate limiting, pagination and idempotent writes.

Reads are retried on 5xx, 429 and network errors. A write is retried the same way but always
with the SAME Idempotency-Key, and when it never gets a definite answer it raises
TmsOutcomeUnknown: the caller must read the shipment before saying anything to the customer.
The API key is kept in memory only and never appears in a log line or a repr.
"""

from __future__ import annotations

import logging
import random
import re
import time
from collections.abc import Callable, Iterator
from datetime import date
from typing import Any, Protocol

from app.agent.ports import PincodeStatus
from app.tms.errors import (
    TmsAuthError,
    TmsError,
    TmsNotFound,
    TmsOutcomeUnknown,
    TmsProtocolError,
    TmsRejected,
    TmsUnavailable,
)
from app.tms.models import (
    NdrRecord,
    NextAttempt,
    Request,
    Response,
    Shipment,
    TimelineEntry,
    Transport,
    TransportError,
    WriteResult,
)
from app.tms.ratelimit import RateLimiter

log = logging.getLogger("ndr.tms")


class TmsClient(Protocol):
    def get_ndr(self, awb: str) -> NdrRecord | None: ...
    def list_ndr(self, status: str = "open", per_page: int = 50) -> Iterator[NdrRecord]: ...
    def get_shipment(self, awb: str) -> Shipment: ...
    def reattempt(
        self, awb: str, day: date, slot: str, *, idempotency_key: str, note: str
    ) -> WriteResult: ...
    def check(self, pincode: str) -> PincodeStatus: ...
    def opt_out(self, awb: str, *, idempotency_key: str) -> bool: ...
    def mark_rto(self, awb: str, *, reason: str, idempotency_key: str) -> None: ...
    def set_prepaid(self, awb: str, *, idempotency_key: str) -> None: ...
    def update_address(
        self,
        awb: str,
        *,
        line1: str,
        landmark: str | None,
        city: str | None,
        pincode: str,
        idempotency_key: str,
    ) -> None: ...


class HttpTmsClient:
    def __init__(
        self,
        transport: Transport,
        api_key: str,
        *,
        limiter: RateLimiter | None = None,
        max_attempts: int = 5,
        base_delay: float = 0.5,
        max_delay: float = 8.0,
        sleep: Callable[[float], None] = time.sleep,
        jitter: Callable[[], float] = random.random,
    ) -> None:
        self._transport = transport
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._limiter = limiter or RateLimiter(sleep=sleep)
        self._max_attempts = max_attempts
        self._base, self._max_delay = base_delay, max_delay
        self._sleep, self._jitter = sleep, jitter

    def __repr__(self) -> str:
        return "HttpTmsClient(<key hidden>)"

    # ------------------------------------------------------------------ plumbing

    def _backoff(self, attempt: int) -> float:
        return float(min(self._max_delay, self._base * 2 ** (attempt - 1)) * (0.5 + self._jitter() / 2))

    def _call(
        self, method: str, path: str, body: Any = None, *, key: str | None = None, write: bool = False
    ) -> Response:
        headers = dict(self._headers)
        if key:
            headers["Idempotency-Key"] = key
        route = _loggable(path)
        for attempt in range(1, self._max_attempts + 1):
            self._limiter.acquire()
            delay = self._backoff(attempt)
            try:
                resp = self._transport(Request(method, path, headers, body))
            except TransportError:
                log.warning("tms %s %s: no response (attempt %d)", method, route, attempt)
            else:
                log.info("tms %s %s -> %d (attempt %d)", method, route, resp.status, attempt)
                if resp.status == 429:  # rejected before doing anything: always safe to retry
                    delay = _retry_after(resp) or delay
                elif resp.status >= 500:
                    pass  # for a write the TMS may have applied it: retry with the same key
                elif 200 <= resp.status < 300:
                    return resp
                else:
                    raise _definite(resp)
            if attempt < self._max_attempts:
                self._sleep(delay)
        raise TmsOutcomeUnknown(f"{method} {route}") if write else TmsUnavailable(f"{method} {route}")

    # ------------------------------------------------------------------ reads

    def get_ndr(self, awb: str) -> NdrRecord | None:
        rows = _field(self._call("GET", f"/v1/ndr?awb={awb}").json, "data")
        return _ndr(rows[0]) if rows else None

    def list_ndr(self, status: str = "open", per_page: int = 50) -> Iterator[NdrRecord]:
        page: int | None = 1
        while page is not None:
            body = self._call("GET", f"/v1/ndr?status={status}&page={page}&per_page={per_page}").json
            yield from (_ndr(row) for row in _field(body, "data"))
            page = body.get("next_page")

    def get_shipment(self, awb: str) -> Shipment:
        return _shipment(self._call("GET", f"/v1/shipments/{awb}").json)

    def check(self, pincode: str) -> PincodeStatus:
        """Implements PincodeChecker. A TMS that cannot answer is UNKNOWN, never "not serviceable"."""
        try:
            body = self._call("GET", f"/v1/pincodes/{pincode}").json
            ok = bool(_field(body, "valid")) and bool(_field(body, "serviceable"))
        except TmsError:
            return PincodeStatus.UNKNOWN
        return PincodeStatus.SERVICEABLE if ok else PincodeStatus.NOT_SERVICEABLE

    # ------------------------------------------------------------------ writes

    def reattempt(self, awb: str, day: date, slot: str, *, idempotency_key: str, note: str) -> WriteResult:
        body = {"date": day.isoformat(), "slot": slot, "note": note}
        resp = self._call("POST", f"/v1/shipments/{awb}/reattempt", body, key=idempotency_key, write=True)
        return WriteResult(str(_field(resp.json, "status")), _next_attempt(resp.json.get("next_attempt")))

    def update_address(
        self,
        awb: str,
        *,
        line1: str,
        landmark: str | None,
        city: str | None,
        pincode: str,
        idempotency_key: str,
    ) -> None:
        """Raises TmsRejected for BAD_PINCODE, NOT_SERVICEABLE or BAD_ADDRESS. The caller verifies."""
        body = {"line1": line1, "landmark": landmark, "city": city, "pincode": pincode}
        self._call("POST", f"/v1/shipments/{awb}/address", body, key=idempotency_key, write=True)

    def mark_rto(self, awb: str, *, reason: str, idempotency_key: str) -> None:
        """Return-to-origin. The sandbox accepts any reason and flips the shipment to RTO_CONFIRMED."""
        self._call("POST", f"/v1/shipments/{awb}/rto", {"reason": reason}, key=idempotency_key, write=True)

    def set_prepaid(self, awb: str, *, idempotency_key: str) -> None:
        """Switch a cash-on-delivery shipment to prepaid. The TMS sends the payment link, not us."""
        self._call(
            "POST", f"/v1/shipments/{awb}/payment-mode", {"mode": "prepaid"}, key=idempotency_key, write=True
        )

    def opt_out(self, awb: str, *, idempotency_key: str) -> bool:
        """True if the TMS now shows the customer as opted out."""
        resp = self._call("POST", f"/v1/shipments/{awb}/opt-out", {}, key=idempotency_key, write=True)
        return bool(_field(resp.json, "opted_out"))


def _loggable(path: str) -> str:
    """The route as it may appear in a log. A pincode is part of an address, so it never does."""
    return re.sub(r"/pincodes/[^/?]*", "/pincodes/{pincode}", path.split("?")[0])


# ---------------------------------------------------------------------- parsing


def _retry_after(resp: Response) -> float | None:
    raw = next((v for k, v in resp.headers.items() if k.lower() == "retry-after"), None)
    try:
        return max(0.0, float(raw)) if raw is not None else None
    except ValueError:
        return None


def _definite(resp: Response) -> TmsError:
    err = resp.json.get("error", {}) if isinstance(resp.json, dict) else {}
    code = str(err.get("code", "UNKNOWN"))
    if resp.status in (401, 403):
        return TmsAuthError(code)
    if resp.status == 404:
        return TmsNotFound(code)
    return TmsRejected(resp.status, code)


def _field(body: Any, name: str) -> Any:
    if not isinstance(body, dict) or name not in body:
        raise TmsProtocolError(f"response has no {name!r}")
    return body[name]


def _next_attempt(raw: Any) -> NextAttempt | None:
    if not raw:
        return None
    try:
        return NextAttempt(date.fromisoformat(raw["date"]), str(raw["slot"]))
    except (KeyError, ValueError, TypeError):
        raise TmsProtocolError("bad next_attempt") from None


def _shipment(body: Any) -> Shipment:
    entries = tuple(
        TimelineEntry(str(e.get("at", "")), str(e.get("event", "")), str(e.get("detail", "")))
        for e in _field(body, "timeline")
    )
    return Shipment(
        awb=str(_field(body, "awb")),
        status=str(_field(body, "status")),
        next_attempt=_next_attempt(body.get("next_attempt")),
        opted_out=bool(body.get("opted_out", False)),
        timeline=entries,
        address=body.get("address") or {},
        payment_mode=str(body.get("payment_mode") or ""),
    )


def _ndr(row: Any) -> NdrRecord:
    try:
        return NdrRecord(
            ndr_id=str(row["ndr_id"]),
            awb=str(row["awb"]),
            brand=str(row["brand"]),
            reason_code=str(row["reason_code"]),
            attempt_no=int(row["attempt_no"]),
            attempted_at=str(row["attempted_at"]),
            payment_mode=str(row["payment_mode"]),
            cod_amount=row.get("cod_amount"),
            preferred_language=(row.get("customer") or {}).get("preferred_language"),
            item_names=tuple(str(i.get("name", "")) for i in row.get("items", [])),
            customer=row.get("customer") or {},
            address=row.get("address") or {},
            courier_remark=str(row.get("courier_remark", "")),
        )
    except (KeyError, TypeError, ValueError):
        raise TmsProtocolError("unexpected NDR shape") from None
