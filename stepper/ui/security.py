"""The one gate every request of the local UI passes: host, cookie, origin, headers."""
from __future__ import annotations

import logging
import secrets
import threading
import time
from http.cookies import SimpleCookie
from typing import Callable
from urllib.parse import parse_qsl, urlencode

COOKIE = "stepper_ui"
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self'; style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    ),
    "X-Content-Type-Options": "nosniff",
    # same-origin, not no-referrer: under no-referrer a browser sends
    # `Origin: null` on every form POST, and the origin check below then
    # refuses each Run, Stop and Quit. same-origin still sends nothing to
    # another site.
    "Referrer-Policy": "same-origin",
}

log = logging.getLogger("stepper.ui.security")


class CodeBook:
    """Single-use, short-lived codes that trade a URL for the session cookie."""

    def __init__(self, ttl_s: float = 120, clock: Callable[[], float] = time.monotonic):
        self._ttl = ttl_s
        self._clock = clock
        self._codes: dict[str, float] = {}
        self._lock = threading.Lock()

    def mint(self) -> str:
        code = secrets.token_urlsafe(32)
        with self._lock:
            self._codes[code] = self._clock()
        return code

    def redeem(self, code: str) -> bool:
        now = self._clock()
        with self._lock:
            # drop what has expired, then look for the code in constant time
            self._codes = {c: t for c, t in self._codes.items() if now - t < self._ttl}
            found = None
            for known in self._codes:
                if secrets.compare_digest(known.encode(), code.encode()):
                    found = known
            if found is None:
                return False
            del self._codes[found]
            return True


class LocalOnly:
    """Pure-ASGI middleware: refuses anything that is not our own browser tab."""

    def __init__(self, app, *, port: int, token: str, codes: CodeBook):
        self.app = app
        self.token = token
        self.codes = codes
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        self.origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":
            await send({"type": "websocket.close", "code": 1008})
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {k.lower() for k, _ in headers}
                for name, value in SECURITY_HEADERS.items():
                    if name.lower().encode() not in present:
                        headers.append((name.lower().encode(), value.encode()))
                message = {**message, "headers": headers}
            await send(message)

        method, path = scope["method"], scope["path"]
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}

        if headers.get("host") not in self.hosts:
            await self._refuse(scope, receive, send_with_headers, 400, "bad host",
                               "Bad request: this server only answers on its own address.")
            return

        if method == "GET":
            query = parse_qsl(scope["query_string"].decode("latin-1"), keep_blank_values=True)
            codes = [v for k, v in query if k == "code"]
            if codes and any(self.codes.redeem(c) for c in codes):
                rest = urlencode([(k, v) for k, v in query if k != "code"])
                location = path + ("?" + rest if rest else "")
                await send_with_headers({"type": "http.response.start", "status": 303, "headers": [
                    (b"location", location.encode("latin-1")),
                    (b"set-cookie",
                     f"{COOKIE}={self.token}; HttpOnly; Path=/; SameSite=Strict".encode()),
                    (b"content-length", b"0"),
                ]})
                await send_with_headers({"type": "http.response.body", "body": b""})
                return
            if codes:
                await self._refuse(scope, receive, send_with_headers, 403, "spent or unknown code",
                                   "Forbidden. Open Stepper from `stepper ui --open`.")
                return

        jar = SimpleCookie()
        try:
            jar.load(headers.get("cookie", ""))
        except Exception:  # a malformed Cookie header is just "no cookie"
            jar = SimpleCookie()
        morsel = jar.get(COOKIE)
        given = morsel.value if morsel else ""
        if not secrets.compare_digest(given.encode(), self.token.encode()):
            await self._refuse(scope, receive, send_with_headers, 403, "no valid cookie",
                               "Forbidden. Open Stepper from `stepper ui --open`.")
            return

        if method in UNSAFE_METHODS and headers.get("origin") not in self.origins:
            await self._refuse(scope, receive, send_with_headers, 403, "bad origin",
                               "Forbidden: this request did not come from the Stepper page.")
            return

        await self.app(scope, receive, send_with_headers)

    async def _refuse(self, scope, receive, send, status: int, reason: str, text: str):
        from starlette.responses import PlainTextResponse

        log.info("refused %s %s: %s", scope["method"], scope["path"], reason)
        await PlainTextResponse(text, status_code=status)(scope, receive, send)
