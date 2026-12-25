"""Call your own verified number once: it says a sentence, takes one spoken reply and one key press.

Run it yourself (the keys come from the environment; nothing is stored or committed):

    ! TWILIO_ACCOUNT_SID=AC... TWILIO_AUTH_TOKEN=... TWILIO_VOICE_FROM=+1... \
      uv run python scripts/call_test.py --to +91XXXXXXXXXX

It starts a small web server on this machine and opens a temporary public address for it with `cloudflared`
(or pass `--public-url https://... ` if you already have a tunnel to this port). Twilio fetches the call's script from
that address and posts the replies back to it. Every request is checked against Twilio's signature. On a trial
account the number must be verified in the Twilio console, and the call begins with Twilio's own "press any key"
announcement before the sentence. This is a test of the phone line only: it prints what it heard on your terminal.
The application itself never logs speech text or phone numbers.
"""

# ruff: noqa: E501
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from xml.sax.saxutils import escape

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # run from anywhere: find the app package

from app.chat.whatsapp import verify_signature  # noqa: E402

API = "https://api.twilio.com/2010-04-01/Accounts/{sid}/Calls"


def twiml_hello(base: str) -> str:
    return (
        "<Response>"
        "<Say language='en-IN'>Hello. This is a test call from the delivery rescue project. "
        "There is no delivery, and nothing will be booked.</Say>"
        f"<Gather input='speech' action='{escape(base)}/speech' method='POST' language='en-IN' "
        "speechTimeout='auto' timeout='8'>"
        "<Say language='en-IN'>After the tone, say one short sentence, for example: I want it tomorrow evening.</Say>"
        "</Gather>"
        f"<Redirect method='POST'>{escape(base)}/keypad</Redirect>"
        "</Response>"
    )


def twiml_keypad(base: str, heard: str) -> str:
    gather = (
        f"<Gather input='dtmf' numDigits='1' action='{escape(base)}/key' method='POST' timeout='10'>"
        "<Say language='en-IN'>Thank you. Now press the number 5 on your keypad.</Say></Gather>"
    )
    return f"<Response><Say language='en-IN'>{heard}</Say>{gather}<Hangup/></Response>"


def twiml_bye(said: str) -> str:
    return f"<Response><Say language='en-IN'>{said} Goodbye.</Say><Hangup/></Response>"


class Test:
    def __init__(self, token: str, public: str) -> None:
        self.token, self.public = token, public.rstrip("/")
        self.speech: str | None = None
        self.key: str | None = None
        self.seen: set[str] = set()
        self.done = threading.Event()
        self.refused = 0
        self.allow_unsigned = (
            False  # --allow-unsigned: to find out why Twilio sent no signature; never for real use
        )


def handler(t: Test) -> type[BaseHTTPRequestHandler]:
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a: object) -> None:  # no access log: it would hold numbers
            pass

        def do_GET(self) -> None:  # lets the script check that the public address reaches this server
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")

        def do_POST(self) -> None:
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8", "replace")
            params = dict(urllib.parse.parse_qsl(raw, keep_blank_values=True))
            sig = self.headers.get("X-Twilio-Signature", "")
            host = self.headers.get("Host", "")
            urls = [t.public + self.path, f"https://{host}{self.path}", f"http://{host}{self.path}"]
            hit = next(
                (i for i, u in enumerate(urls) if sig and verify_signature(t.token, u, params, sig)), -1
            )
            good = hit >= 0
            print(
                f"  Twilio asked for {self.path}: signature {'ok' if good else 'REFUSED'}"
                f" (address matches: {host == t.public.removeprefix('https://')}, fields: {len(params)}, "
                f"signature sent: {bool(sig)}, matched form: {hit})",
                flush=True,
            )
            if not good:
                print(
                    "    header names:",
                    ", ".join(sorted(self.headers.keys())),
                    "\n    field names:",
                    ", ".join(sorted(params)),
                    "\n    user agent:",
                    self.headers.get("User-Agent", ""),
                    "| cf-worker:",
                    self.headers.get("Cf-Worker", ""),
                    flush=True,
                )  # names only, never values
                t.refused += 1
                if t.allow_unsigned:
                    print(
                        "    DIAGNOSIS ONLY: answering an unsigned request anyway (--allow-unsigned)",
                        flush=True,
                    )
                else:
                    self.send_response(403)
                    self.end_headers()
                    return
            if self.path == "/speech":
                t.speech = params.get("SpeechResult", "")
                conf = params.get("Confidence", "?")
                body = twiml_keypad(t.public, "I heard you." if t.speech else "I did not catch that.")
                print(f"  spoken reply: {t.speech!r} (confidence {conf})")
            elif self.path == "/keypad":
                body = twiml_keypad(t.public, "I did not hear a spoken reply.")
            elif self.path == "/key":
                t.key = params.get("Digits", "")
                print(f"  key press: {t.key!r}")
                body = twiml_bye("I got your key press." if t.key else "I did not get a key press.")
                t.done.set()
            else:
                body = twiml_hello(t.public)
            data = body.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/xml")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return H


def tunnel(port: int, kind: str = "cloudflared") -> tuple[subprocess.Popen[str], str]:
    if kind == "ssh":  # localhost.run: needs only ssh
        cmd = ["ssh", "-o", "StrictHostKeyChecking=no", "-R", f"80:localhost:{port}", "nokey@localhost.run"]
        pattern = r"https://[a-z0-9.-]+\.lhr\.life"
        out, err = subprocess.PIPE, subprocess.STDOUT
    else:
        cmd = ["cloudflared", "tunnel", "--url", f"http://localhost:{port}"]
        pattern = r"https://[a-z0-9-]+\.trycloudflare\.com"
        out, err = subprocess.DEVNULL, subprocess.PIPE
    p = subprocess.Popen(cmd, stdout=out, stderr=err, text=True)  # noqa: S603
    stream = p.stdout if kind == "ssh" else p.stderr
    assert stream is not None
    deadline = time.time() + 40
    for line in stream:
        m = re.search(pattern, line)
        if m:
            return p, m.group(0)
        if time.time() > deadline:
            break
    p.terminate()
    raise SystemExit(
        "could not open a temporary public address (is cloudflared installed?). Use --public-url."
    )


def wait_until_reachable(public: str, seconds: int = 90) -> None:
    """A new temporary address takes a little while to be found by everyone else: do not call before it is."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(public + "/ping", timeout=5) as r:  # noqa: S310
                if r.status == 200:
                    return
        except OSError:
            pass
        time.sleep(2)
    raise SystemExit("the public address does not reach this machine yet; try again, or pass --public-url")


def place_call(sid: str, token: str, to: str, from_: str, url: str) -> str:
    body = urllib.parse.urlencode({"To": to, "From": from_, "Url": url}).encode()
    auth = "Basic " + base64.b64encode(f"{sid}:{token}".encode()).decode()
    req = urllib.request.Request(API.format(sid=sid) + ".json", data=body, headers={"Authorization": auth})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:  # noqa: S310
            return str(json.loads(r.read())["sid"])
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Twilio refused the call: HTTP {e.code} {e.read().decode()[:300]}") from None


def call_status(sid: str, token: str, call: str) -> str:
    auth = "Basic " + base64.b64encode(f"{sid}:{token}".encode()).decode()
    req = urllib.request.Request(API.format(sid=sid) + f"/{call}.json", headers={"Authorization": auth})
    with urllib.request.urlopen(req, timeout=20) as r:  # noqa: S310
        d = json.loads(r.read())
    return f"{d.get('status')} ({d.get('duration')} s)"


def env(*names: str) -> str:
    """The first of these environment variables that is set (the usual names, then the ones in your .env)."""
    for n in names:
        if os.environ.get(n):
            return os.environ[n].strip()
    return ""


def which(*names: str) -> str:
    """Which of these names holds a value, with the value's length and first two characters, never the value."""
    present = [n for n in names if os.environ.get(n)]
    if not present:
        return "none"
    return "; ".join(
        f"{n} ({len(os.environ[n].strip())} characters, starts {os.environ[n].strip()[:2]})" for n in present
    )


def notifications(sid: str, token: str, call: str) -> str:
    """Twilio's own account of what went wrong on the call (error codes and text), for the terminal."""
    auth = "Basic " + base64.b64encode(f"{sid}:{token}".encode()).decode()
    url = API.format(sid=sid) + f"/{call}/Notifications.json"
    req = urllib.request.Request(url, headers={"Authorization": auth})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:  # noqa: S310
            items = json.loads(r.read()).get("notifications", [])
    except OSError as e:
        return f"could not read them ({type(e).__name__})"
    return (
        "; ".join(
            f"{n.get('error_code')}: {urllib.parse.unquote(n.get('message_text', ''))[:200]}" for n in items
        )
        or "none"
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--to", required=True, help="your verified number, like +91XXXXXXXXXX")
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument(
        "--allow-unsigned", action="store_true", help="diagnosis only: answer unsigned requests too"
    )
    ap.add_argument("--tunnel", choices=["cloudflared", "ssh"], default="cloudflared")
    ap.add_argument("--public-url", help="a public https address that reaches this machine's port")
    a = ap.parse_args()
    sid = env("TWILIO_ACCOUNT_SID", "Account_SID", "ACCOUNT_SID")
    token = env("TWILIO_AUTH_TOKEN", "AUTH_TOKEN", "Auth_Token")
    from_ = env("TWILIO_VOICE_FROM", "phone_number", "PHONE_NUMBER", "TWILIO_PHONE_NUMBER")
    if not (sid and token and from_):
        missing = [
            n for n, v in (("account sid", sid), ("auth token", token), ("from number", from_)) if not v
        ]
        near = sorted(
            k for k in os.environ if re.search(r"twilio|sid|token|secret|auth|phone|number", k, re.I)
        )
        raise SystemExit(  # names only, never values
            "not found in the environment: "
            + ", ".join(missing)
            + "\nnames that look related here: "
            + (", ".join(near) or "none")
        )
    print("account sid  :", which("TWILIO_ACCOUNT_SID", "Account_SID", "ACCOUNT_SID"), "-> the first is used")
    print("auth token   :", which("TWILIO_AUTH_TOKEN", "AUTH_TOKEN", "Auth_Token"), "-> the first is used")
    print("from number  :", which("TWILIO_VOICE_FROM", "phone_number", "PHONE_NUMBER", "TWILIO_PHONE_NUMBER"))
    test = Test(token, "")
    proc: subprocess.Popen[str] | None = None
    public = a.public_url
    if not public:
        proc, public = tunnel(a.port, a.tunnel)
    test.public = public.rstrip("/")
    test.allow_unsigned = a.allow_unsigned
    server = HTTPServer(("127.0.0.1", a.port), handler(test))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print("Checking that Twilio will be able to reach this machine...", flush=True)
    wait_until_reachable(test.public)
    time.sleep(15)  # other networks learn a new address a little after this one does
    print("Calling your number now (answer it)...", flush=True)
    call = place_call(sid, token, a.to, from_, test.public + "/hello")
    ok = test.done.wait(timeout=100)
    time.sleep(3)
    print(f"call status: {call_status(sid, token, call)}")
    print(f"Twilio's notes on the call: {notifications(sid, token, call)}")
    print(f"signature refusals: {test.refused}")
    print(
        "RESULT: "
        + ("rang, spoke and read the key press" if ok and test.key else "the call did not finish; see above")
    )
    server.shutdown()
    if proc:
        proc.terminate()
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
