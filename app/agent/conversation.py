"""One conversation's memory: what has been agreed so far. Safe fields only, plus the live TMS handles.

The TMS key lives here in memory and nowhere else: it is never stored, logged or shown in a repr.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from app.agent.decide import Booked, Context
from app.privacy.scripts import Lang
from app.tms.client import TmsClient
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

    def context(self, today: date) -> Context:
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
        )
