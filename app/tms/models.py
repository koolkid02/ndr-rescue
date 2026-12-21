"""Plain types for the TMS layer: what goes over the wire and what we parse back out."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any


@dataclass(frozen=True)
class Request:
    method: str
    path: str
    headers: Mapping[str, str] = field(repr=False)  # holds the bearer key: never shown
    json: Any = None
    timeout: float = 10.0


@dataclass(frozen=True)
class Response:
    status: int
    headers: Mapping[str, str]
    json: Any


class TransportError(Exception):
    """No answer: timeout, reset, DNS. For a write, the TMS may or may not have applied it."""


Transport = Callable[[Request], Response]


@dataclass(frozen=True)
class NextAttempt:
    date: date
    slot: str


@dataclass(frozen=True)
class TimelineEntry:
    at: str
    event: str
    detail: str


@dataclass(frozen=True)
class Shipment:
    awb: str
    status: str
    next_attempt: NextAttempt | None
    opted_out: bool
    timeline: tuple[TimelineEntry, ...]
    address: Mapping[str, Any] = field(repr=False, default_factory=dict)  # PII
    payment_mode: str = ""  # "" when the TMS does not show it on the shipment


@dataclass(frozen=True)
class WriteResult:
    status: str
    next_attempt: NextAttempt | None


@dataclass(frozen=True)
class NdrRecord:
    """One NDR. The personal parts are kept out of repr so a log line cannot leak them."""

    ndr_id: str
    awb: str
    brand: str
    reason_code: str
    attempt_no: int
    attempted_at: str
    payment_mode: str
    cod_amount: int | None
    preferred_language: str | None
    item_names: tuple[str, ...]
    customer: Mapping[str, Any] = field(repr=False, default_factory=dict)  # name, phone: PII
    address: Mapping[str, Any] = field(repr=False, default_factory=dict)  # PII
    courier_remark: str = field(repr=False, default="")  # free text: never to a model
