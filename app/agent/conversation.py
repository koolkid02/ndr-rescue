"""One conversation's memory: what has been agreed so far. Safe fields only, plus the live TMS handles.

The TMS key lives here in memory and nowhere else: it is never stored, logged or shown in a repr.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from app.agent.address_flow import DEFAULT_NEEDS
from app.agent.decide import Booked, Context
from app.privacy.scripts import Lang
from app.tms.address_writes import AddressWriter
from app.tms.client import TmsClient
from app.tms.payment_writes import PaymentWriter
from app.tms.rto_writes import RtoWriter
from app.tms.writes import OptOutWriter, RescheduleWriter

Stage = str  # asking, confirming, writing, booked, handoff, opted_out


@dataclass
class Conversation:
    id: str
    case_id: str
    ndr_id: str
    awb: str
    brand: str
    item: str
    reason_code: str
    phone_hash: str = field(repr=False)
    api_key: str = field(repr=False)
    client: TmsClient = field(repr=False)
    writer: RescheduleWriter = field(repr=False)
    optout: OptOutWriter = field(repr=False)
    addr_writer: AddressWriter = field(repr=False)
    rto_writer: RtoWriter = field(repr=False)
    pay_writer: PaymentWriter = field(repr=False)
    language: Lang | None = None  # None until known: the first message goes out bilingual
    stage: Stage = "asking"
    proposal: Booked | None = None
    pending: Booked | None = None  # a write that was sent but not yet confirmed
    partial_day: date | None = None
    partial_slot: str | None = None
    booked: Booked | None = None
    changes_used: int = 0
    unclear: int = 0
    amount: int = 0
    # the address sub-flow: confirm_file -> collect -> confirm_new -> writing -> done (none when not in it)
    addr_stage: str = "none"
    address_ok: bool = True  # False on an ADDRESS_ISSUE case until the address is confirmed or corrected
    needs: frozenset[str] = field(default_factory=lambda: frozenset(DEFAULT_NEEDS))
    bad_pincodes: int = 0
    addr_changes: int = 0
    rto_stage: str = "none"  # none, confirm (asked "shall I arrange the return?"), writing
    rto_reason: str = "customer_refused"
    pay_stage: str = "none"  # none, offer, confirm, writing
    prepaid_done: bool = False
    reworded: bool = False  # the last reply was the shorter "again" wording
    repeats: int = 0  # how many times in a row the same question has just been sent again
    last_sig: tuple[str, tuple[tuple[str, str], ...]] | None = None
    last_key: str | None = None  # the last reply key sent: the same question twice in a row is reworded
    turns: list[tuple[str, str, str]] = field(
        default_factory=list
    )  # (kind, date, slot) per customer turn: tags, never text
    pending_key: str | None = None  # the question still waiting for an answer: a model-written reply keeps it
    free_streak: int = 0  # model-written (FREE) replies in a row; two, and the fixed question comes back
    reminders: bool = False  # polled and WhatsApp cases get one reminder; eval-hook cases never do
    pin_unverified: bool = False  # a typed pincode the TMS could not check yet: kept, and checked again
    addr_check: bool = False  # we showed the address (city and pincode) and asked if it is right
    disputed: bool = False  # the customer has said the recorded attempt did not happen that way
    last_base: list[str] = field(default_factory=list)  # what the previous turn said, before any rewording
    dup_streak: int = 0  # turns in a row the same sentence was about to be sent again
    last_help: bool = False  # the last thing we said was what we can help with
    awaiting_city: bool = False  # we just asked for the city: a short plain reply is that city

    def context(
        self, today: date, slots_left: tuple[str, ...] = ("morning", "afternoon", "evening")
    ) -> Context:
        return Context(
            reason_code=self.reason_code,
            stage=self.stage,  # type: ignore[arg-type]
            today=today,
            proposal=self.proposal,
            partial_day=self.partial_day,
            partial_slot=self.partial_slot,
            booked=self.booked,
            changes_used=self.changes_used,
            unclear=self.unclear,
            addr_stage=self.addr_stage,
            address_ok=self.address_ok,
            bad_pincodes=self.bad_pincodes,
            addr_changes=self.addr_changes,
            rto_stage=self.rto_stage,
            pay_stage=self.pay_stage,
            prepaid_done=self.prepaid_done,
            last_key=self.last_key,
            reworded=self.reworded,
            slots_left=slots_left,
        )
