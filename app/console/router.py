"""The desk console: a JSON API behind a shared token, and one static page.

Switched off (404) unless CONSOLE_TOKEN is set. Shows masked text only; see app.console.queries.
"""

from __future__ import annotations

import secrets
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.agent.service import (
    CaseAlreadyClosed,
    ConversationNotFound,
    ConversationService,
    CustomerOptedOut,
    DemoLimit,
    DeskCloseRefused,
    DeskFields,
)
from app.chat.voice import DemoCallRefused
from app.config import Settings
from app.console import ai_health, queries

PAGE = Path(__file__).parent / "page.html"
Outcome = Literal["reattempt", "address_update", "prepaid", "rto", "closed_politely", "no_reply"]


DEMO_CALL_REFUSALS = {
    "not_set_up": (
        409,
        "Demo calls are not set up: DEMO_CALL_NUMBER must be set and also be in CALLS_ALLOWED_NUMBERS.",
    ),
    "not_demo": (400, "Only demo cases can be rung from here."),
    "finished": (409, "This demo case is finished. Create new demo cases."),
    "stopped": (409, "This customer has said STOP: no calls."),
    "night": (409, "No calls between 21:00 and 09:00 IST."),
    "ringing": (409, "A call is already in progress."),
    "not_placed": (502, "Twilio did not accept the call (the timeline has its error number)."),
}


class DeskReply(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


class DeskClose(BaseModel):
    outcome: Outcome
    day: date | None = None  # for "reattempt"
    slot: Literal["morning", "afternoon", "evening"] | None = None
    line1: str | None = Field(default=None, max_length=200)  # for "address_update"
    landmark: str | None = Field(default=None, max_length=200)
    city: str | None = Field(default=None, max_length=80)
    pincode: str | None = Field(default=None, max_length=6)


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
        summary["can_call"] = bool(
            summary["demo"] and service.calls is not None and service.calls.demo_ready()
        )
        summary["chat_link"] = (
            f"/c/{service.chat_token(case_id)}"  # the customer's private chat (a secret URL)
        )
        return {"case": summary, "messages": queries.messages(conn, case_id),
                "timeline": queries.timeline(conn, case_id)}  # fmt: skip

    @router.get("/metrics")
    def metrics(_: str = Depends(desk_user), include_demo: bool = False) -> dict[str, object]:
        return queries.metrics(
            conn,
            include_demo=include_demo,
            saving=(settings.saving_per_rescue_min, settings.saving_per_rescue_max),
            cost_target=settings.cost_target_per_rescue,
        )

    @router.get("/ai-health")
    def health(
        _: str = Depends(desk_user),
        window: Annotated[Literal["hour", "day", "all", "restart"], Query()] = "day",
        include_demo: bool = False,
    ) -> dict[str, object]:
        now, started = service.now(), service.started_at
        return {
            "live": ai_health.live(conn, window, now, started, include_demo=include_demo),
            "scores": ai_health.scores(
                Path(settings.eval_history_path) if settings.eval_history_path else ai_health.HISTORY
            ),
            "failures": ai_health.recent_failures(
                conn, now, started, window=window, include_demo=include_demo
            ),
        }

    @router.post("/demo")
    def demo(_: str = Depends(desk_user)) -> dict[str, object]:
        try:
            return {"cases": service.create_demo_cases()}
        except DemoLimit:
            raise HTTPException(
                409, "Enough demo cases already: they are samples, not for filling the database."
            ) from None

    @router.post("/cases/{case_id}/call")
    def call_demo(case_id: str, _: str = Depends(desk_user)) -> dict[str, object]:
        """Ring DEMO_CALL_NUMBER for a demo case. The number is never in the answer or the logs."""
        if service.calls is None:
            raise HTTPException(404, "Phone calls are not switched on.")
        if queries.case_summary(conn, case_id) is None:
            raise HTTPException(404, "No such case.")
        try:
            service.calls.call_demo(case_id, service.now())
        except DemoCallRefused as e:
            code, text = DEMO_CALL_REFUSALS.get(e.reason, (409, "The call was not placed."))
            raise HTTPException(code, text) from None
        return {"ok": True, "call": "queued"}

    @router.post("/refresh-delivery")
    def refresh_delivery(_: str = Depends(desk_user)) -> dict[str, int]:
        return service.refresh_delivery()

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
        except CustomerOptedOut:
            raise HTTPException(409, "Customer opted out. Nothing can be sent to them.") from None
        # "delivered" means it shows in the customer's chat page (their private link); no push channel yet
        return {"status": status, "delivered": status == "recorded"}

    @router.post("/cases/{case_id}/close")
    def close(case_id: str, body: DeskClose, desk: str = Depends(desk_user)) -> dict[str, str]:
        fields = DeskFields(body.day, body.slot, body.line1, body.landmark, body.city, body.pincode)
        try:
            final, tms = service.desk_close(case_id, body.outcome, desk, fields)
        except ConversationNotFound:
            raise HTTPException(404, "No such case.") from None
        except CaseAlreadyClosed:
            raise HTTPException(409, "This case is already closed.") from None
        except DeskCloseRefused as e:
            raise HTTPException(422, f"Not written: {e}.") from None
        return {"status": "closed", "outcome": final, "tms": tms}

    app.include_router(router)

    @app.get("/console", response_class=HTMLResponse, include_in_schema=False)
    def page() -> str:
        return PAGE.read_text(encoding="utf-8")
