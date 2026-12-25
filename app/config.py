"""Settings from the environment. Nothing secret has a default; keys live in .env, never in code."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from app.agent.rules import Cutoffs


@dataclass(frozen=True)
class Settings:
    eval_hooks_enabled: bool = False
    tms_base_url: str = "https://d2fx6o52qv8n2b.cloudfront.net"
    # HMAC key for phone hashes. Empty means a random per-process key: opt-outs then only
    # hold until a restart, so set it in any real deployment.
    phone_hash_key: str = ""
    db_path: str = ":memory:"
    console_token: str = field(default="", repr=False)  # empty: the desk console is switched off
    raw_retention_days: int = 30  # to agree with Dellivery
    recover_interval_seconds: float = 60.0  # how often unsettled TMS writes are retried; 0 turns it off
    # the intent classifier: provider "none" (rules only) or "gemini"
    llm_provider: str = "none"
    llm_model: str = "gemini-3.5-flash-lite"
    gemini_api_key: str = field(default="", repr=False)  # from the environment only; never logged or shown
    llm_timeout_seconds: float = 8.0  # one budget for the call AND its single 503 retry, in total
    llm_min_confidence: float = 0.6
    saving_per_rescue_min: int = (
        150  # rupees a rescued delivery saves: an estimate, to replace with the real one
    )
    saving_per_rescue_max: int = 200
    cost_target_per_rescue: float = 10.0  # rupees of running cost per rescue we aim to stay under
    poller_enabled: bool = (
        False  # POLLER_ENABLED: start each open NDR once, with the TMS key from the environment
    )
    tms_api_key: str = field(default="", repr=False)  # TMS_API_KEY: used by the poller only; never logged
    poller_interval_seconds: float = 300.0
    poller_max_per_run: int = 20  # cases started in one run; the rest wait for the next
    reminder_interval_seconds: float = 60.0  # how often the reminder pass runs (0 = off)
    reminder_after_minutes: int = 30  # silence before the one reminder
    reminder_desk_after_minutes: int = 30  # silence after the reminder before the desk is told
    reminder_quiet_start: str = "21:00"  # IST: no reminder to a customer from here...
    reminder_quiet_end: str = "09:00"  # ...until here
    eval_history_path: str = (
        ""  # EVAL_HISTORY_PATH: where the console reads test scores (default: evals/history.jsonl)
    )
    free_replies: bool = (
        False  # FREE_REPLIES: the model may write a whole reply (off: only a warm line + fixed question)
    )
    twilio_account_sid: str = field(default="", repr=False)  # WhatsApp sandbox adapter: environment only
    twilio_auth_token: str = field(default="", repr=False)
    twilio_whatsapp_from: str = field(
        default="", repr=False
    )  # e.g. whatsapp:+14155238886 (the sandbox number)
    twilio_voice_from: str = field(default="", repr=False)  # TWILIO_VOICE_FROM: the number calls come from
    calls_enabled: bool = False  # CALLS_ENABLED: the phone step. Off by default
    calls_allowed_numbers: str = field(
        default="", repr=False
    )  # CALLS_ALLOWED_NUMBERS: comma list; only these
    public_base_url: str = (
        ""  # PUBLIC_BASE_URL: this service's public https address (Twilio signs requests to it)
    )
    calls_trial_mode: bool = (
        False  # CALLS_TRIAL_MODE: accept an unsigned voice request that carries the call's own secret
    )
    demo_call_number: str = field(
        default="", repr=False
    )  # DEMO_CALL_NUMBER: where the console's demo button rings
    calls_gemini_seconds: float = 3.0  # on a call the model gets this long, then the keys are offered
    calls_quiet_start: str = "21:00"  # IST: no call from this time...
    calls_quiet_end: str = "09:00"  # ...until this time
    calls_machine_detection: bool = True  # ask Twilio to tell a person from a voicemail
    whatsapp_status_callback: bool = False  # WHATSAPP_STATUS_CALLBACK: ask Twilio to report failed deliveries
    twilio_webhook_url: str = ""  # the exact URL set in the Twilio console: part of what its signature covers
    llm_stop_confidence: float = 0.85  # the model's opt_out at or above this is a real STOP
    llm_breaker_after: int = 3  # consecutive failures before the model is skipped for a while
    llm_thinking_level: str | None = None  # opt-in, Gemini 3.x: minimal, low, medium or high
    llm_thinking_budget: int | None = (
        None  # opt-in: 0 asks Gemini to skip "thinking" (faster); unset = default
    )
    # Cost is logged at LIST price even on the free tier, so cost per rescued shipment is meaningful.
    # Gemini 3.5 Flash-Lite as reported: $0.30 in and $2.50 out per million tokens (confirm on Google's page).
    llm_price_in_usd_per_m: float = 0.30
    llm_price_out_usd_per_m: float = 2.50
    usd_to_inr: float = 88.0  # an assumption, not a live rate
    llm_max_rpm: int = 0  # calls per minute we allow ourselves; 0 = no local limit
    # Latest IST time a same-day slot can still be booked. UNCONFIRMED with Dellivery (docs/decisions.md D17).
    slot_cutoff_morning: str = "08:00"
    slot_cutoff_afternoon: str = "11:00"
    slot_cutoff_evening: str = "15:00"

    def voice_ready(self) -> bool:
        """The phone step runs only when it is switched on and every part of it is set."""
        return bool(
            self.calls_enabled
            and self.twilio_account_sid
            and self.twilio_auth_token
            and self.twilio_voice_from
            and self.public_base_url.startswith("https://")
            and self.allowed_call_numbers()
        )

    def demo_call_ready(self) -> bool:
        """The demo button needs the phone step on, a demo number, and that number on the allowed list."""
        digits = "".join(c for c in self.demo_call_number if c.isdigit())[-10:]
        return bool(self.voice_ready() and len(digits) == 10 and digits in self.allowed_call_numbers())

    def allowed_call_numbers(self) -> frozenset[str]:
        """The last 10 digits of each allowed number (a +91 and a plain 10-digit form are the same number)."""
        out = set()
        for raw in self.calls_allowed_numbers.split(","):
            digits = "".join(c for c in raw if c.isdigit())
            if len(digits) >= 10:
                out.add(digits[-10:])
        return frozenset(out)

    @property
    def whatsapp_enabled(self) -> bool:
        """Off unless all four are set: a signature needs the token and the URL."""
        return all(
            (
                self.twilio_account_sid,
                self.twilio_auth_token,
                self.twilio_whatsapp_from,
                self.twilio_webhook_url,
            )
        )

    def cutoffs(self) -> Cutoffs:
        return Cutoffs.parse(self.slot_cutoff_morning, self.slot_cutoff_afternoon, self.slot_cutoff_evening)

    @classmethod
    def from_env(cls) -> Settings:
        e = os.environ
        return cls(
            eval_hooks_enabled=e.get("EVAL_HOOKS_ENABLED", "false").lower() in ("1", "true", "yes"),
            tms_base_url=e.get("TMS_BASE_URL", cls.tms_base_url),
            phone_hash_key=e.get("PHONE_HASH_KEY", ""),
            db_path=e.get("DB_PATH", ":memory:"),
            console_token=e.get("CONSOLE_TOKEN", ""),
            raw_retention_days=int(e.get("RAW_TEXT_RETENTION_DAYS", "30")),
            recover_interval_seconds=float(e.get("RECOVER_INTERVAL_SECONDS", "60")),
            llm_provider=e.get("LLM_PROVIDER", "none").lower(),
            llm_model=e.get("LLM_MODEL", cls.llm_model),
            gemini_api_key=e.get("GEMINI_API_KEY", ""),
            llm_timeout_seconds=float(e.get("LLM_TIMEOUT_SECONDS", "8")),
            llm_min_confidence=float(e.get("LLM_MIN_CONFIDENCE", "0.6")),
            saving_per_rescue_min=int(e.get("SAVING_PER_RESCUE_MIN", "150")),
            saving_per_rescue_max=int(e.get("SAVING_PER_RESCUE_MAX", "200")),
            cost_target_per_rescue=float(e.get("COST_TARGET_PER_RESCUE", "10")),
            poller_enabled=e.get("POLLER_ENABLED", "false").strip().lower() in ("1", "true", "yes", "on"),
            tms_api_key=e.get("TMS_API_KEY", ""),
            poller_interval_seconds=float(e.get("POLLER_INTERVAL_SECONDS", "300")),
            poller_max_per_run=int(e.get("POLLER_MAX_PER_RUN", "20")),
            reminder_interval_seconds=float(e.get("REMINDER_INTERVAL_SECONDS", "60")),
            reminder_after_minutes=int(e.get("REMINDER_AFTER_MINUTES", "30")),
            reminder_desk_after_minutes=int(e.get("REMINDER_DESK_AFTER_MINUTES", "30")),
            reminder_quiet_start=e.get("REMINDER_QUIET_START", "21:00"),
            reminder_quiet_end=e.get("REMINDER_QUIET_END", "09:00"),
            eval_history_path=e.get("EVAL_HISTORY_PATH", ""),
            free_replies=e.get("FREE_REPLIES", "false").strip().lower() in ("1", "true", "yes", "on"),
            twilio_account_sid=e.get("TWILIO_ACCOUNT_SID", ""),
            twilio_auth_token=e.get("TWILIO_AUTH_TOKEN", ""),
            twilio_whatsapp_from=e.get("TWILIO_WHATSAPP_FROM", ""),
            twilio_webhook_url=e.get("TWILIO_WEBHOOK_URL", ""),
            twilio_voice_from=e.get("TWILIO_VOICE_FROM", ""),
            calls_enabled=e.get("CALLS_ENABLED", "false").strip().lower() in ("1", "true", "yes", "on"),
            calls_allowed_numbers=e.get("CALLS_ALLOWED_NUMBERS", ""),
            public_base_url=e.get("PUBLIC_BASE_URL", "").strip().rstrip("/"),
            calls_gemini_seconds=float(e.get("CALLS_GEMINI_SECONDS", "3")),
            calls_trial_mode=e.get("CALLS_TRIAL_MODE", "false").strip().lower() in ("1", "true", "yes", "on"),
            demo_call_number=e.get("DEMO_CALL_NUMBER", ""),
            calls_quiet_start=e.get("CALLS_QUIET_START", "21:00"),
            calls_quiet_end=e.get("CALLS_QUIET_END", "09:00"),
            calls_machine_detection=e.get("CALLS_MACHINE_DETECTION", "true").strip().lower()
            in ("1", "true", "yes", "on"),
            whatsapp_status_callback=e.get("WHATSAPP_STATUS_CALLBACK", "false").strip().lower()
            in ("1", "true", "yes", "on"),
            llm_stop_confidence=float(e.get("LLM_STOP_CONFIDENCE", "0.85")),
            llm_breaker_after=int(e.get("LLM_BREAKER_AFTER", "3")),
            llm_thinking_level=(e.get("LLM_THINKING_LEVEL") or "").lower() or None,
            llm_thinking_budget=int(e["LLM_THINKING_BUDGET"]) if e.get("LLM_THINKING_BUDGET") else None,
            llm_price_in_usd_per_m=float(e.get("LLM_PRICE_IN_USD_PER_M", "0.30")),
            llm_price_out_usd_per_m=float(e.get("LLM_PRICE_OUT_USD_PER_M", "2.50")),
            usd_to_inr=float(e.get("USD_TO_INR", "88")),
            llm_max_rpm=int(e.get("LLM_MAX_RPM", "0")),
            slot_cutoff_morning=e.get("SLOT_CUTOFF_MORNING", cls.slot_cutoff_morning),
            slot_cutoff_afternoon=e.get("SLOT_CUTOFF_AFTERNOON", cls.slot_cutoff_afternoon),
            slot_cutoff_evening=e.get("SLOT_CUTOFF_EVENING", cls.slot_cutoff_evening),
        )
