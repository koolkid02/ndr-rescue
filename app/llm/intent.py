"""The intent classifier interface. A model reads one cleared message and names what the customer wants.

It never acts: the answer is one value from a closed list, validated by code, and code does the rest.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from app.llm.context import CaseSummary
from app.privacy.safe_text import SafeText

Intent = Literal[
    "opt_out", "reschedule", "address", "payment", "refusal", "never_ordered",
    "abuse", "complaint", "off_topic", "confirm_yes", "confirm_no", "other",
    "dispute", "ask_address", "ask_when_came", "ask_why_failed", "ask_who_refused", "ask_what_ordered",
    "ask_how_much", "ask_where_is", "ask_when_arrive", "ask_courier", "ask_driver",
]  # fmt: skip
INTENTS: tuple[str, ...] = (
    "opt_out", "reschedule", "address", "payment", "refusal", "never_ordered",
    "abuse", "complaint", "off_topic", "confirm_yes", "confirm_no", "other",
    "dispute", "ask_address", "ask_when_came", "ask_why_failed", "ask_who_refused", "ask_what_ordered",
    "ask_how_much", "ask_where_is", "ask_when_arrive", "ask_courier", "ask_driver",
)  # fmt: skip
Status = Literal["ok", "timeout", "error", "invalid", "low_confidence", "circuit_open", "skipped"]


@dataclass(frozen=True)
class IntentRequest:
    """Only allowed things: cleared text, the language, the stage and the NDR reason. No names, phones,
    addresses or courier remark; and no request at all in an address case (see app.privacy.model_gate)."""

    text: SafeText
    language: str
    stage: str
    reason_code: str
    case: CaseSummary | None = None  # code-written summary and history tags; never customer text


@dataclass(frozen=True)
class IntentResult:
    """What came back and what it cost. It never carries the customer's text."""

    intent: str | None  # None unless status is "ok"
    confidence: float = 0.0
    status: Status = "ok"
    latency_ms: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_paise: float = 0.0
    model: str = ""
    http_status: int = 0  # the HTTP code when the provider answered, else 0
    detail: str = (
        ""  # the provider's error type (e.g. RESOURCE_EXHAUSTED) or the exception class: never message text
    )
    retry_after: float = 0.0  # seconds the provider asked us to wait, if it said so
    text: str | None = None  # the model's reply text: untrusted until app.agent.reply_policy clears it
    chat: bool = False  # the message needs a conversational answer (greeting, doubt, complaint, question)
    prompt_version: str = ""  # which system prompt wrote this call (a short hash), saved with every call
    low_intent: str | None = None  # the intent the model named below the confidence floor (never acted on)


class IntentClassifier(Protocol):
    def classify(self, req: IntentRequest) -> IntentResult: ...
