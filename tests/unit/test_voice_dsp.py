"""The audio helpers behind voice typing (app/chat/voice/voice_dsp.js), run with node. Skipped without node."""

# ruff: noqa: E501
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app.chat.web import VOICE_DIR

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

DSP = (Path(VOICE_DIR) / "voice_dsp.js").resolve().as_posix()

SCRIPT = f"""
import * as d from "file://{DSP}";
const R = d.TARGET_RATE;
const tone = (ms, amp, rate = R) => Float32Array.from({{length: rate * ms / 1000}}, (_, i) => amp * Math.sin(i * 0.3));
const cat = (...a) => {{ const o = new Float32Array(a.reduce((n, x) => n + x.length, 0)); let p = 0;
  a.forEach(x => {{ o.set(x, p); p += x.length; }}); return o; }};
const noise = (ms, amp) => Float32Array.from({{length: R * ms / 1000}}, (_, i) => amp * (((i * 7919) % 17) / 8 - 1));
const out = {{}};
const speech = cat(noise(1000, 0.002), tone(1500, 0.3), noise(1000, 0.002));
const t = d.trimSilence(speech);
out.trimmed_ms = Math.round(t.samples.length / 16);
out.speech_ok = d.judge(t).ok;
const silent = d.trimSilence(noise(3000, 0.002));
out.silent = [silent.samples.length, d.judge(silent).reason];
const quiet = d.trimSilence(cat(noise(500, 0.0005), tone(800, 0.004), noise(500, 0.0005)));
out.quiet = d.judge(quiet).reason;
const blip = d.trimSilence(cat(noise(1000, 0.002), tone(100, 0.3), noise(1000, 0.002)));
out.blip = d.judge(blip).reason;
out.empty = d.judge(d.trimSilence(new Float32Array(0))).reason;
const r48 = d.resampleTo16k(tone(1000, 0.5, 48000), 48000);
const r441 = d.resampleTo16k(tone(1000, 0.5, 44100), 44100);
out.rs = [r48.length, r441.length, d.resampleTo16k(tone(1000, 0.5), R).length];
out.rs_peak = Math.max(...r48.map(Math.abs));
out.meter = [d.meterLevel(new Float32Array(100)), d.meterLevel(tone(100, 0.5)), d.meterLevel(tone(100, 0.01))];
out.lang = ["நன்றி", "धन्यवाद", "thanks", "కృతజ్ఞతలు", "ಧನ್ಯವಾದ"].map(d.scriptLang);
out.text = [d.usableTranscript(" . "), d.usableTranscript(""), d.usableTranscript(" ok "), d.usableTranscript("…")];
console.log(JSON.stringify(out));
"""


def run() -> dict:  # type: ignore[type-arg]
    r = subprocess.run(
        ["node", "--input-type=module", "-e", SCRIPT], capture_output=True, text=True, timeout=60
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)  # type: ignore[no-any-return]


def test_silence_is_trimmed_and_speech_is_kept_with_a_small_margin() -> None:
    out = run()
    assert (
        1800 <= out["trimmed_ms"] <= 2100 and out["speech_ok"] is True
    )  # 1.5 s of speech plus about 0.2 s each side


def test_nothing_said_too_quiet_or_a_blip_is_not_transcribed() -> None:
    out = run()
    assert out["silent"] == [0, "quiet"] and out["empty"] == "quiet"
    assert out["quiet"] == "quiet"  # below the minimum loudness
    assert out["blip"] == "empty"  # louder than the room but shorter than 0.3 s


def test_resampling_gives_16k_and_keeps_the_level() -> None:
    out = run()
    assert out["rs"] == [16000, 16000, 16000]
    assert 0.3 < out["rs_peak"] <= 0.55


def test_the_meter_the_reply_language_and_empty_transcripts() -> None:
    out = run()
    assert out["meter"][0] == 0 and out["meter"][1] > 0.8 and 0 < out["meter"][2] < 0.5
    assert out["lang"] == ["ta", "hi", "en", "te", "kn"]
    assert out["text"] == ["", "", "ok", ""]
