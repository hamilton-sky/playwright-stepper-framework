"""
What an approved file may hold (stepper/protected.py): each thing that is refused, and that
a refusal comes before any request.
"""
from __future__ import annotations

import copy
import json
import os
import subprocess  # nosec B404 - runs our own CLI
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from stepper import protected
from stepper.bootstrap import project

GET = {"action": "http_request", "description": "ask", "extra": {"method": "GET", "path": "/health"}}
OK = {"action": "http_assert_status", "description": "answers", "extra": {"expected": 200}}


@pytest.fixture
def good(tmp_path):
    return {"version": 1, "base_url": "http://127.0.0.1:8096", "folder": str(tmp_path / "box"),
            "flows": {"health": [copy.deepcopy(GET), copy.deepcopy(OK)]}}


def _problems(data) -> list[str]:
    raw = data if isinstance(data, bytes) else json.dumps(data).encode()
    with pytest.raises(protected.Refused) as refused:
        protected.parse(raw)
    return refused.value.problems


def _request(**extra):
    return {**GET, "extra": {**GET["extra"], **extra}}


BAD_STEPS = {
    "post": (_request(method="POST"), "method must be GET or HEAD"),
    "lower_post": (_request(method="post"), "method must be GET or HEAD"),
    "no_method": ({**GET, "extra": {"path": "/x"}}, "method must be GET or HEAD"),
    "list_method": (_request(method=["GET"]), "method must be GET or HEAD"),
    "body": (_request(json={"a": 1}), "'json'"),
    "headers": (_request(headers={"X-HTTP-Method-Override": "DELETE"}), "'headers'"),
    "store_as": (_request(store_as="kept"), "'store_as'"),
    "variable": (_request(path="/{{where}}"), "{{name}}"),
    "no_slash": (_request(path=".evil.example/x"), "must start with '/'"),
    "store": ({"action": "http_store", "description": "s",
               "extra": {"path": "id", "store_as": "x"}}, "'http_store' is not allowed"),
    "nested": ({"action": "run_workflow", "description": "n", "extra": {"workflow": "x"}},
               "'run_workflow' is not allowed"),
    "parallel": ({"action": "parallel", "description": "p", "extra": {"steps": [GET]}},
                 "'parallel' is not allowed"),
    "browser": ({"action": "navigate", "description": "n", "url": "http://x"},
                "'navigate' is not allowed"),
    "include": ({"include": "other.json"}, "'include' is not allowed"),
    "when": ({**GET, "when": {"always": True}}, "'when' is not allowed"),
    "retry": ({**GET, "retry": 3}, "'retry' is not allowed"),
    "heal": ({**GET, "heal": True}, "'heal' is not allowed"),
    "flat": ({"action": "http_request", "method": "GET", "path": "/x"}, "'method' is not allowed"),
    "no_action": ({"description": "x"}, "action None"),
    "list_action": ({"action": ["http_request"]}, "is not allowed"),
    "text": ("http_request", "must be an object"),
    "text_extra": ({**GET, "extra": "GET /x"}, "extra must be an object"),
    "bad_expected": ({**OK, "extra": {"expected": "fine"}}, "expected"),
    "no_check": ({"action": "http_assert_json", "description": "j", "extra": {"path": "a"}}, "needs one of"),
}


@pytest.mark.parametrize("case", BAD_STEPS)
def test_a_step_that_is_not_a_plain_read_is_refused(good, case):
    step, says = BAD_STEPS[case]
    good["flows"]["health"].append(step)
    found = _problems(good)
    assert any(says in p for p in found), found
    assert all(p.startswith("health, step") for p in found), found


BAD_FILES = {
    "unknown_key": ({"flow": {}}, "unknown key 'flow'"),
    "version": ({"version": 2}, "version must be 1"),
    "true_version": ({"version": True}, "version must be 1"),
    "no_flows": ({"flows": {}}, "at least one flow"),
    "empty_flow": ({"flows": {"health": []}}, "at least one step"),
    "flow_name": ({"flows": {"../up": [GET]}}, "lower_snake_case"),
    "too_many": ({"max_steps": 1}, "max_steps is 1"),
    "zero_limit": ({"keep_runs": 0}, "keep_runs must be"),
    "true_limit": ({"time_limit_s": True}, "time_limit_s must be"),
    "folder": ({"folder": "here"}, "folder must be a full path"),
    "ftp": ({"base_url": "ftp://x"}, "http(s) address"),
    "query": ({"base_url": "http://x/?a=1"}, "http(s) address"),
    "port": ({"base_url": "http://x:notaport"}, "http(s) address"),
    "no_host": ({"base_url": "http://:80"}, "http(s) address"),
    "space": ({"base_url": "http://x /"}, "must be an address"),
    "number": ({"base_url": 7}, "must be an address"),
}


@pytest.mark.parametrize("case", BAD_FILES)
def test_a_wrong_file_is_refused(good, case):
    change, says = BAD_FILES[case]
    found = _problems({**good, **change})
    assert any(says in p for p in found), found


def test_every_problem_is_listed_at_once(good):
    good.update(version=3, folder="here")
    del good["base_url"]
    good["flows"]["health"].append({**GET, "retry": 1})
    assert len(_problems(good)) == 4


@pytest.mark.parametrize("raw", [b"", b"{", b"[]", b"\xff\xfe", b"[" * 100_000],
                         ids=["empty", "cut", "list", "binary", "deep"])
def test_a_damaged_file_is_refused(raw):
    assert _problems(raw)


def test_a_key_that_is_there_twice_is_refused(good):
    text = json.dumps(good).replace('"method": "GET"', '"method": "POST", "method": "GET"')
    assert "'method' is there twice" in _problems(text.encode())[0]


def test_a_password_in_the_address_is_refused_and_not_repeated(good):
    good["base_url"] = "http://me:hunter2@127.0.0.1"
    found = _problems(good)
    assert "password" in found[0] and "hunter2" not in str(found)


def test_a_missing_or_huge_file_is_refused(tmp_path):
    with pytest.raises(protected.Refused, match="cannot be read"):
        protected.load(tmp_path / "none.json")
    big = tmp_path / "big.json"
    big.write_bytes(b" " * (protected._MAX_FILE_BYTES + 1))
    with pytest.raises(protected.Refused, match="larger than"):
        protected.load(big)


def test_a_good_file_is_read_with_its_defaults(good):
    good["base_url"] += "/"
    approved = protected.parse(json.dumps(good).encode())
    assert (approved.time_limit_s, approved.max_steps, approved.keep_runs) == (60, 50, 200)
    assert approved.flow("health").base_url == "http://127.0.0.1:8096"
    with pytest.raises(protected.Refused, match="not an approved flow; approved: health"):
        approved.flow("other")


def test_only_the_approved_actions_are_registered():
    assert protected.registry().names() == sorted(protected.ACTIONS)


# ── through the command line: refused means nothing was sent ──────────────────

@pytest.fixture
def counted():
    hits: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def handle_one_request(self):
            hits.append("request")
            super().handle_one_request()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", hits
    server.shutdown()
    server.server_close()


def _cli(*argv):
    env = {**os.environ, "PYTHONPATH": str(project.PACKAGE_ROOT.parent)}
    return subprocess.run(  # nosec B603 - sys.executable, our own CLI, no shell
        [sys.executable, "-m", "stepper", "run", *argv], env=env,
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)


@pytest.mark.parametrize("case", ["post", "variable", "nested", "retry"])
def test_a_refused_file_sends_nothing(good, tmp_path, counted, case):
    good["base_url"], hits = counted
    good["flows"]["other"] = [BAD_STEPS[case][0]]       # one bad flow refuses the whole file
    path = tmp_path / "approved.json"
    path.write_text(json.dumps(good), encoding="utf-8")

    done = _cli("health", "--approved", str(path))

    assert done.returncode == 1 and "other, step 1" in done.stderr, done.stderr
    assert hits == [] and not (tmp_path / "box").exists()


@pytest.mark.parametrize("more", [["--vars", "{}"], ["--heal", "2"], ["--data", "x.json"],
                                  ["--task", "do it"], ["--show"], ["--ci"], ["--shadow"],
                                  ["--viewport", "390x844"]], ids=lambda m: m[0].strip("-"))
def test_other_run_options_are_refused(good, tmp_path, capsys, more):
    from stepper import cli
    from stepper.bootstrap import pipeline

    path = tmp_path / "approved.json"
    path.write_text(json.dumps(good), encoding="utf-8")
    assert cli.run_cli(pipeline, ["run", "health", "--approved", str(path), *more]) == 1
    assert f"{more[0]} cannot be used with --approved" in capsys.readouterr().err
