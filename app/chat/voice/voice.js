// Voice typing and read-aloud for the customer chat. Loaded only when VOICE_ENABLED is on.
//
// The speech is turned into text on this device by a Whisper model running in the browser. The audio is never
// uploaded, never saved and never sent anywhere: it lives in memory until it has been transcribed and is then
// dropped. The text goes into the message box. The customer reads it, can change it and sends it themselves.
// Nothing here calls fetch, XMLHttpRequest, a WebSocket or the browser's cloud speech service.
import { MAX_SECONDS, TARGET_RATE, judge, meterLevel, resampleTo16k, scriptLang, trimSilence, usableTranscript }
  from "./voice_dsp.js";

const LIB = "https://cdn.jsdelivr.net/npm/@huggingface/transformers@3.8.1/dist/transformers.min.js";
const MODEL = "onnx-community/whisper-base";
const MODEL_REVISION = "27a07b4b52b3a4c5886134bb4320e93e1a4bbc7c";
const LANGS = [["", "Auto"], ["english", "English"], ["hindi", "हिन्दी / Hinglish"], ["tamil", "தமிழ்"]];

const form = document.getElementById("f");
const input = document.getElementById("t");
const thread = document.getElementById("thread");
const note = document.getElementById("note");

function el(tag, attrs, text) {
  const e = document.createElement(tag);
  Object.entries(attrs || {}).forEach(([k, v]) => e.setAttribute(k, v));
  if (text !== undefined) e.textContent = text;
  return e;
}

const style = el("style");
style.textContent = `
  #voice-bar { display:flex; align-items:center; gap:8px; padding:0 12px 4px; font-size:12px; color:var(--mute); }
  #voice-bar:empty { display:none; }
  #voice-status { flex:1; min-height:16px; }
  #voice-meter { width:90px; height:8px; border-radius:4px; background:rgba(128,128,128,.3); overflow:hidden; }
  #voice-meter i { display:block; height:100%; width:0; background:#00a884; transition:width .06s linear; }
  #mic { background:var(--them); color:var(--ink); padding:0 14px; font-size:17px; }
  #mic.on { background:#d93025; color:#fff; }
  #voice-lang { font:inherit; font-size:12px; color:inherit; background:var(--them); border:0; border-radius:14px; padding:0 6px; }
  .speak { border:0; background:none; color:var(--mute); cursor:pointer; padding:0 0 0 6px; font-size:13px; border-radius:0; }
`;
document.head.appendChild(style);

const bar = el("div", { id: "voice-bar" });
const status = el("span", { id: "voice-status", "aria-live": "polite" });
const meter = el("span", { id: "voice-meter", "aria-hidden": "true" });
const meterFill = el("i");
meter.appendChild(meterFill);
meter.hidden = true;
bar.append(status, meter);
note.after(bar);

const mic = el("button", { id: "mic", type: "button", "aria-label": "Speak your message", title: "Speak your message" }, "🎤");
const lang = el("select", { id: "voice-lang", "aria-label": "Language you will speak" });
LANGS.forEach(([v, l]) => lang.appendChild(el("option", { value: v }, l)));
input.before(lang);
document.getElementById("send").before(mic);

function say(text) { status.textContent = text; }

// ---------------------------------------------------------------- the model: loaded on the first tap only

let modelPromise = null;
function loadModel() {
  if (modelPromise) return modelPromise;
  const files = {};
  const progress = (p) => {
    if (p.status === "progress" && p.total) {
      files[p.file] = [p.loaded, p.total];
      let l = 0, t = 0;
      Object.values(files).forEach(([a, b]) => { l += a; t += b; });
      say("Loading the speech model (first time only): " + Math.round((100 * l) / t) + "%");
    }
  };
  modelPromise = import(LIB).then((lib) => {
    lib.env.allowLocalModels = false;
    return lib.pipeline("automatic-speech-recognition", MODEL, {
      revision: MODEL_REVISION, device: "wasm",
      dtype: { encoder_model: "q8", decoder_model_merged: "q8" }, progress_callback: progress,
    });
  });
  modelPromise.then(() => { document.documentElement.dataset.voiceModel = "ready"; });
  modelPromise.catch(() => { modelPromise = null; });  // a later tap may try again
  return modelPromise;
}

// ---------------------------------------------------------------- recording (in memory, mono)

const WORKLET = `class Tap extends AudioWorkletProcessor {
  process(inputs) { const c = inputs[0] && inputs[0][0]; if (c) this.port.postMessage(c.slice(0)); return true; }
} registerProcessor("tap", Tap);`;

let rec = null;  // { ctx, stream, chunks, samples, timer, stopped }

async function startRecording() {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, noiseSuppression: true, echoCancellation: true, autoGainControl: true },
  });
  const ctx = new AudioContext();
  const url = URL.createObjectURL(new Blob([WORKLET], { type: "text/javascript" }));
  await ctx.audioWorklet.addModule(url);
  URL.revokeObjectURL(url);
  const src = ctx.createMediaStreamSource(stream);
  const node = new AudioWorkletNode(ctx, "tap", { numberOfInputs: 1, numberOfOutputs: 0, channelCount: 1 });
  const r = { ctx, stream, node, chunks: [], samples: 0, timer: null, stopped: false };
  node.port.onmessage = (ev) => {
    if (r.stopped) return;
    r.chunks.push(ev.data);
    r.samples += ev.data.length;
    meterFill.style.width = Math.round(100 * meterLevel(ev.data)) + "%";
    if (r.samples >= MAX_SECONDS * ctx.sampleRate) finish(true);
  };
  src.connect(node);
  rec = r;
}

function release(r) {
  r.stopped = true;
  r.stream.getTracks().forEach((t) => t.stop());
  r.ctx.close().catch(() => {});
}

function takeAudio(r) {
  const all = new Float32Array(r.samples);
  let at = 0;
  r.chunks.forEach((c) => { all.set(c, at); at += c.length; });
  const rate = r.ctx.sampleRate;
  r.chunks = [];  // the raw recording is dropped here
  return resampleTo16k(all.subarray(0, Math.min(all.length, MAX_SECONDS * rate)), rate);
}

let busy = false;
async function finish(auto) {
  const r = rec;
  if (!r || r.stopped) return;
  rec = null;
  release(r);
  mic.classList.remove("on");
  meter.hidden = true;
  meterFill.style.width = "0";
  const trimmed = trimSilence(takeAudio(r), TARGET_RATE);
  const verdict = judge(trimmed);
  if (!verdict.ok) { say("I couldn't hear that, try again"); mic.disabled = false; return; }
  busy = true;
  say(auto ? "Stopped at 20 seconds. Writing it down…" : "Writing it down…");
  try {
    const asr = await loadModel();
    const opts = { task: "transcribe", chunk_length_s: 30 };
    if (lang.value) opts.language = lang.value;
    const out = await asr(trimmed.samples, opts);
    const text = usableTranscript(Array.isArray(out) ? out.map((o) => o.text).join(" ") : out.text);
    if (!text) { say("I couldn't hear that, try again"); return; }
    input.value = (input.value ? input.value + " " : "") + text;
    input.focus();
    say("Check the text, change it if needed, then press Send. Nothing is sent until you do.");
  } catch (e) {
    say("Voice typing is not available right now. You can keep typing.");
  } finally {
    busy = false;
    mic.disabled = false;
  }
}

mic.addEventListener("click", async () => {
  if (busy) return;
  if (rec) { finish(false); return; }
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.AudioWorklet) {
    say("Voice typing is not supported on this device. You can keep typing."); return;
  }
  mic.disabled = true;
  try {
    const loading = loadModel();  // starts on the first tap; recording does not wait for it
    loading.catch(() => say("The speech model could not be loaded. You can keep typing."));
    await startRecording();
    mic.classList.add("on");
    meter.hidden = false;
    if (!status.textContent.startsWith("Loading")) say("Listening… tap again to stop (20 seconds at most).");
  } catch (e) {
    say(e && e.name === "NotAllowedError"
      ? "The microphone is blocked. Allow it in the browser, or keep typing."
      : "Could not use the microphone. You can keep typing.");
  }
  mic.disabled = false;
});

// ---------------------------------------------------------------- read aloud (local voices only)

const synth = window.speechSynthesis;
function voiceFor(code) {
  if (!synth) return null;
  return synth.getVoices().find((v) => v.localService && v.lang.toLowerCase().replace("_", "-").startsWith(code)) || null;
}

function decorate(bubble) {
  if (bubble.dataset.voice || !bubble.classList.contains("agent")) return;
  bubble.dataset.voice = "1";
  const textNode = Array.from(bubble.childNodes).find((n) => n.nodeType === 3);
  if (!textNode) return;
  const text = textNode.textContent;
  const code = scriptLang(text);
  const b = el("button", { type: "button", class: "speak", "aria-label": "Read this aloud", title: "Read aloud" }, "🔊");
  b.hidden = !voiceFor(code);
  b.addEventListener("click", () => {
    const v = voiceFor(code);
    if (!v) return;
    synth.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.voice = v; u.lang = v.lang;
    synth.speak(u);
  });
  bubble.querySelector(".at") ? bubble.querySelector(".at").prepend(b) : bubble.appendChild(b);
}
function decorateAll() { thread.querySelectorAll(".b.agent").forEach(decorate); }
function refreshSpeakers() {
  thread.querySelectorAll(".speak").forEach((b) => {
    const bubble = b.closest(".b");
    const t = Array.from(bubble.childNodes).find((n) => n.nodeType === 3);
    b.hidden = !(t && voiceFor(scriptLang(t.textContent)));
  });
}
if (synth) {
  new MutationObserver(decorateAll).observe(thread, { childList: true });
  synth.addEventListener("voiceschanged", refreshSpeakers);
  decorateAll();
}
