"""
sites/http/session.py — The http domain's SessionAdapter, its client, and its preflight.

`open()` returns an `HttpClient`: the base URL, the timeout, and the last
response. That is the whole of the domain's state. Requests are one-shot
(`urllib.request`), so there is no connection to hold and nothing for
`close()` to flush.

Two choices worth spelling out:

**Any status is an answer.** urllib raises `HTTPError` for 4xx and 5xx; here
that is caught and becomes a response like any other. Whether a 404 is right is
`http_assert_status`'s call — a request step that failed on it would make every
"this must be gone" check impossible to write.

**Redirects are not followed.** A 302 is reported as a 302 with its
`Location`, so a workflow can check a redirect rather than whatever answered
at the end of it.
"""

from __future__ import annotations

import json
import logging
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from http.client import HTTPException
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

#: Marks a body that did not parse as JSON, distinct from a JSON `null`.
NOT_JSON = object()


@dataclass
class HttpResponse:
    """One answer: what was asked, the status, and the body as text and as JSON."""

    method: str
    url: str
    status: int
    headers: dict = field(default_factory=dict)
    text: str = ""
    #: The parsed body, or NOT_JSON when the text is empty or not JSON.
    body: object = NOT_JSON

    @property
    def is_json(self) -> bool:
        return self.body is not NOT_JSON


class HttpRequestError(Exception):
    """A request that produced no answer: unreachable host, timeout, broken URL."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Hands a 3xx back as an answer instead of following it."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def base_url_problem(base_url: str) -> str:
    """What is wrong with a base URL, or "" when it can be used."""
    from stepper.sites.http.config import BASE_URL_VAR

    if not base_url:
        return f"{BASE_URL_VAR} is not set, so there is no app to send requests to"
    try:
        parts = urlsplit(base_url)
    except ValueError as exc:
        return f"{BASE_URL_VAR}={base_url!r} is not a URL: {exc}"
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return (f"{BASE_URL_VAR}={base_url!r} is not an http(s) URL "
                f"(for example http://127.0.0.1:3000)")
    if parts.query or parts.fragment:
        return f"{BASE_URL_VAR}={base_url!r} must not carry a query or a fragment"
    return ""


def _parse(text: str) -> object:
    if not text.strip():
        return NOT_JSON
    try:
        return json.loads(text)
    except ValueError:
        return NOT_JSON


class HttpClient:
    """
    The handle every http action receives.

    `settings_error` is set when the settings could not be loaded; the request
    action reports it instead of sending anything, so the message names the
    step rather than surfacing as a crash while the session opens.
    """

    def __init__(self, base_url: str, timeout_s: float, settings_error: str = ""):
        self.base_url = base_url
        self.timeout_s = timeout_s
        self.settings_error = settings_error
        self.last: HttpResponse | None = None
        self._opener = urllib.request.build_opener(_NoRedirect())

    def url_for(self, path: str) -> str:
        return self.base_url + path

    def send(self, method: str, path: str, body: bytes | None = None) -> HttpResponse:
        """
        Send one request and keep its answer as `last`.

        Raises HttpRequestError when no answer arrived. `last` is cleared first,
        so a check after a failed request can never read the one before it.
        """
        self.last = None
        url = self.url_for(path)
        headers = {"Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            request = urllib.request.Request(url, data=body, headers=headers, method=method)
        except ValueError as exc:
            raise HttpRequestError(f"{method} {url}: not a valid URL: {exc}") from exc

        try:
            with self._opener.open(request, timeout=self.timeout_s) as answer:
                response = self._read(method, url, answer.status, answer)
        except urllib.error.HTTPError as answer:
            # 4xx, 5xx and the 3xx _NoRedirect handed back: answers, not failures.
            with answer:
                response = self._read(method, url, answer.code, answer)
        except urllib.error.URLError as exc:
            raise HttpRequestError(f"{method} {url}: {exc.reason}") from exc
        except (TimeoutError, socket.timeout) as exc:
            raise HttpRequestError(
                f"{method} {url}: no answer within {self.timeout_s:g}s") from exc
        except (HTTPException, OSError, ValueError) as exc:
            raise HttpRequestError(f"{method} {url}: {type(exc).__name__}: {exc}") from exc

        self.last = response
        logger.info(f"http: {method} {url} -> {response.status}")
        return response

    @staticmethod
    def _read(method: str, url: str, status: int, answer) -> HttpResponse:
        raw = answer.read()
        charset = answer.headers.get_content_charset() or "utf-8"
        try:
            text = raw.decode(charset, errors="replace")
        except LookupError:
            text = raw.decode("utf-8", errors="replace")
        return HttpResponse(method=method, url=url, status=status,
                            headers=dict(answer.headers.items()),
                            text=text, body=_parse(text))


class HttpSession:
    """Builds the HttpClient every http action receives; there is nothing to close."""

    domain = "http"

    def __init__(self, cfg=None, settings=None, test_reporter=None, *, shared=None):
        # `settings` is the run's; the http domain reads its own, as db does.
        self._client: HttpClient | None = None

    async def open(self) -> HttpClient:
        from stepper.sites.http.config import load_settings

        try:
            own = load_settings()
        except ValueError as exc:
            self._client = HttpClient("", 10, settings_error=str(exc))
        else:
            self._client = HttpClient(own.base_url, own.timeout_s)
        return self._client

    async def close(self) -> None:
        self._client = None


def http_preflight(cfg=None, settings=None) -> list[str]:
    """
    What would certainly stop every request, checked before the run starts.

    A base URL that is set but is not an http(s) URL, and a timeout that is not
    a positive number, are reported here. A base URL that is not set at all is
    left to `http_request`, whose failure names the step and the variable:
    the spec asks that step to fail rather than the run to be refused.
    """
    from stepper.sites.http.config import load_settings

    try:
        own = load_settings()
    except ValueError as exc:
        return [str(exc)]
    if not own.base_url:
        return []
    problem = base_url_problem(own.base_url)
    return [problem] if problem else []
