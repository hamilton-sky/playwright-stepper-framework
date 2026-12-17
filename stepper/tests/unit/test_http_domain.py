"""
The http domain — requests to an app's API, and checks on what came back.

Modelled on test_db_domain.py. Every test that sends a request sends it to a
`http.server` on 127.0.0.1:0 run in a thread by this module, so the suite needs
no network and no app.

The rules these tests hold:

- `http_request` passes when an answer arrived, whatever its status. A 404 is
  the assertions' business, not the request's.
- A request that could not be sent (no base URL, a path without a leading `/`,
  an unreachable host, an unresolved `{{name}}`) fails the step and names
  `http_request`.
- A `json` body goes in the request body as JSON, never into the URL.
- The checks fail on the absent fact: no response yet, a body that is not JSON,
  a path that is not in the body.
"""
from __future__ import annotations

import json
import socket
import subprocess  # nosec B404 - the test starts child processes with argv lists
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from stepper.engine.actions.factory import ActionRegistry
from stepper.engine.interfaces import ExecutionContext, StepConfig
from stepper.engine.session import SessionAdapter
from stepper.domains.http.register import HTTP_DOMAIN
from stepper.domains.http.session import HttpSession, http_preflight

_REPO_ROOT = Path(__file__).resolve().parents[3]

_ITEMS = [{"id": 1, "title": "Write tests", "done": False, "tags": ["a", "b"]},
          {"id": 2, "title": "Ship it", "done": True, "tags": []}]


class _Handler(BaseHTTPRequestHandler):
    """A tiny API: /items (list, create), /items/<id>, /text, /empty, /echo."""

    received: list[dict] = []

    def log_message(self, *args):          # keep the pytest output clean
        return

    def _send(self, status: int, body, content_type="application/json") -> None:
        data = b"" if body is None else (
            body.encode() if isinstance(body, str) else json.dumps(body).encode())
        self.send_response(status)
        if body is not None:
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if data:
            self.wfile.write(data)

    def _record(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        type(self).received.append({
            "method": self.command, "path": self.path,
            "content_type": self.headers.get("Content-Type"), "body": raw,
        })
        return raw

    def do_GET(self):
        self._record()
        if self.path == "/items":
            return self._send(200, _ITEMS)
        if self.path.startswith("/items/"):
            wanted = self.path.rsplit("/", 1)[1]
            for item in _ITEMS:
                if str(item["id"]) == wanted:
                    return self._send(200, item)
            return self._send(404, {"error": f"no item {wanted}"})
        if self.path == "/text":
            return self._send(200, "hello, not json", "text/plain")
        if self.path == "/empty":
            return self._send(204, None)
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        raw = self._record()
        try:
            body = json.loads(raw or b"null")
        except ValueError:
            return self._send(400, {"error": "body is not JSON"})
        if not isinstance(body, dict) or not body.get("title"):
            return self._send(400, {"error": "title is required"})
        return self._send(201, {"id": 3, **body})

    def do_DELETE(self):
        self._record()
        return self._send(204, None)


@pytest.fixture(scope="module")
def server():
    """The API on a free loopback port, for the whole module."""
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def base_url(server, monkeypatch) -> str:
    """Points the domain at the test server, and forgets what earlier tests sent."""
    monkeypatch.setenv("STEPPER_HTTP_BASE_URL", server)
    monkeypatch.delenv("STEPPER_HTTP_TIMEOUT", raising=False)
    _Handler.received.clear()
    return server


@pytest.fixture
async def client(base_url):
    session = HttpSession()
    handle = await session.open()
    yield handle
    await session.close()


def _actions() -> dict:
    from stepper.domains.http.actions import HttpActions

    return {
        "http_request":       HttpActions.HttpRequestAction(),
        "http_assert_status": HttpActions.HttpAssertStatusAction(),
        "http_assert_json":   HttpActions.HttpAssertJsonAction(),
        "http_store":         HttpActions.HttpStoreAction(),
    }


async def _run(action_name, handle, context=None, **extra):
    step = StepConfig(action=action_name, description="an http step", extra=extra)
    return await _actions()[action_name].execute(
        handle, step, None, context if context is not None else ExecutionContext(), None)


def _closed_port() -> int:
    """A loopback port nothing listens on: bound, read, released."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ── The domain itself ─────────────────────────────────────────────────────────

def test_the_domain_declares_everything_from_its_own_folder():
    assert HTTP_DOMAIN.name == "http"
    assert HTTP_DOMAIN.session is HttpSession
    assert HTTP_DOMAIN.preflight is http_preflight


def test_the_session_satisfies_the_adapter_protocol():
    assert isinstance(HttpSession(), SessionAdapter)


async def test_closing_twice_is_harmless(base_url):
    session = HttpSession()
    await session.open()
    await session.close()
    await session.close()


def test_the_actions_register_under_the_http_prefix_and_domain():
    from stepper.domains.http.actions import HttpActions

    registry = ActionRegistry()
    HttpActions.register(registry)

    assert sorted(registry.names()) == [
        "http_assert_json", "http_assert_status", "http_request", "http_store"]
    assert all(registry.create(n).domain == "http" for n in registry.names())


def test_every_action_docstring_starts_with_a_whole_sentence():
    """`stepper actions` and the healer read the first line on its own."""
    for name, action in _actions().items():
        first = (type(action).__doc__ or "").strip().splitlines()[0]
        assert first.endswith("."), f"{name}: {first!r}"
        assert len(first) <= 100, f"{name}: {first!r}"


def test_the_domain_never_imports_playwright():
    result = subprocess.run(  # nosec B603 - sys.executable or a fixed tool, fixed argv, no shell
        [sys.executable, "-c",
         "import sys; from stepper.domains.http.register import HTTP_DOMAIN; "
         "import stepper.domains.http.actions; "
         "print(any(m == 'playwright' or m.startswith('playwright.') for m in sys.modules))"],
        capture_output=True, text=True, cwd=_REPO_ROOT,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False", result.stdout


# ── Settings and preflight ────────────────────────────────────────────────────

def test_settings_default_the_timeout_to_ten_seconds(monkeypatch):
    from stepper.domains.http.config import load_settings

    monkeypatch.setenv("STEPPER_HTTP_BASE_URL", "http://127.0.0.1:1")
    monkeypatch.delenv("STEPPER_HTTP_TIMEOUT", raising=False)

    settings = load_settings()

    assert settings.base_url == "http://127.0.0.1:1"
    assert settings.timeout_s == 10


def test_settings_read_the_timeout_from_the_environment(monkeypatch):
    from stepper.domains.http.config import load_settings

    monkeypatch.setenv("STEPPER_HTTP_TIMEOUT", "2.5")

    assert load_settings().timeout_s == 2.5


@pytest.mark.parametrize("value", ["soon", "0", "-1", ""])
def test_a_bad_timeout_is_refused_by_name(monkeypatch, value):
    from stepper.domains.http.config import load_settings

    monkeypatch.setenv("STEPPER_HTTP_TIMEOUT", value)

    with pytest.raises(ValueError, match="STEPPER_HTTP_TIMEOUT"):
        load_settings()


def test_a_good_base_url_is_ready(base_url):
    assert http_preflight() == []


@pytest.mark.parametrize("value", ["ftp://127.0.0.1/", "127.0.0.1:3000", "http://", "file:///etc"])
def test_a_base_url_that_is_not_http_is_reported(monkeypatch, value):
    monkeypatch.setenv("STEPPER_HTTP_BASE_URL", value)

    reasons = http_preflight()

    assert len(reasons) == 1 and "STEPPER_HTTP_BASE_URL" in reasons[0]


def test_a_missing_base_url_is_left_to_the_step(monkeypatch):
    """
    Plan time cannot tell a workflow that sends requests from one that only
    lists them, and the step's own message names the action — so a missing
    base URL is not a reason to refuse the run. See http_request below.
    """
    monkeypatch.delenv("STEPPER_HTTP_BASE_URL", raising=False)

    assert http_preflight() == []


def test_a_bad_timeout_is_reported_at_plan_time(base_url, monkeypatch):
    monkeypatch.setenv("STEPPER_HTTP_TIMEOUT", "soon")

    reasons = http_preflight()

    assert len(reasons) == 1 and "STEPPER_HTTP_TIMEOUT" in reasons[0]


# ── http_request ──────────────────────────────────────────────────────────────

async def test_a_request_passes_and_keeps_the_response(client):
    result = await _run("http_request", client, method="GET", path="/items")

    assert result.status == "passed", result.error
    assert result.output["status"] == 200
    assert client.last.status == 200
    assert client.last.body == _ITEMS


async def test_a_json_body_is_sent_as_json_never_in_the_url(client):
    result = await _run("http_request", client, method="POST", path="/items",
                        json={"title": "New & shiny?", "n": 1})

    assert result.status == "passed", result.error
    sent = _Handler.received[-1]
    assert sent["path"] == "/items", "the body must not be pasted into the URL"
    assert sent["content_type"] == "application/json"
    assert json.loads(sent["body"]) == {"title": "New & shiny?", "n": 1}
    assert client.last.status == 201


async def test_a_404_answer_passes_the_request_and_fails_a_200_check(client):
    request = await _run("http_request", client, method="GET", path="/items/99")
    wrong = await _run("http_assert_status", client, expected=200)
    right = await _run("http_assert_status", client, expected=404)

    assert request.status == "passed", request.error
    assert wrong.status == "failed" and "404" in wrong.error and "200" in wrong.error
    assert right.status == "passed", right.error


async def test_a_400_answer_keeps_its_json_body(client):
    await _run("http_request", client, method="POST", path="/items", json={"title": ""})

    result = await _run("http_assert_json", client, path="error", contains="required")

    assert client.last.status == 400
    assert result.status == "passed", result.error


async def test_an_unreachable_port_fails_naming_the_url(monkeypatch):
    url = f"http://127.0.0.1:{_closed_port()}"
    monkeypatch.setenv("STEPPER_HTTP_BASE_URL", url)
    handle = await HttpSession().open()

    result = await _run("http_request", handle, method="GET", path="/items")

    assert result.status == "failed"
    assert "http_request" in result.error and f"{url}/items" in result.error


async def test_a_missing_base_url_fails_naming_the_action(monkeypatch):
    monkeypatch.delenv("STEPPER_HTTP_BASE_URL", raising=False)
    handle = await HttpSession().open()

    result = await _run("http_request", handle, method="GET", path="/items")

    assert result.status == "failed"
    assert "http_request" in result.error and "STEPPER_HTTP_BASE_URL" in result.error


@pytest.mark.parametrize("path", ["items", "", "http://example.com/items", 7])
async def test_a_path_without_a_leading_slash_fails(client, path):
    result = await _run("http_request", client, method="GET", path=path)

    assert result.status == "failed"
    assert "http_request" in result.error and "path" in result.error
    assert _Handler.received == [], "nothing may be sent"


async def test_a_path_with_whitespace_fails_before_sending(client):
    result = await _run("http_request", client, method="GET", path="/items 2")

    assert result.status == "failed" and "http_request" in result.error
    assert _Handler.received == []


@pytest.mark.parametrize("method", [None, "", "FETCH", 3])
async def test_a_missing_or_unknown_method_fails(client, method):
    extra = {"path": "/items"} if method is None else {"method": method, "path": "/items"}

    result = await _run("http_request", client, **extra)

    assert result.status == "failed" and "method" in result.error


async def test_a_lowercase_method_is_accepted(client):
    result = await _run("http_request", client, method="get", path="/items")

    assert result.status == "passed", result.error


async def test_a_body_that_is_not_json_fails_naming_the_action(client):
    result = await _run("http_request", client, method="POST", path="/items",
                        json={"when": {1, 2}})

    assert result.status == "failed"
    assert "http_request" in result.error and "JSON" in result.error
    assert _Handler.received == []


async def test_a_non_finite_number_is_not_json(client):
    result = await _run("http_request", client, method="POST", path="/items",
                        json={"title": "x", "n": float("nan")})

    assert result.status == "failed" and "JSON" in result.error


async def test_an_unresolved_name_in_the_path_fails_naming_it(client):
    result = await _run("http_request", client, method="GET", path="/items/{{never_stored}}")

    assert result.status == "failed"
    assert "http_request" in result.error and "never_stored" in result.error
    assert _Handler.received == []


async def test_an_unresolved_name_in_the_json_fails_naming_it(client):
    result = await _run("http_request", client, method="POST", path="/items",
                        json={"title": "{{nope}}"})

    assert result.status == "failed" and "nope" in result.error
    assert _Handler.received == []


async def test_a_name_in_the_json_keeps_its_stored_type(client):
    context = ExecutionContext()
    context.set_count("n", 42)

    result = await _run("http_request", client, context, method="POST", path="/items",
                        json={"title": "x", "n": "{{n}}"})

    assert result.status == "passed", result.error
    assert json.loads(_Handler.received[-1]["body"])["n"] == 42


async def test_store_as_stores_the_parsed_body(client):
    context = ExecutionContext()

    result = await _run("http_request", client, context, method="GET", path="/items/1",
                        store_as="item")

    assert result.status == "passed", result.error
    assert context.get("item") == _ITEMS[0]


async def test_store_as_on_a_body_that_is_not_json_fails(client):
    context = ExecutionContext()

    result = await _run("http_request", client, context, method="GET", path="/text",
                        store_as="page")

    assert result.status == "failed"
    assert "http_request" in result.error and "JSON" in result.error
    assert "page" not in context


async def test_a_body_that_is_not_json_does_not_fail_a_plain_request(client):
    result = await _run("http_request", client, method="GET", path="/text")

    assert result.status == "passed", result.error
    assert client.last.text == "hello, not json"


async def test_an_empty_answer_passes(client):
    result = await _run("http_request", client, method="DELETE", path="/items/1")
    status = await _run("http_assert_status", client, expected=204)

    assert result.status == "passed", result.error
    assert status.status == "passed", status.error


async def test_a_base_url_with_a_trailing_slash_and_a_prefix_joins_cleanly(server, monkeypatch):
    monkeypatch.setenv("STEPPER_HTTP_BASE_URL", server + "/")
    _Handler.received.clear()
    handle = await HttpSession().open()

    result = await _run("http_request", handle, method="GET", path="/items")

    assert result.status == "passed", result.error
    assert _Handler.received[-1]["path"] == "/items"


async def test_a_second_request_replaces_the_last_response(client):
    await _run("http_request", client, method="GET", path="/items/99")
    await _run("http_request", client, method="GET", path="/items/1")

    assert client.last.status == 200


# ── http_assert_status ────────────────────────────────────────────────────────

async def test_assert_status_with_no_response_yet_fails(client):
    result = await _run("http_assert_status", client, expected=200)

    assert result.status == "failed" and "no request" in result.error


@pytest.mark.parametrize("extra", [{}, {"expected": "two hundred"}, {"expected": True}])
async def test_assert_status_needs_an_integer_expected(client, extra):
    await _run("http_request", client, method="GET", path="/items")

    result = await _run("http_assert_status", client, **extra)

    assert result.status == "failed" and "expected" in result.error


# ── http_assert_json ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("extra", [
    {"path": "", "length": 2},
    {"path": "0.title", "equals": "Write tests"},
    {"path": "1.done", "equals": True},
    {"path": "0.tags", "equals": ["a", "b"]},
    {"path": "0", "equals": _ITEMS[0]},
    {"path": "1.title", "contains": "Ship"},
    {"path": "0.tags", "length": 2},
    {"path": "0.id", "exists": True},
    {"path": "0.missing", "exists": False},
    {"path": "5.title", "exists": False},
])
async def test_assert_json_passes_when_the_body_matches(client, extra):
    await _run("http_request", client, method="GET", path="/items")

    result = await _run("http_assert_json", client, **extra)

    assert result.status == "passed", result.error


@pytest.mark.parametrize("extra,needle", [
    ({"path": "", "length": 3}, "3"),
    ({"path": "0.title", "equals": "Ship it"}, "Ship it"),
    ({"path": "0.id", "equals": True}, "True"),          # 1 is not true
    ({"path": "1.done", "equals": 1}, "1"),              # and true is not 1
    ({"path": "1.title", "contains": "Write"}, "Write"),
    ({"path": "0.id", "contains": "1"}, "not a string"),
    ({"path": "0.id", "length": 1}, "length"),
    ({"path": "0.id", "exists": False}, "0.id"),
    ({"path": "0.missing", "exists": True}, "0.missing"),
    ({"path": "0.missing", "equals": "x"}, "0.missing"),
    ({"path": "title", "equals": "x"}, "title"),         # a list has no key
])
async def test_assert_json_fails_when_the_body_does_not_match(client, extra, needle):
    await _run("http_request", client, method="GET", path="/items")

    result = await _run("http_assert_json", client, **extra)

    assert result.status == "failed"
    assert needle in result.error


async def test_assert_json_on_a_body_that_is_not_json_fails(client):
    await _run("http_request", client, method="GET", path="/text")

    result = await _run("http_assert_json", client, path="", exists=True)

    assert result.status == "failed" and "not JSON" in result.error


async def test_assert_json_with_no_response_yet_fails(client):
    result = await _run("http_assert_json", client, path="", length=0)

    assert result.status == "failed" and "no request" in result.error


@pytest.mark.parametrize("extra", [
    {"path": ""},                                        # no check
    {"path": "", "length": 2, "exists": True},           # two checks
    {"length": 2},                                       # no path
    {"path": "", "length": "two"},
    {"path": "", "exists": "yes"},
    {"path": "0.title", "contains": 5},
])
async def test_assert_json_refuses_a_malformed_step(client, extra):
    await _run("http_request", client, method="GET", path="/items")

    result = await _run("http_assert_json", client, **extra)

    assert result.status == "failed" and "http_assert_json" in result.error


# ── http_store ────────────────────────────────────────────────────────────────

async def test_store_then_a_later_name_reaches_the_path(client):
    context = ExecutionContext()
    await _run("http_request", client, context, method="POST", path="/items",
               json={"title": "Third"})

    stored = await _run("http_store", client, context, path="id", store_as="item_id")
    _Handler.received.clear()
    fetched = await _run("http_request", client, context, method="GET",
                         path="/items/{{item_id}}")

    assert stored.status == "passed", stored.error
    assert context.get("item_id") == 3
    assert fetched.status == "passed", fetched.error
    assert _Handler.received[-1]["path"] == "/items/3"


async def test_store_of_a_path_that_is_absent_fails(client):
    context = ExecutionContext()
    await _run("http_request", client, context, method="GET", path="/items")

    result = await _run("http_store", client, context, path="0.nothing", store_as="x")

    assert result.status == "failed" and "0.nothing" in result.error
    assert "x" not in context


@pytest.mark.parametrize("extra", [{"path": "0.id"}, {"store_as": "x"}, {"path": "0.id", "store_as": ""}])
async def test_store_needs_a_path_and_a_name(client, extra):
    await _run("http_request", client, method="GET", path="/items")

    result = await _run("http_store", client, **extra)

    assert result.status == "failed" and "http_store" in result.error


async def test_store_with_no_response_yet_fails(client):
    result = await _run("http_store", client, path="id", store_as="x")

    assert result.status == "failed" and "no request" in result.error


# ── The workflow, end to end, through the stepper's own CLI ───────────────────

def test_an_http_workflow_runs_through_the_cli(server, tmp_path):
    """
    The receipt, in a subprocess: register_all_sites finds the domain by the
    sites/*/register.py glob, and a `{{name}}` stored mid-run reaches a path.
    """
    import os

    workflow = tmp_path / "http_cli_check.json"
    workflow.write_text(json.dumps({
        "name": "http cli check", "domain": "http",
        "steps": [
            {"action": "http_request", "description": "create",
             "extra": {"method": "POST", "path": "/items", "json": {"title": "Third"}}},
            {"action": "http_assert_status", "description": "created", "extra": {"expected": 201}},
            {"action": "http_store", "description": "keep the id",
             "extra": {"path": "id", "store_as": "item_id"}},
            {"action": "http_request", "description": "missing one",
             "extra": {"method": "GET", "path": "/items/9{{item_id}}"}},
            {"action": "http_assert_status", "description": "not there", "extra": {"expected": 404}},
            {"action": "http_assert_json", "description": "says so",
             "extra": {"path": "error", "contains": "93"}},
        ],
    }))
    summary = tmp_path / "ci.json"
    env = {**os.environ, "STEPPER_HTTP_BASE_URL": server, "PYTHONDONTWRITEBYTECODE": "1"}

    result = subprocess.run(  # nosec B603 - sys.executable or a fixed tool, fixed argv, no shell
        [sys.executable, "stepper/main.py", "run", str(workflow), "--heal", "0",
         "--ci", "--ci-output", str(summary)],
        capture_output=True, text=True, cwd=_REPO_ROOT, env=env,
    )

    assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-3000:]
    report = json.loads(summary.read_text())
    assert (report["total_steps"], report["passed"]) == (6, 6), report


def test_the_shipped_http_smoke_runs_against_the_fixture_api(tmp_path):
    """
    The workflow a reader is told to try, against the server they are told to
    start: stepper/domains/http/fixtures/server.py on a free port, then
    `run http_smoke` by name, so the docs' command is the one under test.
    """
    import os

    from stepper.domains.http.fixtures.server import make_server

    api = make_server()
    threading.Thread(target=api.serve_forever, daemon=True).start()
    try:
        host, port = api.server_address[:2]
        summary = tmp_path / "ci.json"
        env = {**os.environ, "STEPPER_HTTP_BASE_URL": f"http://{host}:{port}",
               "PYTHONDONTWRITEBYTECODE": "1"}

        result = subprocess.run(  # nosec B603 - sys.executable or a fixed tool, fixed argv, no shell
            [sys.executable, "stepper/main.py", "run", "http_smoke", "--heal", "0",
             "--ci", "--ci-output", str(summary)],
            capture_output=True, text=True, cwd=_REPO_ROOT, env=env,
        )
    finally:
        api.shutdown()
        api.server_close()

    assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-3000:]
    report = json.loads(summary.read_text())
    steps = len(json.loads((_REPO_ROOT / "stepper/domains/http/workflows/http_smoke.json")
                           .read_text())["steps"])
    assert (report["total_steps"], report["passed"]) == (steps, steps), report
