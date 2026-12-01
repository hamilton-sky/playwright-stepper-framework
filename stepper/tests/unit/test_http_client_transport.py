"""
The http domain's client sends through the shared transport.

Three defects the http domain's own urllib code had, and BrightSky's transport
had already fixed, are held here against `HttpClient`:

- a 4xx/5xx whose chunked body breaks mid-read let `IncompleteRead` escape
  `HttpClient.send` — now it is an `HttpRequestError`, which fails the step;
- a request to 127.0.0.1 went through `HTTP_PROXY` — now loopback goes direct;
- the body was read without a cap — now an oversized one fails the request.

The transport itself is covered in test_brightsky_client.py; these tests are
about the http domain using it.
"""
from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from stepper.engine.interfaces import ExecutionContext, StepConfig
from stepper.engine.transport import TransportResponse, UrllibTransport
from stepper.domains.http.actions import HttpActions
from stepper.domains.http.session import HttpClient, HttpRequestError, HttpSession


class _Backend(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        status = int(query.get("status", ["200"])[0])
        if url.path == "/broken-chunked":
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(b"5\r\n{\"a\":\r\nZZ")   # a bad chunk size, then hang up
            self.wfile.flush()
            self.close_connection = True
            return
        n = int(query.get("n", ["2"])[0])
        body = b"[]" if url.path == "/items" else b'"' + b"a" * (n - 2) + b'"'
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        return


@pytest.fixture
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Backend)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def dead_proxy(monkeypatch):
    """Every proxy variable points at a port nothing listens on; no bypass list."""
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
        monkeypatch.setenv(name.lower(), "http://127.0.0.1:9")
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize("status", [200, 404, 500])
def test_a_broken_chunked_body_is_a_request_error_not_an_escape(server, status):
    client = HttpClient(server)
    with pytest.raises(HttpRequestError, match="bad HTTP response"):
        client.send("GET", f"/broken-chunked?status={status}")
    assert client.last is None


async def test_a_broken_error_body_fails_the_request_step(server):
    client = HttpClient(server)
    step = StepConfig(action="http_request", description="broken",
                      extra={"method": "GET", "path": "/broken-chunked?status=500"})
    result = await HttpActions.HttpRequestAction().execute(client, step, None, ExecutionContext())
    assert result.status == "failed"
    assert "http_request" in result.error and "bad HTTP response" in result.error


def test_loopback_requests_skip_the_proxy(server, dead_proxy):
    response = HttpClient(server).send("GET", "/items")
    assert response.status == 200 and response.body == []


def test_a_body_over_the_cap_fails_the_request(server):
    client = HttpClient(server, transport=UrllibTransport(max_body=16))
    assert client.send("GET", "/sized?n=16").status == 200
    with pytest.raises(HttpRequestError, match="larger than 16 bytes"):
        client.send("GET", "/sized?n=17")


class _Recording:
    """A stub transport: records what was sent and answers from a script."""

    def __init__(self, answer):
        self.answer = answer
        self.sent: list[tuple] = []

    def send(self, method, url, headers, body, timeout):
        self.sent.append((method, url, headers, body, timeout))
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer


def test_the_transport_is_injected_and_receives_the_request():
    stub = _Recording(TransportResponse(status=201, body=b'{"id": 7}',
                                        headers={"Content-Type": "application/json"}))
    client = HttpClient("http://api.test", 3.5, transport=stub)

    response = client.send("POST", "/items", b'{"t": 1}', headers={"X-Trace": "abc"})

    assert (response.status, response.body) == (201, {"id": 7})
    method, url, headers, body, timeout = stub.sent[0]
    assert (method, url, body, timeout) == ("POST", "http://api.test/items", b'{"t": 1}', 3.5)
    assert headers == {"Accept": "application/json", "Content-Type": "application/json",
                       "X-Trace": "abc"}


def test_a_timeout_names_the_wait():
    client = HttpClient("http://api.test", 2, transport=_Recording(TimeoutError("timed out")))
    with pytest.raises(HttpRequestError, match="no answer within 2s"):
        client.send("GET", "/slow")


def test_the_charset_from_content_type_decodes_the_body():
    stub = _Recording(TransportResponse(status=200, body='"café"'.encode("latin-1"),
                                        charset="latin-1"))
    assert HttpClient("http://api.test", transport=stub).send("GET", "/").body == "café"


async def test_the_session_hands_its_transport_to_the_client(monkeypatch):
    monkeypatch.setenv("STEPPER_HTTP_BASE_URL", "http://api.test")
    stub = _Recording(TransportResponse(status=204, body=b""))
    client = await HttpSession(transport=stub).open()
    assert client.send("DELETE", "/items/1").status == 204
    assert stub.sent[0][1] == "http://api.test/items/1"


def test_a_malformed_base_url_is_judged_once_when_the_client_is_built():
    assert "is not an http(s) URL" in HttpClient("ftp://x").settings_error
    assert "is not set" in HttpClient("").settings_error
    assert HttpClient("http://127.0.0.1:1").settings_error == ""
