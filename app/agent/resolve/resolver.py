"""One call that resolves everything from the customer's raw text, locally, with no model.

`Resolution.safe` is what may enter graph state. `Resolution.address` is PII: code persists it
behind an address id and never returns it into state or logs (its repr hides the values).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal

import regex

from app.agent.ports import PincodeChecker, PincodeStatus
from app.agent.resolve.address import AddressParts, extract_address
from app.agent.resolve.claims import Claim, detect_claim, detect_concession, detect_refund_ask
from app.agent.resolve.clock import Hint as ClockHint
from app.agent.resolve.clock import resolve_clock
from app.agent.resolve.dates import DateResolution, resolve_date
from app.agent.resolve.intent import detect_confirmation, detect_opt_out
from app.agent.resolve.payment import Payment, detect_payment, without_money_dates
from app.agent.resolve.questions import InfoQ, detect_dispute, detect_info_question, detect_person_request
from app.agent.resolve.slots import resolve_slot
from app.agent.resolve.smalltalk import Smalltalk, detect_smalltalk
from app.agent.resolve.types import Confirmation, OptOut, Slot, Unknown
from app.agent.resolve.typos import fix_typos

PincodeState = Literal[
    "missing", "ambiguous", "invalid_format", "valid_format", "serviceable", "not_serviceable", "unknown"
]


@dataclass(frozen=True)
class ResolveDecision:
    """Which rule decided which field, and how. Never a value, so it is safe to log."""

    field: str
    rule_id: str
    outcome: str  # "ok", or the reason the answer is unknown


@dataclass(frozen=True)
class SafeFields:
    date: date | Unknown
    slot: Slot | Unknown
    opt_out: OptOut
    confirmation: Confirmation
    pincode: PincodeState
    has_house_number: bool
    has_landmark: bool
    has_city: bool
    payment: Payment = "none"
    refund_ask: bool = False  # the concession is "money back": declined, and a return is not offered for it
    concession: bool = (
        False  # asked for a refund, discount or free delivery: we say we cannot, then ask again
    )
    claim_hint: Claim = "none"  # refusal, never_ordered or abuse, from the rules alone
    smalltalk: Smalltalk = "none"  # hello, who, bot, scam: a fixed reply, no model
    info_q: InfoQ = (
        "none"  # a question about the order (address, courier, amount ...): answered by code from the order
    )
    wants_person: bool = False  # "talk to a person": a handoff, never a guess
    dispute: bool = False  # "I was home", "nobody came", "I never refused": the customer disputes the attempt
    time_hint: ClockHint = "none"  # mapped (slot came from a clock time), night, ask (am/pm unclear)


@dataclass(frozen=True)
class Resolution:
    safe: SafeFields
    address: AddressParts  # PII
    decisions: tuple[ResolveDecision, ...]


_WH = regex.compile(
    r"(?<![\w])(?:what|who|when|where|why|how|which|kaun|kya|kab|kahan|kyun|kaise|kitna"
    r"|कौन|क्या|कब|कहाँ|क्यों|कैसे|कितना|யார்|என்ன|எப்போது|எங்கே|ஏன்|எப்படி|ఎవరు|ఏమిటి|ఎప్పుడు|ಯಾರು|ಏನು|ಯಾವಾಗ)(?![\w])",
    regex.I,
)
_DELIVERY_CUE = regex.compile(
    r"(?<![\w])(?:deliver\w*|send|come|bring|ship\w*|parcel|package|bhej\w*|aa(?:o|na|ye\w*|jao|jaiye|iye)?|dena"
    r"|भेज\w*|आ(?:ओ|ना|ये\w*|जाओ|इए)?|डिलीवर\w*|देना|ஆர்டர்|டெலிவரி|வாருங்கள்|அனுப்ப\w*)(?![\w])",
    regex.I,
)


def _chatter(text: str, slot_known: bool, d: DateResolution) -> bool:
    """ "What is the cricket score today?" is not a delivery date: a question with a relative day word,
    no slot and nothing about delivering. (Weekdays and written dates are never second-guessed.)"""
    question = "?" in text or bool(_WH.search(text))
    return (
        d.rule_id == "DATE-REL-01" and not slot_known and len(text.split()) >= 3
        and question and not _DELIVERY_CUE.search(text)
    )  # fmt: skip


def resolve(text: str, today: date, pincodes: PincodeChecker | None = None) -> Resolution:
    when = fix_typos(
        text
    )  # "tday evng": dates, slots and clock times are read from the spelled-properly copy
    d = resolve_date(without_money_dates(when)[0], today)  # a day tied to money is not a delivery day
    s = resolve_slot(when)
    if not isinstance(d.value, str) and _chatter(when, s.value != "unknown", d):
        d = DateResolution("unknown", "DATE-CHATTER-01", "off_topic_question")
    word = s.value if s.value != "unknown" else ("night" if s.reason == "slot_not_offered" else None)
    clock = resolve_clock(when, word)
    slot_value = s.value
    if clock.hint == "mapped" and s.value == "unknown":
        slot_value = clock.slot  # type: ignore[assignment]
    elif clock.hint == "ask":
        slot_value = "unknown"
    time_hint: ClockHint = clock.hint if clock.hint != "mapped" or word is None else "none"
    opt, opt_rule = detect_opt_out(text)
    conf, conf_rule = detect_confirmation(text)
    pay, pay_rule = detect_payment(text)
    claim, claim_rule = detect_claim(text)
    talk, talk_rule = detect_smalltalk(text)
    info, info_rule = detect_info_question(text)
    addr = extract_address(text)

    pin: PincodeState
    if addr.pincode_format in ("none", "invalid_format", "ambiguous"):
        pin = "missing" if addr.pincode_format == "none" else addr.pincode_format
    elif pincodes is None:
        pin = "valid_format"
    else:
        try:
            status = pincodes.check(addr.parts.pincode or "")
        except Exception:
            status = PincodeStatus.UNKNOWN  # an unreachable TMS is "unknown", not a no
        pin = status.value

    decisions = [
        ResolveDecision("date", d.rule_id, d.reason),
        ResolveDecision("slot", s.rule_id, s.reason),
        ResolveDecision("clock", clock.rule_id, clock.hint),
        ResolveDecision("opt_out", opt_rule, opt),
        ResolveDecision("confirmation", conf_rule, conf),
        ResolveDecision("payment", pay_rule, pay),
        ResolveDecision("claim", claim_rule, claim),
        ResolveDecision("smalltalk", talk_rule, talk),
        ResolveDecision("info_q", info_rule, info),
        ResolveDecision("pincode", "ADDR-PIN-STATUS-01", pin),
        *(ResolveDecision("address", r, "ok") for r in addr.rule_ids),
    ]
    return Resolution(
        SafeFields(
            date=d.value,
            slot=slot_value,
            opt_out=opt,
            confirmation=conf,
            pincode=pin,
            has_house_number=addr.has_house_number,
            has_landmark=addr.parts.landmark is not None,
            has_city=addr.parts.city is not None,
            payment=pay,
            claim_hint=claim,
            concession=detect_concession(text),
            refund_ask=detect_refund_ask(text),
            time_hint=time_hint,
            smalltalk=talk,
            info_q=info,
            dispute=detect_dispute(text),
            wants_person=detect_person_request(text),
        ),
        addr.parts,
        tuple(decisions),
    )
