"""
domains/http/session.py — The http domain's SessionAdapter, its client, and its preflight.

`open()` returns an `HttpClient`: the base URL, the timeout, and the last
response. That is the whole of the domain's state. Requests are one-shot, so
there is no connection to hold and nothing for `close()` to flush.

Two choices worth spelling out:

**Any status is an answer.** urllib raises `HTTPError` for 4xx and 5xx; here
that is caught and becomes a response like any other. Whether a 404 is right is
`http_assert_status`'s call — a request step that failed on it would make every
"this must be gone" check impossible to write.

**Redirects are not followed.** A 302 is reported as a 302 with its
`Location`, so a workflow can check a redirect rather than whatever answered
at the end of it.

Both rules, and the proxy bypass for loopback and the cap on the body, belong
to the shared transport in stepper/engine/transport.py — the one BrightSky's
client uses too.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

from stepper.engine.transport import Transport, TransportResponse, UrllibTransport
from stepper.domains.http.config import Settings, base_url_problem

__all__ = [
    "NOT_JSON", "ApiResponse", "HttpClient", "HttpRequestError", "HttpSession",
    "base_url_problem", "http_preflight",
]

logger = logging.getLogger(__name__)

#: Marks a body that did not parse as JSON, distinct from a JSON `null`.
NOT_JSON = object()


@dataclass
class ApiResponse:
    """One answer: what was asked, the status, and the body as text and as JSON.

    Named for the app's API rather than `HttpResponse`, which is the name
    stepper/brightsky/client.py exports for the transport's raw answer."""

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


def _parse(text: str) -> object:
    if not text.strip():
        return NOT_JSON
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        return NOT_JSON


def _decode(answer: TransportResponse) -> str:
    try:
        return answer.body.decode(answer.charset or "utf-8", errors="replace")
    except LookupError:                     # a charset Python does not know
        return answer.body.decode("utf-8", errors="replace")


class HttpClient:
    """
    The handle every http action receives.

    `settings_error` says why no request can be sent — settings that did not
    load, or a base URL that is unset or malformed. It is worked out once,
    here, and `http_request` reports it instead of sending anything, so the
    message names the step rather than surfacing as a crash while the session
    opens.

    The `transport` does the sending (stepper/engine/transport.py); a test
    passes a stub. It decides the rules every answer follows: any status is
    an answer, redirects are not followed, loopback skips the proxy, and the
    body is capped.
    """

    def __init__(self, base_url: str, timeout_s: float = Settings.timeout_s,
                 settings_error: str = "", *, transport: Transport | None = None,
                 private: bool = False):
        self.base_url = base_url
        self.timeout_s = timeout_s
        self.settings_error = settings_error or base_url_problem(base_url)
        self.last: ApiResponse | None = None
        #: True in protected mode: no step may repeat what the app answered.
        self.private = private
        self._transport = transport if transport is not None else UrllibTransport()

    def url_for(self, path: str) -> str:
        return self.base_url + path

    def send(self, method: str, path: str, body: bytes | None = None,
             headers: dict[str, str] | None = None) -> ApiResponse:
        """
        Send one request and keep its answer as `last`.

        `headers` are added to the defaults and may override them. Raises
        HttpRequestError when no answer arrived. `last` is cleared first, so a
        check after a failed request can never read the one before it.
        """
        self.last = None
        url = self.url_for(path)
        sent = {"Accept": "application/json"}
        if body is not None:
            sent["Content-Type"] = "application/json"
        sent.update(headers or {})

        try:
            answer = self._transport.send(method, url, sent, body, self.timeout_s)
        except TimeoutError as exc:
            raise HttpRequestError(
                f"{method} {url}: no answer within {self.timeout_s:g}s") from exc
        except OSError as exc:
            # URLError carries the cause in .reason; a timeout inside it is still a timeout.
            reason = getattr(exc, "reason", None)
            if isinstance(reason, TimeoutError):
                raise HttpRequestError(
                    f"{method} {url}: no answer within {self.timeout_s:g}s") from exc
            raise HttpRequestError(f"{method} {url}: {reason if reason is not None else exc}") from exc
        except ValueError as exc:
            raise HttpRequestError(f"{method} {url}: not a valid request: {exc}") from exc

        text = _decode(answer)
        response = ApiResponse(method=method, url=url, status=answer.status,
                               headers=dict(answer.headers), text=text, body=_parse(text))
        self.last = response
        logger.info(f"http: {method} {url} -> {response.status}")
        return response


class HttpSession:
    """Builds the HttpClient every http action receives; there is nothing to close."""

    domain = "http"

    def __init__(self, cfg=None, settings=None, test_reporter=None, *, shared=None,
                 transport: Transport | None = None):
        self._approved = getattr(cfg, "approved", None)
        # `settings` is the run's; the http domain reads its own, as db does.
        self._client: HttpClient | None = None
        self._transport = transport

    async def open(self) -> HttpClient:
        from stepper.domains.http.config import load_settings

        if self._approved is not None:      # its address, whatever the environment says
            self._client = HttpClient(self._approved.base_url, transport=self._transport,
                                      private=True)
            return self._client
        try:
            own = load_settings()
        except ValueError as exc:
            self._client = HttpClient("", settings_error=str(exc), transport=self._transport)
        else:
            self._client = HttpClient(own.base_url, own.timeout_s, transport=self._transport)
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
    from stepper.domains.http.config import load_settings

    if getattr(cfg, "approved", None) is not None:
        return []
    try:
        own = load_settings()
    except ValueError as exc:
        return [str(exc)]
    if not own.base_url:
        return []
    problem = base_url_problem(own.base_url)
    return [problem] if problem else []
