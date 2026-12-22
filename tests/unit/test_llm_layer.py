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
        price_in_usd_per_m=0.30,
        price_out_usd_per_m=2.50,
        usd_to_inr=88.0,
        clock=lambda: next(ticks),
    )
    r = c.classify(req())
    assert (r.intent, r.confidence, r.status) == ("payment", 0.9, "ok")
    assert (r.input_tokens, r.output_tokens, r.latency_ms) == (100, 8, 250)
    assert r.cost_paise == pytest.approx(
        (100 * 0.30 + 8 * 2.50) / 1_000_000 * 88.0 * 100
    )  # list price, in paise
    assert r.cost_paise > 0  # tokens are never logged as free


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
def test_every_failure_becomes_a_status_never_an_exception(post, status: str) -> None:  # type: ignore[no-untyped-def]  # noqa: E501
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


def test_a_failed_call_says_which_http_status_and_error_type_but_never_the_message() -> None:
    body = json.dumps({"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "quota for my private text",  # noqa: E501
                                 "details": [{"retryDelay": "12s"}]}}).encode()  # fmt: skip
    r = gemini(lambda *a: (429, body)).classify(req())
    assert (r.status, r.http_status, r.detail, r.retry_after) == ("error", 429, "RESOURCE_EXHAUSTED", 12.0)
    assert "private text" not in repr(r)
    t = gemini(lambda *a: (_ for _ in ()).throw(TimeoutError())).classify(req())
    assert (t.status, t.http_status, t.detail) == ("timeout", 0, "TimeoutError")


def test_our_own_rate_limit_skips_the_call_instead_of_waiting_or_failing() -> None:
    now = [0.0]
    inner = FakeClassifier({"pay": "payment"})
    g = GuardedClassifier(inner, max_per_minute=2, clock=lambda: now[0])
    assert [g.classify(req("pay")).status for _ in range(3)] == ["ok", "ok", "skipped"]
    assert len(inner.seen) == 2  # the third never left
    now[0] = 61.0
    assert g.classify(req("pay")).status == "ok"


class _Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def _unavailable() -> tuple[int, bytes]:
    return 503, json.dumps({"error": {"code": 503, "status": "UNAVAILABLE", "message": "busy"}}).encode()


def test_a_503_is_retried_once_inside_the_same_timeout_budget() -> None:
    clock, calls = _Clock(), []

    def post(url, headers, body, timeout):  # type: ignore[no-untyped-def]
        calls.append(timeout)
        clock.t += 1.0
        return _unavailable() if len(calls) == 1 else (200, reply())

    r = gemini(post, timeout=6.0, clock=clock, sleep=lambda s: setattr(clock, "t", clock.t + s)).classify(
        req()
    )
    assert r.status == "ok" and len(calls) == 2
    assert calls[0] == 6.0 and calls[1] < 5.0  # the retry gets only what is left of the 6 s


def test_a_second_503_ends_the_call_with_the_http_status() -> None:
    calls = []

    def post(url, headers, body, timeout):  # type: ignore[no-untyped-def]
        calls.append(timeout)
        return _unavailable()

    r = gemini(post, timeout=6.0, clock=_Clock(), sleep=lambda s: None).classify(req())
    assert (r.status, r.http_status, r.detail) == ("error", 503, "UNAVAILABLE") and len(calls) == 2


def test_no_retry_when_the_budget_is_nearly_spent_or_for_other_errors_or_timeouts() -> None:
    clock, calls = _Clock(), []

    def slow(url, headers, body, timeout):  # type: ignore[no-untyped-def]
        calls.append(timeout)
        clock.t += 5.5  # the 503 came back late: under a second of the 6 s is left
        return _unavailable()

    assert gemini(slow, timeout=6.0, clock=clock, sleep=lambda s: None).classify(req()).http_status == 503
    assert len(calls) == 1
    other = []
    gemini(lambda *a: (other.append(1), (500, b"{}"))[1], timeout=6.0).classify(req())
    gemini(lambda *a: (other.append(1), (429, b"{}"))[1], timeout=6.0).classify(req())
    assert len(other) == 2  # one call each: only 503 is retried

    def times_out(url, headers, body, timeout):  # type: ignore[no-untyped-def]
        other.append(1)
        raise TimeoutError

    assert gemini(times_out, timeout=6.0).classify(req()).status == "timeout" and len(other) == 3


def test_the_settings_limit_reaches_the_classifier() -> None:
    from app.config import Settings
    from app.main import build_classifier

    clf = build_classifier(Settings(llm_provider="gemini", gemini_api_key="k", llm_max_rpm=12))
    assert clf is not None and clf._max_rpm == 12  # type: ignore[attr-defined]


# ---------------------------------------------------------------- the 8 s budget is a total


def test_the_default_timeout_is_8_seconds_in_total(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import Settings

    monkeypatch.delenv("LLM_TIMEOUT_SECONDS", raising=False)
    assert Settings().llm_timeout_seconds == 8.0 and Settings.from_env().llm_timeout_seconds == 8.0


def test_the_example_env_and_the_render_blueprint_say_8() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    assert "LLM_TIMEOUT_SECONDS=8 " in (root / ".env.example").read_text()
    blueprint = (root / "render.yaml").read_text()
    assert 'key: LLM_TIMEOUT_SECONDS\n        value: "8"' in blueprint


def test_a_503_and_its_retry_never_take_more_than_8_seconds_in_total() -> None:
    clock, calls = _Clock(), []

    def post(url, headers, body, timeout):  # type: ignore[no-untyped-def]
        calls.append(timeout)
        clock.t += 3.0 if len(calls) == 1 else min(timeout, 6.0)  # the retry is slow too, up to its allowance
        return _unavailable()

    g = gemini(post, timeout=8.0, clock=clock, sleep=lambda s: setattr(clock, "t", clock.t + s))
    r = g.classify(req())
    assert r.status == "error" and r.http_status == 503 and len(calls) == 2
    assert calls[0] == 8.0 and calls[1] <= 8.0 - 3.0  # the retry may use only what the first left over
    assert clock.t <= 8.0 + 1e-9  # the whole thing, retry included
