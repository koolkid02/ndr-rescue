"""The web app. Run it with:  uv run --env-file .env uvicorn app.main:app"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI

from app.agent.rules import parse_clock
from app.agent.service import ConversationService
from app.chat import eval_hooks, voice, whatsapp
from app.chat import web as web_chat
from app.config import Settings
from app.console import router as console
from app.db.migrate import apply_migrations, connect
from app.llm.gemini import GeminiClassifier
from app.llm.guarded import GuardedClassifier
from app.llm.intent import IntentClassifier
from app.poller import Poller
from app.recovery import RecoveryLoop
from app.tms.models import Transport
from app.tms.transport import UrllibTransport


def build_classifier(settings: Settings) -> IntentClassifier | None:
    """The configured classifier, or None (rules only). A missing key is a startup error, not a silent skip."""  # noqa: E501
    if settings.llm_provider == "none":
        return None
    if settings.llm_provider != "gemini":
        raise ValueError(f"unknown LLM_PROVIDER {settings.llm_provider!r}")
    if not settings.gemini_api_key:
        raise ValueError("LLM_PROVIDER=gemini needs GEMINI_API_KEY in the environment")
    inner = GeminiClassifier(
        settings.gemini_api_key,
        settings.llm_model,
        timeout=settings.llm_timeout_seconds,
        price_in_usd_per_m=settings.llm_price_in_usd_per_m,
        price_out_usd_per_m=settings.llm_price_out_usd_per_m,
        usd_to_inr=settings.usd_to_inr,
        thinking_budget=settings.llm_thinking_budget,
        thinking_level=settings.llm_thinking_level,
    )
    return GuardedClassifier(
        inner,
        min_confidence=settings.llm_min_confidence,
        breaker_after=settings.llm_breaker_after,
        max_per_minute=settings.llm_max_rpm,
    )


def _ignoring_result(fn: Callable[[], object]) -> Callable[[], None]:
    def tick() -> None:
        fn()

    return tick


def create_app(
    settings: Settings | None = None,
    *,
    transport_factory: Callable[[], Transport] | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    sleep: Callable[[float], None] = time.sleep,
    classifier: IntentClassifier | None = None,
    whatsapp_sender: whatsapp.Sender | None = None,
    monotonic: Callable[[], float] = time.monotonic,
    call_placer: voice.CallPlacer | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    conn = connect(settings.db_path, shared=True)
    apply_migrations(conn)
    service = ConversationService(
        settings,
        conn,
        transport_factory=transport_factory or (lambda: UrllibTransport(settings.tms_base_url)),
        clock=clock,
        sleep=sleep,
        classifier=classifier or build_classifier(settings),
        monotonic=monotonic,
    )

    poller: Poller | None = None
    if settings.poller_enabled:
        if not settings.tms_api_key:
            raise ValueError("POLLER_ENABLED=true needs TMS_API_KEY in the environment")
        poller = Poller(service, settings.tms_api_key, max_per_run=settings.poller_max_per_run)
    for clock_setting in (
        settings.reminder_quiet_start,
        settings.reminder_quiet_end,
        settings.calls_quiet_start,
        settings.calls_quiet_end,
    ):
        parse_clock(clock_setting)  # a typo in a time setting stops the start-up, it is not found at night

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        loops = [
            RecoveryLoop(_ignoring_result(tick), every)
            for tick, every in (
                (service.recover, settings.recover_interval_seconds),
                (service.run_reminders, settings.reminder_interval_seconds),
                (poller.run_once if poller else None, settings.poller_interval_seconds),
            )
            if tick is not None and every > 0
        ]
        for loop in loops:
            loop.start()
        try:
            yield
        finally:
            for loop in loops:
                loop.stop()

    app = FastAPI(title="NDR rescue", version="0.1.0", lifespan=lifespan)
    app.state.conn = conn  # for tests and the console; not exposed over HTTP
    app.state.service = service
    app.state.poller = poller

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    eval_hooks.install(app, settings, service)
    console.install(app, settings, service)
    web_chat.install(app, service)
    voice.install(app, settings, service, call_placer)
    whatsapp.install(app, settings, service, whatsapp_sender)
    return app


def app_factory() -> FastAPI:  # for `uvicorn --factory app.main:app_factory`
    return create_app()
