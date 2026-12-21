"""The web app. Run it with:  uv run --env-file .env uvicorn app.main:app"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime

from fastapi import FastAPI

from app.agent.service import ConversationService
from app.chat import eval_hooks
from app.config import Settings
from app.db.migrate import apply_migrations, connect
from app.tms.models import Transport
from app.tms.transport import UrllibTransport


def create_app(
    settings: Settings | None = None,
    *,
    transport_factory: Callable[[], Transport] | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    sleep: Callable[[float], None] = time.sleep,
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
    )
    app = FastAPI(title="NDR rescue", version="0.1.0")
    app.state.conn = conn  # for tests and the console; not exposed over HTTP
    app.state.service = service

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    eval_hooks.install(app, settings, service)
    return app


def app_factory() -> FastAPI:  # for `uvicorn --factory app.main:app_factory`
    return create_app()
