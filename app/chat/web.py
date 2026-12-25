"""The customer's own chat: a WhatsApp-style page behind a private link, one link per conversation.

The link is the case id plus a keyed signature (see ConversationService.chat_token). The page shows the whole
thread: the customer's own words, the assistant's replies and the desk's replies. It is the same conversation
service as the eval hooks, so the rules are the same; there is no buffer, each message is handled at once.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from app.agent.service import ConversationNotFound, ConversationService

PAGE = Path(__file__).parent / "page.html"
VOICE_DIR = Path(__file__).parent / "voice"
VOICE_FILES = {"voice.js", "voice_dsp.js"}
VOICE_TAG = '<script type="module" src="/voice-assets/voice.js"></script>\n</body>\n</html>'


class Say(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


def install(app: FastAPI, service: ConversationService, *, voice: bool = False) -> None:
    router = APIRouter(prefix="/api/chat")

    def case_of(token: str) -> str:
        case_id = service.case_for_token(token)
        if case_id is None:
            raise HTTPException(404)  # a wrong link looks like no link
        return case_id

    @router.get("/{token}/messages")
    def messages(token: str) -> dict[str, object]:
        return {"messages": service.chat_thread(case_of(token))}

    @router.post("/{token}/messages")
    def send(token: str, body: Say) -> dict[str, bool]:
        case_id = case_of(token)
        try:
            service.handle(case_id, body.text)
        except ConversationNotFound:
            raise HTTPException(410, "This chat has ended.") from None
        return {"ok": True}

    app.include_router(router)

    @app.get("/c/{token}", response_class=HTMLResponse, include_in_schema=False)
    def page(token: str) -> str:
        case_of(token)
        html = PAGE.read_text(encoding="utf-8")
        if not voice:
            return html  # off: the page is exactly what it was
        return html.replace("</body>\n</html>", VOICE_TAG)

    if voice:  # speech to text runs in the browser: these two files are all the server provides

        @app.get("/voice-assets/{name}", include_in_schema=False)
        def voice_asset(name: str) -> Response:
            if name not in VOICE_FILES:
                raise HTTPException(404)
            body = (VOICE_DIR / name).read_text(encoding="utf-8")
            return Response(body, media_type="text/javascript", headers={"Cache-Control": "no-cache"})
