"""The desk console: a JSON API behind a shared token, and one static page.

Switched off (404) unless CONSOLE_TOKEN is set. Shows masked text only; see app.console.queries.
"""

from __future__ import annotations

import secrets
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.agent.service import ConversationNotFound, ConversationService
from app.config import Settings
from app.console import queries

PAGE = Path(__file__).parent / "page.html"
Outcome = Literal["reattempt", "address_update", "prepaid", "rto", "closed_politely", "no_reply"]


class DeskReply(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


class DeskClose(BaseModel):
    outcome: Outcome


def install(app: FastAPI, settings: Settings, service: ConversationService) -> None:
    if not settings.console_token:
        return
    conn = app.state.conn

    def desk_user(
        authorization: Annotated[str, Header()] = "", x_desk_user: Annotated[str, Header()] = "desk"
    ) -> str:
        token = authorization.removeprefix("Bearer ").strip()
        if not secrets.compare_digest(token.encode(), settings.console_token.encode()):
            raise HTTPException(401, "Invalid console token.")
        return x_desk_user.strip()[:40] or "desk"

    router = APIRouter(prefix="/api/console", tags=["console"])

    @router.get("/cases")
    def cases(  # noqa: PLR0913
        _: str = Depends(desk_user), state: str | None = None, reason: str | None = None,
        language: str | None = None,
        outcome: str | None = None, needs_desk: bool = False, q: str | None = None,
        limit: Annotated[int, Query(le=500)] = 100, offset: int = 0,
    ) -> list[dict[str, object]]:  # fmt: skip
        return queries.list_cases(conn, state=state, reason=reason, language=language, outcome=outcome,
                                  needs_desk=needs_desk, q=q, limit=limit, offset=offset)  # fmt: skip

    @router.get("/cases/{case_id}")
    def case(case_id: str, _: str = Depends(desk_user)) -> dict[str, object]:
        summary = queries.case_summary(conn, case_id)
        if summary is None:
            raise HTTPException(404, "No such case.")
        return {"case": summary, "messages": queries.messages(conn, case_id),
                "timeline": queries.timeline(conn, case_id)}  # fmt: skip

    @router.get("/metrics")
    def metrics(_: str = Depends(desk_user)) -> dict[str, object]:
        return queries.metrics(conn)

    @router.post("/cases/{case_id}/takeover")
    def takeover(case_id: str, desk: str = Depends(desk_user)) -> dict[str, str]:
        try:
            if not service.takeover(case_id, desk):
                raise HTTPException(409, "Another desk user already holds this case.")
        except ConversationNotFound:
            raise HTTPException(404, "No such case.") from None
        return {"status": "taken", "by": desk}

    @router.post("/cases/{case_id}/reply")
    def reply(case_id: str, body: DeskReply, desk: str = Depends(desk_user)) -> dict[str, object]:
        try:
            status = service.desk_reply(case_id, body.text, desk)
        except ConversationNotFound:
            raise HTTPException(404, "No such case.") from None
        # no outbound channel is connected yet: the reply is recorded on the case, not pushed to the customer
        return {"status": status, "delivered": False}

    @router.post("/cases/{case_id}/close")
    def close(case_id: str, body: DeskClose, desk: str = Depends(desk_user)) -> dict[str, str]:
        try:
            service.desk_close(case_id, body.outcome, desk)
        except ConversationNotFound:
            raise HTTPException(404, "No such case.") from None
        return {"status": "closed", "outcome": body.outcome}

    app.include_router(router)

    @app.get("/console", response_class=HTMLResponse, include_in_schema=False)
    def page() -> str:
        return PAGE.read_text(encoding="utf-8")
