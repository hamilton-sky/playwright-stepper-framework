"""The gate every request of the local UI passes: host, cookie, origin, headers."""
import secrets

import pytest

from starlette.testclient import TestClient

from stepper.ui.app import create_app
from stepper.ui.security import CodeBook

PORT = 8765
ORIGIN = f"http://127.0.0.1:{PORT}"


@pytest.fixture
def secret():
    return secrets.token_urlsafe(32)


@pytest.fixture
def app(secret):
    return create_app(port=PORT, token=secret)


@pytest.fixture
def client(app, secret):
    c = TestClient(app, base_url=ORIGIN, follow_redirects=False)
    c.cookies.set("stepper_ui", secret)
    return c


@pytest.fixture
def bare(app):
    return TestClient(app, base_url=ORIGIN, follow_redirects=False)


def test_health_with_cookie(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert isinstance(body["pid"], int)
    assert "project" in body


def test_localhost_host_is_allowed(client):
    assert client.get("/api/health", headers={"Host": f"localhost:{PORT}"}).status_code == 200


def test_no_cookie_is_403(bare):
    r = bare.get("/api/health")
    assert r.status_code == 403
    assert "stepper ui --open" in r.text


def test_wrong_cookie_is_403(bare):
    bare.cookies.set("stepper_ui", secrets.token_urlsafe(32))
    assert bare.get("/api/health").status_code == 403


@pytest.mark.parametrize("host", ["evil.example:8765", "127.0.0.1:9999", "127.0.0.1"])
def test_bad_host_is_400(client, host):
    assert client.get("/api/health", headers={"Host": host}).status_code == 400


def test_post_without_origin_is_403(client):
    assert client.post("/api/open-code").status_code == 403


def test_post_with_foreign_origin_is_403(client):
    r = client.post("/api/open-code", headers={"Origin": "http://evil.example"})
    assert r.status_code == 403


def test_post_with_own_origin_mints_a_code(client):
    r = client.post("/api/open-code", headers={"Origin": ORIGIN})
    assert r.status_code == 200
    assert r.json()["url"].startswith(f"{ORIGIN}/?code=")


def test_post_without_cookie_is_403_even_with_origin(bare):
    assert bare.post("/api/open-code", headers={"Origin": ORIGIN}).status_code == 403


def test_code_redeems_to_a_cookie_once(bare, client, secret):
    url = client.post("/api/open-code", headers={"Origin": ORIGIN}).json()["url"]
    code = url.split("code=")[1]
    r = bare.get(f"/?code={code}")
    assert r.status_code == 303
    assert "code" not in r.headers["location"]
    cookie = r.headers["set-cookie"]
    assert f"stepper_ui={secret}" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie or "SameSite=Strict" in cookie
    assert "Path=/" in cookie
    assert "Secure" not in cookie
    again = TestClient(bare.app, base_url=ORIGIN, follow_redirects=False).get(f"/?code={code}")
    assert again.status_code == 403
    assert "set-cookie" not in again.headers


def test_spent_code_is_403_even_with_a_valid_cookie(bare, client):
    url = client.post("/api/open-code", headers={"Origin": ORIGIN}).json()["url"]
    code = url.split("code=")[1]
    assert bare.get(f"/?code={code}").status_code == 303  # bare now keeps the cookie
    again = bare.get(f"/?code={code}")
    assert again.status_code == 403
    assert "set-cookie" not in again.headers
    assert bare.get("/api/health").status_code == 200
    assert bare.get("/").status_code == 200


def test_unknown_code_is_403(bare):
    assert bare.get(f"/?code={secrets.token_urlsafe(16)}").status_code == 403


def test_expired_code_through_the_app_is_403(secret):
    now = [1000.0]
    book = CodeBook(ttl_s=120, clock=lambda: now[0])
    app = create_app(port=PORT, token=secret, codes=book)
    c = TestClient(app, base_url=ORIGIN, follow_redirects=False)
    code = book.mint()
    now[0] += 121
    assert c.get(f"/?code={code}").status_code == 403


def test_code_is_single_use_in_the_book():
    book = CodeBook()
    code = book.mint()
    assert book.redeem(code) is True
    assert book.redeem(code) is False


def test_every_response_has_the_security_headers(client, bare):
    for r in (client.get("/api/health"), bare.get("/api/health"),
              client.get("/nope"), client.get("/static/icon.svg")):
        assert "default-src 'self'" in r.headers["content-security-policy"]
        assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["referrer-policy"] == "no-referrer"


def test_bad_host_response_has_the_headers_too(client):
    r = client.get("/api/health", headers={"Host": "evil.example:8765"})
    assert "content-security-policy" in r.headers


def test_unknown_path_is_the_error_page_without_traceback(client):
    r = client.get("/no/such/page")
    assert r.status_code == 404
    assert "404" in r.text
    assert "/flows" in r.text
    assert "/static/icon.svg" in r.text
    assert "Traceback" not in r.text


def test_server_error_page_shows_no_traceback(app, secret):
    async def boom(request):
        raise RuntimeError("secret-detail")

    app.add_route("/boom", boom)
    c = TestClient(app, base_url=ORIGIN, follow_redirects=False, raise_server_exceptions=False)
    c.cookies.set("stepper_ui", secret)
    r = c.get("/boom")
    assert r.status_code == 500
    assert "secret-detail" not in r.text
    assert "Traceback" not in r.text
    assert "content-security-policy" in r.headers


def test_static_icon_needs_the_cookie(client, bare):
    r = client.get("/static/icon.svg")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("image/svg+xml")
    assert bare.get("/static/icon.svg").status_code == 403
