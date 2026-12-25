"""Answers to questions about the order, written by code from what we hold. Never a model, never a guess.

`answer_keys` returns the reply keys (and their fields) that come first in a reply; the usual question (which
day and slot) follows them. A fact we do not hold becomes "I don't have that detail: I can ask a person". The
address is only its city and pincode. A driver's number is never given.
"""

# ruff: noqa: E501
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from app.agent.conversation import Conversation
from app.db import conversations as db
from app.messages.answers import REASON_OTHER, REASON_TEXT
from app.messages.templates import LANGS, fmt_date

IST = ZoneInfo("Asia/Kolkata")
Key = tuple[str, dict[str, str]]


def reason_text(reason_code: str, lang: str) -> str:
    return REASON_TEXT.get(reason_code, {}).get(lang) or REASON_OTHER[lang]


def _when(iso: str) -> str | None:
    try:
        t = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(IST)
    except ValueError:
        return None
    hour = t.hour % 12 or 12
    return f"{fmt_date(t.date())}, about {hour}:{t.minute:02d} {'am' if t.hour < 12 else 'pm'}"


def dispute_key(rt_conn: object, conv: Conversation) -> Key:
    facts = db.order_facts(rt_conn, conv.case_id)  # type: ignore[arg-type]
    lang = conv.language if conv.language in LANGS else "en"
    return "dispute", {"reason": reason_text(facts.reason_code if facts else conv.reason_code, lang)}


def answer_keys(rt_conn: object, conv: Conversation, question: str) -> list[Key]:
    """The answer to one question about the order. Facts come from our own records only."""
    facts = db.order_facts(rt_conn, conv.case_id)  # type: ignore[arg-type]
    lang = conv.language if conv.language in LANGS else "en"
    unknown: Key = ("info_unknown", {})
    if question == "driver":
        return [("info_driver", {})]  # never shared
    if question == "courier":
        return [unknown]  # the order does not carry the courier's name
    if facts is None:
        return [unknown]
    match question:
        case "address":
            where = ", ".join(x for x in (facts.city, facts.pincode) if x)
            return [("info_address", {"where": where})] if where else [unknown]
        case "when_came":
            when = _when(facts.attempted_at)
            return [("info_when_came", {"when": when})] if when else [unknown]
        case "why_failed":
            return [("info_why_failed", {"reason": reason_text(facts.reason_code, lang)})]
        case "who_refused":
            if facts.reason_code == "CUSTOMER_REFUSED":
                return [("info_who_refused", {})]
            return [("info_who_refused_none", {"reason": reason_text(facts.reason_code, lang)})]
        case "what_ordered":
            names = ", ".join(n for n, _ in facts.items)
            return [("info_what_ordered", {"items": names})] if names else [unknown]
        case "how_much":
            if facts.payment_mode.lower() == "prepaid":
                return [("info_how_much_paid", {})]
            return [("info_how_much", {"amount": str(facts.cod_amount)})] if facts.cod_amount else [unknown]
        case "where_is" | "when_arrive":
            if conv.booked is not None:
                return [("info_booked", {"date": fmt_date(conv.booked.day), "slot": conv.booked.slot})]
            return [("info_where_is", {}) if question == "where_is" else ("info_not_booked", {})]
    return [unknown]
