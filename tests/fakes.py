"""Fakes for the interfaces the agent depends on."""

from __future__ import annotations

from app.agent.ports import PincodeStatus


class FakePincodeChecker:
    """Serviceable if listed. `down` simulates a TMS that cannot answer; `explode` an exception."""

    def __init__(self, serviceable: set[str], *, down: bool = False, explode: bool = False) -> None:
        self.serviceable = serviceable
        self.down = down
        self.explode = explode
        self.calls: list[str] = []

    def check(self, pincode: str) -> PincodeStatus:
        self.calls.append(pincode)
        if self.explode:
            raise TimeoutError("TMS timed out")
        if self.down:
            return PincodeStatus.UNKNOWN
        return PincodeStatus.SERVICEABLE if pincode in self.serviceable else PincodeStatus.NOT_SERVICEABLE


class FakeClassifier:
    """Answers from a script keyed by words in the message, and records what it was shown."""

    def __init__(
        self, answers: dict[str, str] | None = None, *, status: str = "ok", confidence: float = 0.9
    ) -> None:
        self.answers, self.status, self.confidence = answers or {}, status, confidence
        self.seen: list[object] = []

    def classify(self, req):  # type: ignore[no-untyped-def]
        from app.llm.intent import IntentResult

        self.seen.append(req)
        text = str(req.text).lower()
        intent = next((v for k, v in self.answers.items() if k in text), "other")
        if self.status != "ok":
            return IntentResult(None, status=self.status, model="fake")  # type: ignore[arg-type]
        return IntentResult(intent, self.confidence, "ok", 12, 80, 5, 0.0, "fake")


class ScriptedModel:
    """Answers with a fixed intent, chat flag and reply text, and records every request it is shown."""

    def __init__(
        self, text: str | None, *, intent: str = "other", chat: bool = False, status: str = "ok"
    ) -> None:
        self.text, self.intent, self.chat, self.status = text, intent, chat, status
        self.seen: list[object] = []

    def classify(self, req):  # type: ignore[no-untyped-def]
        from app.llm.intent import IntentResult

        self.seen.append(req)
        if self.status != "ok":
            return IntentResult(None, status=self.status, model="fake")  # type: ignore[arg-type]
        return IntentResult(self.intent, 0.9, "ok", 12, 80, 30, 0.0, "fake", text=self.text, chat=self.chat)
