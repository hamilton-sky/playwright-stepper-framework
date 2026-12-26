"""A small local site for the assert_seo and assert_ai_ready browser tests: one healthy page, changed per test."""
from __future__ import annotations

import http.server
import threading

HEAD = ('<meta charset="utf-8"><title>Blue shoes for rain</title>'
        '<meta name="description" content="Waterproof blue shoes, in every size.">'
        '<link rel="canonical" href="{base}/shoes">')
BODY = ('<header><nav><a href="/">Home</a></nav></header><main><h1>Blue shoes for rain</h1>'
        "<p>These shoes keep your feet dry in heavy rain, and they weigh less than an apple.</p>"
        "<h2>Sizes</h2><p>We make them in every size from 35 to 48, in two widths.</p></main>")


class Site:
    """What the server answers. A test changes it before it opens the page."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.head, self.body, self.status, self.headers = HEAD, BODY, 200, []
        self.robots, self.robots_status, self.signed_in_only = "User-agent: *\nDisallow: /cart\n", 200, False


def serve() -> tuple[Site, http.server.ThreadingHTTPServer, str]:
    site = Site()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            base = f"http://{self.headers['Host']}"
            path = self.path.split("?")[0]
            status, headers, body = site.status, list(site.headers), ""
            if path == "/robots.txt":
                status, headers, body = site.robots_status, [("Content-Type", "text/plain")], site.robots
            elif site.signed_in_only and "session=1" not in self.headers.get("Cookie", ""):
                status, headers = 302, [("Location", "/login?next=secret")]
            else:
                headers.append(("Content-Type", "text/html"))
                body = (f"<!doctype html><html lang=en><head>{site.head}</head><body>{site.body}</body></html>"
                        .replace("{base}", base))
            self.send_response(status)
            for name, value in headers:
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body.encode())))
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return site, server, f"http://127.0.0.1:{server.server_port}"
