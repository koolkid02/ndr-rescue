"""The two automated test hooks. Paths and fields are fixed by the brief. Off unless the env flag is on.

The TMS key arrives in the request body, is used for that conversation's TMS calls, and is kept in
memory only: it is never logged, stored or echoed (not even in a validation error).
"""

from __future__ import annotations

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.agent.service import ConversationNotFound, ConversationService, NdrNotFound
from app.config import Settings
from app.tms.errors import TmsAuthError, TmsError, TmsUnavailable


class StartRequest(BaseModel):
    awb: str
    tms_api_key: str


class MessageRequest(BaseModel):
    text: str


class Msg(BaseModel):
    text: str


class StartResponse(BaseModel):
    conversation_id: str
    messages: list[Msg]


class ReplyResponse(BaseModel):
    messages: list[Msg]


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def install(app: FastAPI, settings: Settings, service: ConversationService) -> None:
    router = APIRouter(prefix="/api/eval")

    def require_enabled() -> None:
        if not settings.eval_hooks_enabled:
            raise HTTPException(status_code=404)  # looks like the route does not exist

    @router.post("/conversations", response_model=StartResponse)
    def start(body: StartRequest) -> StartResponse | JSONResponse:
        require_enabled()
        try:
            cid, texts = service.start(body.awb, body.tms_api_key)
        except TmsAuthError:
            return _error(401, "TMS_AUTH", "The TMS rejected the key.")
        except NdrNotFound:
            return _error(404, "NDR_NOT_FOUND", "No NDR for that AWB.")
        except TmsUnavailable:
            return _error(502, "TMS_UNAVAILABLE", "The TMS did not answer.")
        except TmsError:
            return _error(502, "TMS_ERROR", "The TMS returned something unexpected.")
        return StartResponse(conversation_id=cid, messages=[Msg(text=t) for t in texts])

    @router.post("/conversations/{conversation_id}/messages", response_model=ReplyResponse)
    def message(conversation_id: str, body: MessageRequest) -> ReplyResponse | JSONResponse:
        require_enabled()
        try:
            texts = service.handle(conversation_id, body.text)
        except ConversationNotFound:
            return _error(404, "CONVERSATION_NOT_FOUND", "No such conversation.")
        return ReplyResponse(messages=[Msg(text=t) for t in texts])

    app.include_router(router)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, __: RequestValidationError) -> JSONResponse:
        # the default handler echoes the submitted body, which would include the TMS key
        return _error(422, "BAD_REQUEST", "The request body is missing a field or has the wrong type.")
