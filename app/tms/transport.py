"""The real HTTP transport, on the standard library so no dependency is needed."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from app.tms.models import Request, Response, TransportError


class UrllibTransport:
    def __init__(self, base_url: str) -> None:
        self._base = base_url.rstrip("/")

    def __call__(self, req: Request) -> Response:
        data = None if req.json is None else json.dumps(req.json).encode()
        http = urllib.request.Request(self._base + req.path, data=data, method=req.method)
        for k, v in {**req.headers, "Content-Type": "application/json"}.items():
            http.add_header(k, v)
        try:
            with urllib.request.urlopen(http, timeout=req.timeout) as r:  # noqa: S310
                return Response(r.status, dict(r.headers), _body(r.read()))
        except urllib.error.HTTPError as e:
            return Response(e.code, dict(e.headers), _body(e.read()))
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
            raise TransportError("no response from the TMS") from None  # never echo the URL or headers


def _body(raw: bytes) -> Any:
    try:
        return json.loads(raw)
    except ValueError:
        return None
