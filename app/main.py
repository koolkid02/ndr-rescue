"""The web app. Run it with:  uv run --env-file .env uvicorn app.main:app"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI

from app.agent.service import ConversationService
from app.chat import eval_hooks, whatsapp
from app.chat import web as web_chat
from app.config import Settings
from app.console import router as console
from app.db.migrate import apply_migrations, connect
from app.llm.gemini import GeminiClassifier
from app.llm.guarded import GuardedClassifier
from app.llm.intent import IntentClassifier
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


def create_app(
    settings: Settings | None = None,
    *,
    transport_factory: Callable[[], Transport] | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    sleep: Callable[[float], None] = time.sleep,
    classifier: IntentClassifier | None = None,
    whatsapp_sender: whatsapp.Sender | None = None,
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
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        loop = (
            RecoveryLoop(service.recover, settings.recover_interval_seconds)
            if settings.recover_interval_seconds > 0
            else None
        )
        if loop:
            loop.start()
        try:
            yield
        finally:
            if loop:
                loop.stop()

    app = FastAPI(title="NDR rescue", version="0.1.0", lifespan=lifespan)
    app.state.conn = conn  # for tests and the console; not exposed over HTTP
    app.state.service = service

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    eval_hooks.install(app, settings, service)
    console.install(app, settings, service)
    web_chat.install(app, service)
    whatsapp.install(app, settings, service, whatsapp_sender)
    return app


def app_factory() -> FastAPI:  # for `uvicorn --factory app.main:app_factory`
    return create_app()
