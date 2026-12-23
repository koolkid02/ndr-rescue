# ruff: noqa: E501
"""A small in-memory TMS for the console's demo button. It speaks the same shapes as the sandbox so the real
client, writers and agent run unchanged, but nothing here leaves the process and nothing is real: every shipment is
a clearly labelled sample (AWB starts with "DEMO", the brand says "(DEMO)")."""

from __future__ import annotations

import threading
import urllib.parse
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from app.tms.models import Request, Response

DEMO_KEY = "demo-sandbox-key"  # not a secret: it only opens this in-memory sample TMS
DEMO_PREFIX = "DEMO"
DEMO_BRAND = "Sample Store (DEMO)"
SERVICEABLE = {"560038", "400013", "400021", "110016", "226010", "641012", "600020", "411038"}

_SAMPLES: list[dict[str, Any]] = [
    {"reason": "CUSTOMER_NOT_REACHABLE", "lang": "hinglish", "item": "Kurta", "remark": "Phone switched off"},
    {"reason": "COD_NOT_READY", "lang": "en", "item": "Table lamp", "remark": "Customer did not have cash"},
    {"reason": "CUSTOMER_REFUSED", "lang": "en", "item": "Headphones", "remark": "Refused at the door"},
    {"reason": "ADDRESS_ISSUE", "lang": "hi", "item": "Saree", "remark": "Address incomplete, house number missing"},
    {"reason": "FUTURE_DELIVERY_REQUESTED", "lang": "ta", "item": "Backpack", "remark": "Customer asked for later"},
]  # fmt: skip


def _err(status: int, code: str, message: str = "") -> Response:
    return Response(status, {}, {"error": {"code": code, "message": message or code}})


class DemoTms:
    def __init__(self, today: Callable[[], date]) -> None:
        self._today = today
        self._lock = threading.Lock()
        self.shipments: dict[str, dict[str, Any]] = {}
        self.ndrs: list[dict[str, Any]] = []
        self._idem: dict[str, dict[str, Any]] = {}
        self._n = 0
        self._batches = 0

    def count(self) -> int:
        with self._lock:
            return len(self.ndrs)

    def seed(self, kinds: list[int] | None = None) -> list[str]:
        """Add one sample of each kind (or of the kinds asked for) and return their AWBs."""
        with self._lock:
            self._batches += 1
            awbs = []
            for i, s in (
                (k + 1, _SAMPLES[k]) for k in (kinds if kinds is not None else range(len(_SAMPLES)))
            ):
                awb = f"{DEMO_PREFIX}{self._batches:03d}{i:02d}"
                addr = {"line1": "12, Demo Lane", "landmark": None, "city": "Mumbai", "pincode": "400013"}
                self.shipments[awb] = {
                    "awb": awb, "brand": DEMO_BRAND, "status": "NDR", "payment_mode": "COD", "cod_amount": 399,
                    "address": dict(addr), "next_attempt": None, "opted_out": False,
                    "timeline": [{"at": "t0", "event": "DELIVERY_FAILED", "detail": s["reason"]}],
                }  # fmt: skip
                self.ndrs.append({
                    "ndr_id": f"{DEMO_PREFIX}-NDR-{self._batches:03d}{i:02d}", "awb": awb, "brand": DEMO_BRAND,
                    "reason_code": s["reason"], "courier_remark": s["remark"], "attempt_no": 1,
                    "attempted_at": "2026-12-20T10:00:00Z", "payment_mode": "COD", "cod_amount": 399,
                    "customer": {"name": f"Demo Customer {i}", "phone": f"000000000{i}", "preferred_language": s["lang"]},
                    "address": addr, "items": [{"sku": f"DEMO-{i}", "name": s["item"], "qty": 1}],
                })  # fmt: skip
                awbs.append(awb)
            return awbs

    def __call__(self, req: Request) -> Response:
        path, _, query = req.path.partition("?")
        parts = path.strip("/").split("/")
        with self._lock:
            return self._handle(req, parts, query)

    def _handle(self, req: Request, parts: list[str], query: str) -> Response:
        if req.headers.get("Authorization") != f"Bearer {DEMO_KEY}":
            return _err(401, "UNAUTHORIZED", "Missing or invalid API key")
        if parts[:2] == ["v1", "pincodes"]:
            pin = parts[-1]
            valid = len(pin) == 6 and pin.isdigit()
            return Response(
                200, {}, {"pincode": pin, "valid": valid, "serviceable": valid and pin in SERVICEABLE}
            )
        if parts[:2] == ["v1", "ndr"]:
            q = dict(urllib.parse.parse_qsl(query))
            rows = [r for r in self.ndrs if "awb" not in q or r["awb"] == q["awb"]]
            return Response(
                200, {}, {"data": rows, "page": 1, "per_page": 50, "total": len(rows), "next_page": None}
            )
        awb = parts[2] if len(parts) > 2 else ""
        ship = self.shipments.get(awb)
        if ship is None:
            return _err(404, "NOT_FOUND", "No such shipment")
        if req.method == "GET":
            return Response(200, {}, ship)
        key = req.headers.get("Idempotency-Key")
        if key and key in self._idem:
            return Response(200, {}, self._idem[key])
        body = req.json or {}
        self._n += 1
        action = parts[-1]
        if action == "reattempt":
            day = date.fromisoformat(body["date"])
            today = self._today()
            if not (today <= day <= today + timedelta(days=3)) or day.weekday() == 6:
                return _err(422, "BAD_DATE", "date must be within 3 days, never a Sunday")
            if body.get("slot") not in ("morning", "afternoon", "evening"):
                return _err(422, "BAD_SLOT", "slot must be morning, afternoon or evening")
            ship["next_attempt"] = {"date": body["date"], "slot": body["slot"]}
            ship["status"] = "REATTEMPT_SCHEDULED"
            event, detail = "REATTEMPT_SCHEDULED", f"{body['date']} {body['slot']}"
        elif action == "address":
            pin = str(body.get("pincode", ""))
            if not body.get("line1"):
                return _err(422, "BAD_ADDRESS", "line1 is required")
            if not (len(pin) == 6 and pin.isdigit()):
                return _err(422, "BAD_PINCODE", "pincode must be 6 digits")
            if pin not in SERVICEABLE:
                return _err(422, "NOT_SERVICEABLE", "We do not deliver to this pincode")
            ship["address"] = {k: body.get(k) for k in ("line1", "landmark", "city", "pincode")}
            event, detail = "ADDRESS_UPDATED", pin
        elif action == "rto":
            ship["status"] = "RTO_CONFIRMED"
            event, detail = "RTO_CONFIRMED", str(body.get("reason", ""))
        elif action == "payment-mode":
            ship["payment_mode"] = "PREPAID_PENDING"
            event, detail = "PAYMENT_MODE_CHANGED", "PREPAID_PENDING"
        elif action == "opt-out":
            ship["opted_out"] = True
            event, detail = "CUSTOMER_OPTED_OUT", ""
        else:
            return _err(404, "NOT_FOUND", "No such route")
        ship["timeline"].append({"at": f"t{self._n}", "event": event, "detail": detail})
        answer = {
            k: ship[k] for k in ("awb", "status", "next_attempt", "opted_out", "address", "payment_mode")
        }
        if action == "payment-mode":
            answer["payment_link"] = f"https://demo.invalid/pay/{awb}"
        if key:
            self._idem[key] = answer
        return Response(200, {}, answer)
