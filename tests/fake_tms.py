"""A fake TMS that behaves like the sandbox we probed, with faults on demand.

Measured on the real sandbox: the same Idempotency-Key replays the first answer and writes
nothing; a NEW key with the same request books again (a second timeline entry, last write wins);
no key at all books too; a date outside today..+3 (or a Sunday) is a 422 BAD_DATE.

Faults are queued per route and consumed one request at a time:
  None        behave normally
  "500"       return 500, nothing applied
  "timeout"   no response at all, nothing applied
  "429:N"     return 429 with Retry-After N, nothing applied
  "500_after" APPLY the write, then return 500   (the response to a successful write is lost)
  "drop"      APPLY the write, then no response  (the response to a successful write is lost)
"""

from __future__ import annotations

import urllib.parse
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from app.tms.models import Request, Response, TransportError


class FakeClock:
    def __init__(self) -> None:
        self.t = 0.0
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.t += seconds


@dataclass(frozen=True)
class Recorded:
    method: str
    route: str
    at: float
    idem_key: str | None


def _err(status: int, code: str, message: str = "") -> Response:
    return Response(status, {}, {"error": {"code": code, "message": message or code}})


class FakeTms:
    def __init__(self, *, today: date, clock: FakeClock, api_key: str = "sandbox-key") -> None:
        self.today, self.clock, self._key = today, clock, api_key
        self._extra_keys: set[str] = set()  # other tenants that see the same data
        self.shipments: dict[str, dict[str, Any]] = {}
        self.ndrs: list[dict[str, Any]] = []
        self.serviceable: set[str] = {"560038", "400021", "400013", "226010", "110016", "641012", "560001"}
        self.requests: list[Recorded] = []
        self.on_request: Callable[[Request], None] | None = None  # called before a write is applied
        self.after_apply: Callable[[str], None] | None = None  # called right after a write is applied
        self._faults: dict[str, deque[str | None]] = defaultdict(deque)
        self._idem: dict[str, dict[str, Any]] = {}
        self._n = 0

    # ------------------------------------------------------------------ setup and inspection

    def add_shipment(self, awb: str) -> None:
        self.shipments[awb] = {
            "awb": awb, "brand": "Wakefit", "status": "NDR", "payment_mode": "COD", "cod_amount": 399,
            "address": {"line1": "108, Civil Lines", "landmark": None, "city": "Mumbai", "pincode": "400013"},
            "next_attempt": None,
            "opted_out": False,
            "timeline": [{"at": "t0", "event": "DELIVERY_FAILED", "detail": "CUSTOMER_NOT_REACHABLE"}],
        }  # fmt: skip

    def add_ndr(self, awb: str, ndr_id: str, **extra: Any) -> None:
        self.ndrs.append({
            "ndr_id": ndr_id, "awb": awb, "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE",
            "courier_remark": "Phone switched off", "attempt_no": 2, "attempted_at": "2026-12-20T10:00:00Z",
            "payment_mode": "COD", "cod_amount": 399,
            "customer": {"name": "Test Person", "phone": "9000000000", "preferred_language": None},
            "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"},
            "items": [{"sku": "S1", "name": "Kurta", "qty": 1}], **extra,
        })  # fmt: skip

    def also_accept(self, key: str) -> None:
        self._extra_keys.add(key)

    def inject(self, route: str, *faults: str | None) -> None:
        self._faults[route].extend(faults)

    def opt_outs(self, awb: str) -> int:
        return sum(1 for e in self.shipments[awb]["timeline"] if e["event"] == "CUSTOMER_OPTED_OUT")

    def rtos(self, awb: str) -> int:
        return sum(1 for e in self.shipments[awb]["timeline"] if e["event"] == "RTO_CONFIRMED")

    def address_updates(self, awb: str) -> int:
        return sum(1 for e in self.shipments[awb]["timeline"] if e["event"] == "ADDRESS_UPDATED")

    def address(self, awb: str) -> dict[str, Any]:
        return dict(self.shipments[awb]["address"])

    def applied(self, awb: str) -> int:
        """How many re-attempt entries are in the shipment's timeline: 1 means booked exactly once."""
        return sum(1 for e in self.shipments[awb]["timeline"] if e["event"] == "REATTEMPT_SCHEDULED")

    def next_attempt(self, awb: str) -> tuple[str, str] | None:
        na = self.shipments[awb]["next_attempt"]
        return (na["date"], na["slot"]) if na else None

    def set_next_attempt(self, awb: str, day: str, slot: str) -> None:
        self.shipments[awb]["next_attempt"] = {"date": day, "slot": slot}  # someone else (the desk)

    def posts(self, route: str = "reattempt") -> list[Recorded]:
        return [r for r in self.requests if r.method == "POST" and r.route == route]

    # ------------------------------------------------------------------ the transport

    def __call__(self, req: Request) -> Response:
        path, _, query = req.path.partition("?")
        parts = path.strip("/").split("/")  # v1, shipments, AWB, reattempt
        route = (
            "reattempt" if req.method == "POST" and parts[-1] == "reattempt"
            else "optout" if req.method == "POST" and parts[-1] == "opt-out"
            else "address" if req.method == "POST" and parts[-1] == "address"
            else "rto" if req.method == "POST" and parts[-1] == "rto"
            else "payment" if req.method == "POST" and parts[-1] == "payment-mode"
            else "shipment" if parts[:2] == ["v1", "shipments"]
            else "pincode" if parts[:2] == ["v1", "pincodes"]
            else "ndr"
        )  # fmt: skip
        self.requests.append(
            Recorded(req.method, route, self.clock.now(), req.headers.get("Idempotency-Key"))
        )
        if req.headers.get("Authorization") not in {f"Bearer {k}" for k in (self._key, *self._extra_keys)}:
            return _err(401, "UNAUTHORIZED", "Missing or invalid API key")
        fault = self._faults[route].popleft() if self._faults[route] else None
        if fault == "timeout":
            raise TransportError("timeout")
        if fault == "500":
            return _err(500, "INTERNAL", "Upstream timeout")
        if fault and fault.startswith("429:"):
            return Response(429, {"Retry-After": fault.split(":")[1]}, {"error": {"code": "RATE_LIMITED"}})

        resp = self._handle(route, req, parts, query)
        if fault == "500_after":
            return _err(500, "INTERNAL", "Upstream timeout")
        if fault == "drop":
            raise TransportError("connection reset")
        return resp

    def _handle(self, route: str, req: Request, parts: list[str], query: str) -> Response:
        if route == "pincode":
            pin = parts[-1]
            valid = len(pin) == 6 and pin.isdigit()
            return Response(
                200, {}, {"pincode": pin, "valid": valid, "serviceable": valid and pin in self.serviceable}
            )
        if route == "ndr":
            q = dict(urllib.parse.parse_qsl(query))
            rows = [r for r in self.ndrs if "awb" not in q or r["awb"] == q["awb"]]
            page, per = int(q.get("page", 1)), int(q.get("per_page", 50))
            chunk = rows[(page - 1) * per : page * per]
            more = page * per < len(rows)
            return Response(200, {}, {"data": chunk, "page": page, "per_page": per, "total": len(rows),
                                       "next_page": page + 1 if more else None})  # fmt: skip
        awb = parts[2]
        if awb not in self.shipments:
            return _err(404, "NOT_FOUND", "No such shipment")
        if route == "shipment":
            return Response(200, {}, self.shipments[awb])
        if route == "optout":
            return self._opt_out(awb, req)
        if route == "address":
            return self._address(awb, req)
        if route == "rto":
            return self._rto(awb, req)
        if route == "payment":
            return self._payment(awb, req)
        return self._reattempt(awb, req)

    def prepaid_switches(self, awb: str) -> int:
        return sum(1 for e in self.shipments[awb]["timeline"] if e["event"] == "PAYMENT_MODE_CHANGED")

    def _payment(self, awb: str, req: Request) -> Response:
        """As probed on the real sandbox: PREPAID_PENDING and a payment_link; same key replays."""
        key = req.headers.get("Idempotency-Key")
        if key and key in self._idem:
            return Response(200, {}, self._idem[key])
        if (req.json or {}).get("mode") != "prepaid":
            return _err(422, "BAD_MODE", "mode must be prepaid")
        ship = self.shipments[awb]
        self._n += 1
        ship["payment_mode"] = "PREPAID_PENDING"  # as the real sandbox: pending until paid
        ship["timeline"].append(
            {"at": f"t{self._n}", "event": "PAYMENT_MODE_CHANGED", "detail": "PREPAID_PENDING"}
        )
        answer = {
            "awb": awb, "status": ship["status"], "next_attempt": ship["next_attempt"],
            "payment_mode": "PREPAID_PENDING", "payment_link": f"https://pay.example/{awb}",
            "opted_out": ship["opted_out"],
        }  # fmt: skip
        if key:
            self._idem[key] = answer
        if self.after_apply:
            self.after_apply(awb)
        return Response(200, {}, answer)

    def _rto(self, awb: str, req: Request) -> Response:
        key = req.headers.get("Idempotency-Key")
        if key and key in self._idem:
            return Response(200, {}, self._idem[key])
        ship = self.shipments[awb]
        self._n += 1
        ship["status"] = "RTO_CONFIRMED"
        ship["timeline"].append(
            {"at": f"t{self._n}", "event": "RTO_CONFIRMED", "detail": (req.json or {}).get("reason", "")}
        )
        answer = {
            "awb": awb,
            "status": ship["status"],
            "next_attempt": ship["next_attempt"],
            "opted_out": ship["opted_out"],
        }
        if key:
            self._idem[key] = answer
        if self.after_apply:
            self.after_apply(awb)
        return Response(200, {}, answer)

    def _address(self, awb: str, req: Request) -> Response:
        body = req.json or {}
        key = req.headers.get("Idempotency-Key")
        if key and key in self._idem:
            return Response(200, {}, self._idem[key])  # replay: the first answer, nothing written
        if not body.get("line1"):
            return _err(422, "BAD_ADDRESS", "line1 is required")
        pin = str(body.get("pincode", ""))
        if not (len(pin) == 6 and pin.isdigit()):
            return _err(422, "BAD_PINCODE", "pincode must be 6 digits")
        if pin not in self.serviceable:
            return _err(422, "NOT_SERVICEABLE", "We do not deliver to this pincode")
        if self.on_request:
            self.on_request(req)
        ship = self.shipments[awb]
        self._n += 1
        ship["address"] = {k: body.get(k) for k in ("line1", "landmark", "city", "pincode")}
        ship["timeline"].append(
            {"at": f"t{self._n}", "event": "ADDRESS_UPDATED", "detail": f"{body['line1']}, {pin}"}
        )
        answer = {
            "awb": awb,
            "status": ship["status"],
            "address": ship["address"],
            "opted_out": ship["opted_out"],
        }
        if key:
            self._idem[key] = answer
        if self.after_apply:
            self.after_apply(awb)
        return Response(200, {}, answer)

    def _opt_out(self, awb: str, req: Request) -> Response:
        key = req.headers.get("Idempotency-Key")
        ship = self.shipments[awb]
        if not (key and key in self._idem):
            self._n += 1
            ship["opted_out"] = True
            ship["timeline"].append({"at": f"t{self._n}", "event": "CUSTOMER_OPTED_OUT", "detail": ""})
        answer = {
            "awb": awb,
            "status": ship["status"],
            "next_attempt": ship["next_attempt"],
            "opted_out": True,
        }
        if key:
            self._idem[key] = answer
        if self.after_apply:
            self.after_apply(awb)
        return Response(200, {}, answer)

    def _reattempt(self, awb: str, req: Request) -> Response:
        body = req.json or {}
        key = req.headers.get("Idempotency-Key")
        if key and key in self._idem:
            return Response(200, {}, self._idem[key])  # replay: the first answer, nothing written
        if self.shipments[awb]["opted_out"]:
            return _err(409, "OPTED_OUT", "Customer opted out of messages")
        day = date.fromisoformat(body["date"])
        if not (self.today <= day <= self.today + timedelta(days=3)) or day.weekday() == 6:
            lo, hi = self.today, self.today + timedelta(days=3)
            return _err(422, "BAD_DATE", f"date must be between {lo} and {hi}")
        if body.get("slot") not in ("morning", "afternoon", "evening"):
            return _err(422, "BAD_SLOT", "slot must be morning, afternoon or evening")
        if self.on_request:
            self.on_request(req)
        ship = self.shipments[awb]
        self._n += 1
        ship["next_attempt"] = {"date": body["date"], "slot": body["slot"]}
        ship["status"] = "REATTEMPT_SCHEDULED"
        detail = f"{body['date']} {body['slot']}: {body.get('note', '')}"
        ship["timeline"].append({"at": f"t{self._n}", "event": "REATTEMPT_SCHEDULED", "detail": detail})
        answer = {"awb": awb, "status": "REATTEMPT_SCHEDULED", "next_attempt": ship["next_attempt"]}
        if key:
            self._idem[key] = answer
        if self.after_apply:
            self.after_apply(awb)
        return Response(200, {}, answer)
