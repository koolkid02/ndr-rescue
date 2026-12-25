"""Voice on the chat page: off by default and then the page is untouched; on, the server only hands out two script
files. Speech to text runs in the browser, so the server must never take audio and the script must never send any."""

# ruff: noqa: E501
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.chat.web import PAGE, VOICE_DIR
from app.config import Settings
from tests.integration.helpers import Env

TOKEN = "desk-secret"
AUTH = {"Authorization": f"Bearer {TOKEN}", "X-Desk-User": "asha"}


def link_for(e: Env) -> str:
    cid = e.start()["conversation_id"]
    return str(e.http.get(f"/api/console/cases/{cid}", headers=AUTH).json()["case"]["chat_link"])


def test_voice_is_off_by_default_and_then_the_page_is_exactly_as_before() -> None:
    assert Settings().voice_enabled is False
    e = Env(lang="en", console_token=TOKEN)
    page = e.http.get(link_for(e))
    assert page.text == PAGE.read_text(encoding="utf-8")  # not one byte different
    assert "voice" not in page.text.lower() and "mic" not in page.text.lower()
    assert e.http.get("/voice-assets/voice.js").status_code == 404
    assert e.http.get("/voice-assets/voice_dsp.js").status_code == 404


def test_voice_on_adds_one_script_tag_and_serves_the_two_files_only() -> None:
    e = Env(lang="en", console_token=TOKEN, settings_extra={"voice_enabled": True})
    base = PAGE.read_text(encoding="utf-8")
    page = e.http.get(link_for(e)).text
    assert page != base and page.count("<script") == base.count("<script") + 1
    assert '<script type="module" src="/voice-assets/voice.js"></script>' in page
    for name in ("voice.js", "voice_dsp.js"):
        r = e.http.get(f"/voice-assets/{name}")
        assert r.status_code == 200 and "javascript" in r.headers["content-type"]
        assert r.text == (VOICE_DIR / name).read_text(encoding="utf-8")
    for bad in ("../page.html", "page.html", "voice.py", "..%2Fpage.html"):
        assert e.http.get(f"/voice-assets/{bad}").status_code == 404


def test_the_setting_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VOICE_ENABLED", "true")
    assert Settings.from_env().voice_enabled is True
    monkeypatch.setenv("VOICE_ENABLED", "no")
    assert Settings.from_env().voice_enabled is False


# ------------------------------------------------------------------ no audio goes anywhere


def code_only(name: str) -> str:
    """The script without its comments, so the checks look at code and not at the explanation."""
    text = (VOICE_DIR / name).read_text(encoding="utf-8")
    return re.sub(r"^\s*//.*$|(?<=[;{}),\s])//\s.*$", "", text, flags=re.M)


@pytest.mark.parametrize("name", ["voice.js", "voice_dsp.js"])
def test_the_scripts_have_no_way_to_send_anything(name: str) -> None:
    code = code_only(name)
    for banned in (
        "fetch(", "XMLHttpRequest", "sendBeacon", "WebSocket", "EventSource", "FormData", "MediaRecorder",
        "SpeechRecognition", "webkitSpeechRecognition", "RTCPeerConnection", "new Worker", "serviceWorker", "localStorage",
        "sessionStorage", "indexedDB", "document.cookie", "<form", ".submit(", "/api/",
    ):  # fmt: skip
        assert banned not in code, f"{name} uses {banned}"


def test_the_only_address_the_voice_script_names_is_the_pinned_library_and_model() -> None:
    code = code_only("voice.js")
    urls = set(re.findall(r"https?://[^\s\"'`]+", code))
    assert urls == {"https://cdn.jsdelivr.net/npm/@huggingface/transformers@3.8.1/dist/transformers.min.js"}
    assert re.search(r'MODEL_REVISION = "[0-9a-f]{40}"', code)  # the model is pinned to one commit
    assert 'MODEL = "onnx-community/whisper-base"' in code
    assert "@3.8.1" in code and "latest" not in code


def test_the_microphone_is_asked_for_with_the_requested_filters_and_never_starts_a_send() -> None:
    code = code_only("voice.js")
    for want in (
        "noiseSuppression: true",
        "echoCancellation: true",
        "autoGainControl: true",
        "channelCount: 1",
    ):
        assert want in code
    assert "MAX_SECONDS" in code and "MAX_SECONDS = 20" in code_only("voice_dsp.js")
    # the transcript only goes into the box: nothing in the script submits the form or clicks Send
    assert "dispatchEvent" not in code and "requestSubmit" not in code and "#send" not in code
    assert 'getElementById("send").before(mic)' in code  # it only places the mic beside the Send button


def test_the_chat_endpoint_takes_only_text_so_audio_cannot_be_posted_to_it() -> None:
    e = Env(lang="en", console_token=TOKEN, settings_extra={"voice_enabled": True})
    token = link_for(e).rsplit("/", 1)[1]
    url = f"/api/chat/{token}/messages"
    for headers, body in (
        ({"Content-Type": "audio/wav"}, b"RIFF....WAVEfmt "),
        ({"Content-Type": "multipart/form-data; boundary=x"}, b"--x\r\nContent-Disposition: form-data; name=a\r\n\r\n\x00\x01\r\n--x--"),
        ({"Content-Type": "application/octet-stream"}, bytes(2000)),
    ):  # fmt: skip
        assert e.http.post(url, content=body, headers=headers).status_code == 422
    assert e.http.post(url, json={"text": "x" * 1001}).status_code == 422  # a transcript is text, and short
    openapi = e.http.get("/openapi.json").json()
    blob = repr(openapi)
    assert "audio" not in blob.lower() and "multipart" not in blob and "octet-stream" not in blob


def test_the_server_has_no_audio_code_at_all() -> None:
    for path in Path("app").rglob("*.py"):
        text = path.read_text(encoding="utf-8").lower()
        assert "audio" not in text and "wav" not in text.split(), path
