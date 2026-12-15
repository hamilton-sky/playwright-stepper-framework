"""Story 3: Only the person who launched it gets in."""
from __future__ import annotations

import json
import os
import sys
import time

import pytest

import ui_support as S


@pytest.fixture
def project(tmp_path, monkeypatch):
    return S.make_project(tmp_path, monkeypatch)


def _guarded(codes=None, secret=None):
    from starlette.applications import Starlette
    from starlette.responses import PlainTextResponse
    from starlette.routing import Route
    from starlette.testclient import TestClient
    from stepper.ui.security import CodeBook, LocalOnly

    async def page(request):
        return PlainTextResponse("app data")

    app = Starlette(routes=[Route("/", page), Route("/flows", page),
                            Route("/runs", page, methods=["POST"])])
    secret = secret or S.new_secret()
    codes = codes or CodeBook()
    wrapped = LocalOnly(app, port=S.PORT, token=secret, codes=codes)
    return TestClient(wrapped, base_url=S.ORIGIN, follow_redirects=False), secret, codes


# The server listens on 127.0.0.1 only.
@pytest.mark.skipif(not os.path.exists("/proc/net/tcp"), reason="reads /proc/net/tcp")
def test_the_server_listens_on_127_0_0_1_only(tmp_path, project):
    import subprocess  # nosec B404 - starts our own CLI
    env = S.cli_env(tmp_path, project)
    server = subprocess.Popen(  # nosec B603 - our own interpreter running our own CLI
        [sys.executable, "-m", "stepper", "ui", "--no-browser", "--port", "0"],
        env=env, cwd=str(project), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        path = S.state_file(tmp_path)
        assert S.wait_for(lambda: path.is_file() or server.poll() is not None, 40)
        assert path.is_file(), "stepper ui wrote no state file"
        state = json.loads(path.read_text())
        port = state["port"]
        status, _ = S.http(port, "/api/health", secret=state["token"])
        assert status == 200
        rows = [line.split() for line in open("/proc/net/tcp").read().splitlines()[1:]]
        listening = {r[1] for r in rows if r[3] == "0A"}
        assert f"0100007F:{port:04X}" in listening
        assert f"00000000:{port:04X}" not in listening
    finally:
        S.stepper_cli(["ui", "--stop"], env, project)
        server.kill()
        server.wait()


# A request with no stepper_ui cookie holding the launch token is refused with 403,
# on every route, static files included.
@pytest.mark.parametrize("path", ["/", "/flows", "/reports", "/live", "/live/stream",
                                  "/runs/2026-01-01_00-00-00_x_001", "/api/health",
                                  "/static/app.css", "/static/shell.js", "/nope"])
def test_get_without_the_cookie_is_403(project, path):
    client, _ = S.build(cookie=False)
    r = client.get(path, follow_redirects=False)
    assert r.status_code == 403, path
    assert "Never run" not in r.text and "db_smoke" not in r.text


@pytest.mark.parametrize("path", ["/runs", "/quit", "/api/open-code", "/jobs/j1/stop"])
def test_post_without_the_cookie_is_403(project, path):
    client, _ = S.build(cookie=False)
    r = client.post(path, data={"flow": "db_smoke"}, headers={"Origin": S.ORIGIN},
                    follow_redirects=False)
    assert r.status_code == 403, path


def test_a_cookie_holding_another_value_is_403(project):
    client, _ = S.build(cookie=False)
    client.cookies.set("stepper_ui", S.new_secret())
    assert client.get("/flows").status_code == 403


def test_the_launch_token_in_the_cookie_gets_in(project):
    client, _ = S.build()
    assert client.get("/flows").status_code == 200
    assert client.get("/static/app.css").status_code == 200


# A request whose Host is not 127.0.0.1:<port> or localhost:<port> is refused with 400,
# even with the token.
@pytest.mark.parametrize("host", ["evil.example", "evil.example:8765", "127.0.0.1",
                                  "127.0.0.1:9999", "localhost:9999", "localhost",
                                  "127.0.0.1.evil.example:8765"])
def test_a_foreign_host_is_400_even_with_the_token(project, host):
    client, _ = S.build()
    assert client.get("/flows", headers={"Host": host}).status_code == 400


@pytest.mark.parametrize("host", [f"127.0.0.1:{S.PORT}", f"localhost:{S.PORT}"])
def test_the_two_loopback_names_with_the_port_are_accepted(project, host):
    client, _ = S.build()
    assert client.get("/flows", headers={"Host": host}).status_code == 200


# A POST whose Origin is missing or is not http://127.0.0.1:<port> / http://localhost:<port>
# is refused with 403, even with the token.
@pytest.mark.parametrize("headers", [{}, {"Origin": "http://evil.example"},
                                     {"Origin": "http://127.0.0.1:9999"},
                                     {"Origin": "https://127.0.0.1:%d" % S.PORT},
                                     {"Origin": "null"}])
def test_a_post_with_a_missing_or_foreign_origin_is_403(project, headers):
    q = S.FakeQueue()
    client, _ = S.build(queue=q)
    r = client.post("/runs", data={"flow": "db_smoke"}, headers=headers, follow_redirects=False)
    assert r.status_code == 403
    assert q.submitted == []


@pytest.mark.parametrize("origin", [f"http://127.0.0.1:{S.PORT}", f"http://localhost:{S.PORT}"])
def test_a_post_from_the_own_origin_is_let_through(project, origin):
    q = S.FakeQueue()
    client, _ = S.build(queue=q)
    r = client.post("/runs", data={"flow": "db_smoke"}, headers={"Origin": origin},
                    follow_redirects=False)
    assert r.status_code == 303 and q.submitted == [["db_smoke"]]


# GET /?code=<one-time code> sets the cookie (HttpOnly, SameSite=Strict, Path=/) and
# redirects (303) to the same path without the code; the same code a second time, an
# expired code (older than 120 s) or a made-up one is refused with 403.
def test_a_code_sets_the_cookie_and_redirects_without_it():
    client, secret, codes = _guarded()
    code = codes.mint()
    r = client.get(f"/flows?code={code}")
    assert r.status_code == 303
    assert r.headers["location"] == "/flows"
    cookie = r.headers["set-cookie"]
    assert cookie.startswith(f"stepper_ui={secret}")
    low = cookie.lower()
    assert "httponly" in low and "samesite=strict" in low and "path=/" in low
    assert client.get("/flows", headers={"Cookie": f"stepper_ui={secret}"}).status_code == 200


def test_a_code_works_once_only():
    client, _, codes = _guarded()
    code = codes.mint()
    assert client.get(f"/?code={code}").status_code == 303
    assert client.get(f"/?code={code}").status_code == 403


def test_a_made_up_code_is_403():
    client, _, _ = _guarded()
    r = client.get(f"/?code={S.new_secret()}")
    assert r.status_code == 403 and "set-cookie" not in r.headers


def test_an_expired_code_is_403():
    from stepper.ui.security import CodeBook
    codes = CodeBook(ttl_s=0.05)
    client, _, _ = _guarded(codes=codes)
    code = codes.mint()
    time.sleep(0.3)
    assert client.get(f"/?code={code}").status_code == 403


def test_codebook_redeems_a_minted_code_once():
    from stepper.ui.security import CodeBook
    codes = CodeBook()
    a, b = codes.mint(), codes.mint()
    assert a != b and len(a) >= 16
    assert codes.redeem(a) is True and codes.redeem(a) is False
    assert codes.redeem("made-up") is False and codes.redeem(b) is True
