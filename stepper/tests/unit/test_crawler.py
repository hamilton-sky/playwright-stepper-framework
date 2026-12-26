"""
_crawler.py: robots.txt read as RFC 9309 and Google read it, and a page as a visitor with no cookies gets it.
"""
from __future__ import annotations

import http.server
import threading

import pytest

from stepper.engine.actions._crawler import crawl, format_report, parse_robots, read_source, show_url, status_problem
from stepper.engine.transport import TransportResponse, UrllibTransport

SITE = "https://shop.example"


def _blocked(text, path="/", crawler="Googlebot"):
    return parse_robots(200, text).blocking(crawler, SITE + path)


@pytest.mark.parametrize("pattern, path, hit", [
    ("/", "/any", True), ("/fish", "/fish.html", True), ("/fish", "/Fish", False), ("/fish/", "/fish", False),
    ("/*.php", "/a/b.php?x=1", True), ("/*.php$", "/b.php?x=1", False), ("/*.php$", "/b.php", True),
    ("/fish*", "/fishheads", True), ("/a*b*c", "/a-b-c-d", True), ("/a*b*c", "/a-c-b", False),
    ("/$", "/", True), ("/$", "/a", False), ("/*a$", "/a", True), ("/aa*a$", "/aa", False),
    ("/*?sort=", "/shoes?sort=up", True), ("/é", "/%c3%a9", True), ("", "/", False),
])
def test_a_path_pattern(pattern, path, hit):
    assert bool(_blocked(f"User-agent: *\nDisallow: {pattern}", path)) is hit


def test_the_longest_rule_wins_wherever_it_stands_and_allow_wins_a_tie():
    text = "User-agent: *\nDisallow: /shop\nAllow: /shop/open\nDisallow: /tie\nAllow: /tie"
    assert _blocked(text, "/shop/x") == "Disallow: /shop"
    assert _blocked(text, "/shop/open/x") is None and _blocked(text, "/tie") is None


def test_a_crawlers_own_group_replaces_the_general_one():
    text = "User-agent: *\nDisallow: /\n\nUser-agent: googleBot/2.1\nDisallow: /cart\n\nUser-agent: Googlebot\nDisallow: /me"
    assert _blocked(text, "/") is None
    assert _blocked(text, "/cart") and _blocked(text, "/me")       # its two groups are one
    assert _blocked(text, "/", "Bingbot") == "Disallow: /"
    assert _blocked(text, "/", "Googlebot-News") == "Disallow: /"


def test_names_above_one_set_of_rules_share_it():
    text = "User-agent: GPTBot\n\nCrawl-delay: 5\nUser-agent: ClaudeBot\nDisallow: /"
    assert _blocked(text, "/", "GPTBot") and _blocked(text, "/", "ClaudeBot") and not _blocked(text, "/")


@pytest.mark.parametrize("status, blocked, problems", [(404, False, 0), (403, False, 0), (429, True, 1), (500, True, 1)])
def test_the_status_of_robots_txt(status, blocked, problems):
    robots = parse_robots(status, "User-agent: *\nDisallow: /")
    assert bool(robots.blocking("Googlebot", SITE)) is blocked and len(robots.problems) == problems


@pytest.mark.parametrize("text, line", [
    ("Disallow: /", "Disallow: /"), ("User-agent: *\nDisalow: /a", "Disalow: /a"),
    ("User-agent: *\nDisallow: cart", "Disallow: cart"), ("User-agent: *\nDisallow: /a$b", "Disallow: /a$b"),
    ("User-agent:\nDisallow: /a", "User-agent:"), ("Sitemap: /sitemap.xml", "Sitemap: /sitemap.xml"),
    ("hello", "hello"), ("<html>", ""), pytest.param("#" * 600_000, "", id="too big"),
])
def test_a_mistake_is_named_with_its_line(text, line):
    assert [shown for shown, _ in parse_robots(200, text).problems] == [line]


def test_a_correct_file_has_no_mistake():
    text = ("\ufeff# hi\r\nUser-Agent : *   # all\r\nDisallow:\r\nAllow: /a*b$\r\nCrawl-delay: 1\r\n"
            "Host: shop.example\r\nSitemap: https://shop.example/s.xml\r\n")
    assert parse_robots(200, text).problems == [] and parse_robots(200, "").problems == []


def test_the_source_is_read_with_nothing_run():
    html = b"""<meta charset=windows-1252><meta name=Robots content=noindex><style>p{}</style>
               <p>Caf\xe9 &amp; <b>bar</b></p><script>var a = "<p>no</p>"</script><noscript>plain</noscript>"""
    source = read_source(TransportResponse(200, html, header_list=(
        ("x-robots-tag", "a"), ("X-Robots-Tag", "b"), ("Location", "/in"))), SITE + "/x")
    assert "Café & bar" in source.text and "plain" in source.text and "no<" not in source.text
    assert source.robots_tags == (("robots", "noindex"),)
    assert source.robots_headers == ("a", "b") and source.location == SITE + "/in"


@pytest.mark.parametrize("status, browser, words", [
    (200, 200, None), (404, 404, "answers 404"), (403, 200, "though this browser got 200"), (302, 200, "sent to")])
def test_what_a_visitor_with_no_cookies_gets(status, browser, words):
    got = status_problem(read_source(TransportResponse(status, b""), SITE), browser, SITE)
    assert got is None if words is None else words in got


def test_an_address_in_a_report_holds_no_secret():
    assert show_url("https://me:pw@shop.example:8443/a?token=x#y") == "https://shop.example:8443/a"


def test_the_report_puts_advice_after_what_fails():
    entry = {"rule": "title", "selector": "head > title", "text": "", "detail": "none"}
    lines = format_report("assert_seo", SITE, [entry], [{**entry, "rule": "description"}]).splitlines()
    assert [l.strip().split("]")[0] for l in lines[1:]] == [
        "[title", "Advice, which does not fail the step:", "[description"]


async def test_crawl_follows_robots_txt_to_where_it_moved_and_no_further():
    class Handler(http.server.BaseHTTPRequestHandler):
        loop = False

        def do_GET(self):
            moved = self.path == "/robots.txt" or self.loop and self.path != "/"
            self.send_response(301 if moved else 200)
            if moved:
                self.send_header("Location", "/r2.txt")
            self.send_header("X-Robots-Tag", "a")
            self.send_header("X-Robots-Tag", "b")
            self.end_headers()
            self.wfile.write(b"" if moved else b"User-agent: *\nDisallow: /")

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/"
    try:
        source, robots = await crawl(UrllibTransport(), url, "test", 5)
        assert source.robots_headers == ("a", "b") and robots.blocking("Googlebot", url)
        Handler.loop = True
        assert (await crawl(UrllibTransport(), url, "test", 5))[1].blocking("Googlebot", url) is None
    finally:
        server.shutdown()
        server.server_close()
