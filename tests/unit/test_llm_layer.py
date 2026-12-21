"""The intent classifier: Gemini adapter, guard wrapper, fallbacks, cost, and what it is never shown."""

from __future__ import annotations

import json

import pytest

from app.config import Settings
from app.llm.gemini import GeminiClassifier
from app.llm.guarded import GuardedClassifier
from app.llm.intent import IntentRequest, IntentResult
from app.main import build_classifier
from app.privacy.masker import mask
from tests.fakes import FakeClassifier

KEY = "AIza-test-key-123"


def req(text: str = "I will pay online") -> IntentRequest:
    return IntentRequest(mask(text, None), "en", "asking", "CUSTOMER_NOT_REACHABLE")


def reply(intent: str = "payment", conf: float = 0.9, tin: int = 100, tout: int = 8) -> bytes:
    text = json.dumps({"intent": intent, "confidence": conf})
    body = {"candidates": [{"content": {"parts": [{"text": text}]}}],
            "usageMetadata": {"promptTokenCount": tin, "candidatesTokenCount": tout}}  # fmt: skip
    return json.dumps(body).encode()


def gemini(post, **kw) -> GeminiClassifier:  # type: ignore[no-untyped-def]
    return GeminiClassifier(KEY, "gemini-3.5-flash-lite", post=post, **kw)


def test_a_good_answer_is_parsed_with_tokens_latency_and_cost() -> None:
    ticks = iter([0.0, 0.25])
    c = gemini(
        lambda *a: (200, reply()),
        price_in_paise_per_m=10_000,
        price_out_paise_per_m=40_000,
        clock=lambda: next(ticks),
    )
    r = c.classify(req())
    assert (r.intent, r.confidence, r.status) == ("payment", 0.9, "ok")
    assert (r.input_tokens, r.output_tokens, r.latency_ms) == (100, 8, 250)
    assert r.cost_paise == pytest.approx((100 * 10_000 + 8 * 40_000) / 1_000_000)


def test_the_key_goes_in_a_header_never_the_url_and_never_the_repr() -> None:
    seen: dict[str, object] = {}

    def post(url, headers, body, timeout):  # type: ignore[no-untyped-def]
        seen.update(url=url, headers=headers, body=body.decode(), timeout=timeout)
        return 200, reply()

    gemini(post, timeout=1.5).classify(req())
    assert KEY not in str(seen["url"]) and seen["headers"]["x-goog-api-key"] == KEY  # type: ignore[index]
    assert "gemini-3.5-flash-lite:generateContent" in str(seen["url"]) and seen["timeout"] == 1.5
    assert KEY not in repr(gemini(post)) and "<message>" in str(seen["body"])


@pytest.mark.parametrize(
    ("post", "status"),
    [
        (lambda *a: (_ for _ in ()).throw(TimeoutError()), "timeout"),
        (lambda *a: (429, b"{}"), "error"),  # quota exhausted
        (lambda *a: (404, b"{}"), "error"),  # model id rejected
        (lambda *a: (200, b"not json"), "invalid"),
        (lambda *a: (200, reply("make_me_rich")), "invalid"),  # not in the closed list
        (lambda *a: (200, reply("payment", 7.0)), "invalid"),  # confidence out of range
    ],
)
def test_every_failure_becomes_a_status_never_an_exception(post, status: str) -> None:  # type: ignore[no-untyped-def]
    r = gemini(post).classify(req())
    assert r.intent is None and r.status == status


def test_low_confidence_and_repeated_failures_fall_back_to_the_rules() -> None:
    low = GuardedClassifier(FakeClassifier({"pay": "payment"}, confidence=0.3), min_confidence=0.6)
    assert low.classify(req("pay online")).status == "low_confidence"
    now = [0.0]
    bad = GuardedClassifier(
        FakeClassifier(status="timeout"), breaker_after=2, cooldown_seconds=30, clock=lambda: now[0]
    )
    assert [bad.classify(req()).status for _ in range(3)] == ["timeout", "timeout", "circuit_open"]
    now[0] = 31.0  # after the cooldown it tries again
    assert bad.classify(req()).status == "timeout"


def test_settings_build_the_classifier_and_a_missing_key_is_a_startup_error() -> None:
    assert build_classifier(Settings()) is None  # default: rules only
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        build_classifier(Settings(llm_provider="gemini"))
    assert build_classifier(Settings(llm_provider="gemini", gemini_api_key=KEY)) is not None
    assert KEY not in repr(Settings(llm_provider="gemini", gemini_api_key=KEY))  # the key is never shown


def test_a_result_never_carries_the_customers_text() -> None:
    assert "pay online" not in repr(IntentResult("payment", 0.9, "ok", 5, 10, 2, 0.1, "m"))


def test_thinking_budget_is_only_sent_when_asked_for() -> None:
    bodies: list[dict] = []  # type: ignore[type-arg]

    def post(url, headers, body, timeout):  # type: ignore[no-untyped-def]
        bodies.append(json.loads(body))
        return 200, reply()

    gemini(post).classify(req())
    gemini(post, thinking_budget=0).classify(req())
    assert "thinkingConfig" not in bodies[0]["generationConfig"]
    assert bodies[1]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}


def test_thinking_level_is_the_gemini_3_knob_and_wins_over_a_budget() -> None:
    bodies: list[dict] = []  # type: ignore[type-arg]

    def post(url, headers, body, timeout):  # type: ignore[no-untyped-def]
        bodies.append(json.loads(body))
        return 200, reply()

    gemini(post, thinking_level="minimal", thinking_budget=0).classify(req())
    assert bodies[0]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "minimal"}
