// Pure audio helpers for voice typing. No network, no DOM: tested with node.
export const TARGET_RATE = 16000;
export const MAX_SECONDS = 20;
const FRAME_MS = 20;
const PAD_MS = 200;
const MIN_VOICED_MS = 300;
const MIN_PEAK_RMS = 0.01;

export function rms(frame) {
  if (!frame.length) return 0;
  let s = 0;
  for (let i = 0; i < frame.length; i++) s += frame[i] * frame[i];
  return Math.sqrt(s / frame.length);
}

// 0..1 for the level meter: about -50 dB to -6 dB mapped onto the bar.
export function meterLevel(frame) {
  const db = 20 * Math.log10(Math.max(rms(frame), 1e-5));
  return Math.min(1, Math.max(0, (db + 50) / 44));
}

// Mono Float32 at `rate` to 16 kHz. Averages the source samples under each output sample (a box filter),
// which is enough to avoid aliasing for speech going from 44.1 or 48 kHz down to 16 kHz.
export function resampleTo16k(input, rate) {
  if (rate === TARGET_RATE) return Float32Array.from(input);
  const ratio = rate / TARGET_RATE;
  const n = Math.floor(input.length / ratio);
  const out = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const a = i * ratio, b = Math.min(input.length, (i + 1) * ratio);
    const lo = Math.floor(a), hi = Math.max(lo + 1, Math.ceil(b));
    let s = 0, w = 0;
    for (let j = lo; j < hi && j < input.length; j++) {
      const wt = Math.min(j + 1, b) - Math.max(j, a);
      s += input[j] * wt; w += wt;
    }
    out[i] = w > 0 ? s / w : 0;
  }
  return out;
}

// Cut the silence from both ends. The threshold follows the room: a few times the quiet floor (the 10th
// percentile of frame loudness), never below a small absolute value, and at least 10% of the loudest frame.
export function trimSilence(samples, rate = TARGET_RATE) {
  const size = Math.round((rate * FRAME_MS) / 1000);
  const frames = [];
  for (let i = 0; i + size <= samples.length; i += size) frames.push(rms(samples.subarray(i, i + size)));
  if (!frames.length) return { samples: new Float32Array(0), voicedMs: 0, peak: 0 };
  const sorted = [...frames].sort((a, b) => a - b);
  const floor = sorted[Math.floor(sorted.length * 0.1)];
  const peak = sorted[sorted.length - 1];
  const limit = Math.max(0.008, floor * 3, peak * 0.1);
  let first = -1, last = -1, voiced = 0;
  frames.forEach((v, i) => {
    if (v >= limit) { if (first < 0) first = i; last = i; voiced++; }
  });
  if (first < 0) return { samples: new Float32Array(0), voicedMs: 0, peak };
  const pad = Math.round(PAD_MS / FRAME_MS);
  const from = Math.max(0, first - pad) * size, to = Math.min(frames.length, last + 1 + pad) * size;
  return { samples: samples.slice(from, to), voicedMs: voiced * FRAME_MS, peak };
}

// Decide whether there is anything worth transcribing. Silence is never sent to the model: it invents words.
export function judge(trimmed) {
  if (trimmed.peak < MIN_PEAK_RMS) return { ok: false, reason: "quiet" };
  if (trimmed.voicedMs < MIN_VOICED_MS) return { ok: false, reason: "empty" };
  return { ok: true, reason: "" };
}

// Which language a reply is written in, by script, so the right local voice can be chosen.
export function scriptLang(text) {
  if (/[஀-௿]/.test(text)) return "ta";
  if (/[ऀ-ॿ]/.test(text)) return "hi";
  if (/[ఀ-౿]/.test(text)) return "te";
  if (/[ಀ-೿]/.test(text)) return "kn";
  return "en";
}

// Whisper can return only punctuation or a stock phrase for near-silence.
export function usableTranscript(text) {
  const t = (text || "").trim();
  return /[\p{L}\p{N}]/u.test(t) ? t : "";
}
