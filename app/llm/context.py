"""What the model is told about the case, written by code from resolved fields only.

No earlier customer text goes to the model, masked or not. Each earlier turn becomes a few tags from a
closed list ("[customer: wants tomorrow evening]", "[customer: shared address]"), built from values the
resolver already checked. Only the newest message goes as masked text (see IntentRequest).

An ADDRESS_ISSUE case gets no summary and no history at all: `case_for_model` returns None for it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

MAX_TAGS = 6

# kind -> wording. Closed list: nothing a customer typed can reach a tag.
KINDS = {
    "wants": "wants {when}",
    "yes": "said yes",
    "no": "said no",
    "address": "shared address",
    "address_wrong": "says the address is wrong",
    "payment": "asked about paying online",
    "refusal": "wants to return the order",
    "never_ordered": "says they did not order it",
    "abuse": "was abusive",
    "complaint": "complained",
    "dispute": "says the recorded attempt did not happen that way",
    "concession": "asked for a refund, discount or free delivery",
    "time": "gave a clock time",
    "off_topic": "sent something unrelated",
    "question": "asked a question",
    "other": "sent a message we could not classify",
}
# the question we last asked, by reply key; any other key reads as "none"
QUESTIONS = {
    "ask_when": "which day and slot", "ask_day": "which day", "ask_slot": "which slot",
    "invalid_date": "a day inside the window", "clarify": "which day and slot",
    "ask_ampm": "morning or evening",
    "night_time": "a slot we serve", "none_today": "another day", "slot_passed": "another slot",
    "offer_prepaid": "pay online instead", "propose_prepaid": "pay online instead",
    "confirm": "confirm the booking, yes or no", "confirm_from_time": "confirm the booking, yes or no",
    "ask_address": "the address details", "offer_options": "another day or a return",
    "propose_rto": "arrange a return, yes or no", "bad_pincode": "a pincode",
    "pincode_not_served": "another pincode",
}  # fmt: skip


# the question the opening asks, by NDR reason, until a later reply asks another
OPENING_QUESTION = {
    "CUSTOMER_NOT_REACHABLE": "ask_when", "FUTURE_DELIVERY_REQUESTED": "ask_when",
    "CUSTOMER_REFUSED": "offer_options", "COD_NOT_READY": "offer_prepaid",
}  # fmt: skip


@dataclass(frozen=True)
class CaseSummary:
    """Every field is a code-owned value: a stage name, a reply key, a date, a slot, a language code."""

    stage: str
    last_question: str
    day: str  # ISO date or ""
    slot: str
    booked: str  # "2026-12-22 evening" or "no"
    language: str
    history: tuple[str, ...]  # code-written tags, oldest first, at most MAX_TAGS
    brand: str = ""  # approved facts: the brand and the item name, nothing else about the order
    item: str = ""


def when_word(day: date | None, slot: str, today: date) -> str:
    """ "tomorrow evening", "today", "2026-12-24 morning"."""
    if day is None:
        return slot or "some time"
    gap = (day - today).days
    word = {0: "today", 1: "tomorrow"}.get(gap, day.isoformat())
    return f"{word} {slot}".strip()


def tag(kind: str, day: date | None, slot: str, today: date) -> str:
    text = KINDS[kind]
    if kind == "wants":
        text = text.format(when=when_word(day, slot, today))
    return f"[customer: {text}]"


def tags_for(turns: list[tuple[str, str, str]], today: date) -> tuple[str, ...]:
    """Render stored (kind, date, slot) turns as tags, newest MAX_TAGS only."""
    out: list[str] = []
    for kind, iso, slot in turns[-MAX_TAGS:]:
        if kind in KINDS:
            out.append(tag(kind, date.fromisoformat(iso) if iso else None, slot, today))
    return tuple(out)


def case_for_model(
    *, reason_code: str, stage: str, last_key: str | None, partial_day: date | None, partial_slot: str | None,
    booked: tuple[date, str] | None, language: str | None, turns: list[tuple[str, str, str]], today: date,
    brand: str = "", item: str = "",
) -> CaseSummary | None:  # fmt: skip
    if reason_code == "ADDRESS_ISSUE":
        return None  # no history and no summary: the model sees nothing of an address case
    return CaseSummary(
        stage=stage,
        last_question=QUESTIONS.get(last_key or OPENING_QUESTION.get(reason_code, ""), "none"),
        day=partial_day.isoformat() if partial_day else "",
        slot=partial_slot or "",
        booked=f"{booked[0].isoformat()} {booked[1]}" if booked else "no",
        language=language or "unknown",
        history=tags_for(turns, today),
        brand=brand,
        item=item,
    )
