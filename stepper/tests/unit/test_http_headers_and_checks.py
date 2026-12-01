"""
http_request's extra.headers, the json_path helpers, and http_assert_json's
table of checks.
"""
from __future__ import annotations

import pytest

from stepper.engine.interfaces import ExecutionContext, StepConfig
from stepper.engine.transport import TransportResponse
from stepper.domains.http.json_path import as_int, lookup, same
from stepper.domains.http.actions import CHECKS, HttpActions
from stepper.domains.http.session import HttpClient


class _Stub:
    def __init__(self, body=b'{"ok": true}', status=200):
        self.sent: list[dict] = []
        self._answer = TransportResponse(status=status, body=body)

    def send(self, method, url, headers, body, timeout):
        self.sent.append(headers)
        return self._answer


def _request(extra):
    return StepConfig(action="http_request", description="req",
                      extra={"method": "GET", "path": "/me", **extra})


async def _run(action, client, step, context=None):
    return await action.execute(client, step, None, context or ExecutionContext())


# ── headers ───────────────────────────────────────────────────────────────────

async def test_headers_are_sent_and_may_read_the_context():
    stub = _Stub()
    client = HttpClient("http://api.test", transport=stub)
    ctx = ExecutionContext()
    ctx.store("token", "abc123")

    result = await _run(HttpActions.HttpRequestAction(), client,
                        _request({"headers": {"Authorization": "Bearer {{token}}",
                                              "Accept": "text/plain"}}), ctx)

    assert result.status == "passed"
    assert stub.sent[0]["Authorization"] == "Bearer abc123"
    assert stub.sent[0]["Accept"] == "text/plain"           # a default can be overridden


async def test_an_unresolved_header_reference_fails_naming_it():
    stub = _Stub()
    result = await _run(HttpActions.HttpRequestAction(),
                        HttpClient("http://api.test", transport=stub),
                        _request({"headers": {"Authorization": "Bearer {{token}}"}}))

    assert result.status == "failed"
    assert "extra.headers" in result.error and "token" in result.error
    assert stub.sent == []


@pytest.mark.parametrize("headers", [
    ["Authorization"],
    {"X-N": 5},
    {"": "x"},
    {"X-A": "ok\r\nX-Forged: 1"},
    {"X-A:b": "ok"},
])
async def test_malformed_headers_fail_before_sending(headers):
    stub = _Stub()
    result = await _run(HttpActions.HttpRequestAction(),
                        HttpClient("http://api.test", transport=stub),
                        _request({"headers": headers}))

    assert result.status == "failed" and "extra.headers" in result.error
    assert stub.sent == []


async def test_a_bad_base_url_fails_the_request_naming_the_variable():
    result = await _run(HttpActions.HttpRequestAction(),
                        HttpClient("ftp://nope", transport=_Stub()), _request({}))
    assert result.status == "failed" and "STEPPER_HTTP_BASE_URL" in result.error


# ── json_path ─────────────────────────────────────────────────────────────────

def test_lookup_walks_dicts_and_lists():
    body = {"items": [{"title": "a"}, {"title": "b"}]}
    assert lookup(body, "items.1.title") == (True, "b")
    assert lookup(body, "items.2.title") == (False, None)
    assert lookup(body, "items.x") == (False, None)
    assert lookup(body, "") == (True, body)


def test_same_is_json_equality():
    assert same(1, 1.0)
    assert not same(True, 1)
    assert same({"a": [1, {"b": False}]}, {"a": [1.0, {"b": False}]})
    assert not same([1, 2], [1])


def test_as_int():
    assert as_int(" 42 ") == 42
    assert as_int(7) == 7
    assert as_int(True) is None and as_int("4.2") is None


# ── the table of checks ───────────────────────────────────────────────────────

def test_every_check_is_a_row():
    assert list(CHECKS) == ["equals", "contains", "length", "exists"]


@pytest.mark.parametrize("extra, passes", [
    ({"path": "ok", "equals": True}, True),
    ({"path": "ok", "equals": 1}, False),
    ({"path": "ok", "exists": True}, True),
    ({"path": "nope", "exists": False}, True),
    ({"path": "nope", "exists": True}, False),
    ({"path": "", "length": 1}, True),
])
async def test_checks_judge_the_last_body(extra, passes):
    client = HttpClient("http://api.test", transport=_Stub())
    client.send("GET", "/")
    step = StepConfig(action="http_assert_json", description="check", extra=extra)

    result = await _run(HttpActions.HttpAssertJsonAction(), client, step)

    assert (result.status == "passed") is passes
