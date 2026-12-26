"""
engine/transport.py — One HTTP request, sent with the standard library.

Shared by every client in the tree that talks HTTP: BrightSky's backend client
(stepper/brightsky/client.py) and the http domain's `HttpClient`
(stepper/domains/http/session.py). Each takes a `Transport` in its constructor,
so a test hands in a stub and neither client knows urllib is underneath.

Before this module existed BrightSky had its own copy and the http domain had
another, and the second had three defects the first had already fixed:

- **A broken body on an error status escaped as `IncompleteRead`.** urllib
  raises `HTTPError` for a 4xx/5xx; reading that error's body happens inside
  the `except` handler, so an `HTTPException` raised there skipped every
  sibling clause. Here the whole exchange sits in an outer `try`, and any
  malformed or cut-off response becomes an `OSError`.
- **Loopback requests went through `HTTP_PROXY`.** A proxy cannot reach the
  caller's 127.0.0.1, so a test against a local app failed in any environment
  that sets one. Loopback hosts use an opener with no proxy handler.
- **No cap on the body.** A runaway endpoint could fill memory. A body larger
  than `max_body`, or shorter than its Content-Length, is a failed response.

The contract every caller relies on: **an HTTP status is an answer, never an
exception** (4xx, 5xx and 3xx alike — redirects are not followed), and **a
response that could not be had raises `OSError`** (`URLError` and
`TimeoutError` are both OSErrors). An invalid URL raises `ValueError`.
"""

from __future__ import annotations

import http.client
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import urlsplit

__all__ = [
    "LOOPBACK_HOSTS", "MAX_BODY", "Transport", "TransportResponse", "UrllibTransport",
]

#: Hosts that are always the caller's own machine, so never sent via a proxy.
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

#: The largest response body read by default, in bytes.
MAX_BODY = 4 * 1024 * 1024


@dataclass(frozen=True)
class TransportResponse:
    """What came back: the status, the raw body, and the response headers."""

    status: int
    body: bytes
    headers: dict[str, str] = field(default_factory=dict)
    #: The charset named by Content-Type, or None when it names none.
    charset: str | None = None
    #: Every header in order. `headers` keeps only the last of one sent twice.
    header_list: tuple[tuple[str, str], ...] = ()


class Transport(Protocol):
    def send(self, method: str, url: str, headers: dict[str, str],
             body: bytes | None, timeout: float) -> TransportResponse:
        """Send one request. An HTTP status of any kind is returned; a network
        failure or a malformed response raises OSError."""
        ...


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Hands a 3xx back as an answer instead of following it.

    Following would also forward an Authorization header to wherever the
    Location points, on any host and scheme — urllib does not strip it."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ARG002
        return None


class UrllibTransport:
    """The default transport. Loopback hosts bypass environment proxies;
    every other host uses urllib's default handlers."""

    def __init__(self, max_body: int = MAX_BODY) -> None:
        self._max_body = max_body
        self._direct = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                                   _NoRedirect)
        self._default = urllib.request.build_opener(_NoRedirect)

    def send(self, method: str, url: str, headers: dict[str, str],
             body: bytes | None, timeout: float) -> TransportResponse:
        opener = self._direct if urlsplit(url).hostname in LOOPBACK_HOSTS else self._default
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            try:
                with opener.open(request, timeout=timeout) as response:
                    return self._answer(response.status, response)
            except urllib.error.HTTPError as err:
                # HTTPError is an OSError too; an error status is an answer, not a failure.
                with err:
                    return self._answer(err.code, err)
        except http.client.HTTPException as err:
            # Outer try: a broken error body, read in the handler above, lands here too.
            # A malformed or cut-off response is a network failure to the caller.
            raise OSError(f"bad HTTP response: {type(err).__name__}") from err

    def _answer(self, status: int, response: Any) -> TransportResponse:
        body = _read_capped(response, self._max_body)
        headers = response.headers
        return TransportResponse(
            status=status, body=body,
            headers=dict(headers.items()) if headers is not None else {},
            charset=headers.get_content_charset() if headers is not None else None,
            header_list=tuple(headers.items()) if headers is not None else (),
        )


def _read_capped(response: Any, max_body: int) -> bytes:
    """Read at most `max_body` bytes; a longer body, or one shorter than its
    Content-Length, raises OSError (a failed response)."""
    body = response.read(max_body + 1)
    if len(body) > max_body:
        raise OSError(f"response body is larger than {max_body} bytes")
    # http.client counts down `length` (None when chunked or unsized) and returns a
    # short read without error when the connection closes early.
    missing = getattr(response, "length", None)
    if isinstance(missing, int) and missing > 0:
        raise OSError(f"response body is shorter than its Content-Length by {missing} bytes")
    return body
