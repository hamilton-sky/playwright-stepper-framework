import json
import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Queue
from threading import Thread

import pytest


@pytest.fixture
def local_page():
    input_events = Queue()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            body = b"""<!doctype html><title>Local form</title>
                <input id="entry" type="password">
                <input id="locked" type="password" readonly>
                <script>
                for (const field of document.querySelectorAll('input')) {
                    field.addEventListener('input', () =>
                        fetch('/input', {method: 'POST', body: field.value, keepalive: true}));
                }
                </script>"""
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            input_events.put(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(204)
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/account/login", input_events
        finally:
            server.shutdown()
            worker.join()


@pytest.fixture
def run_flow(tmp_path):
    def run(steps, *, variables=None, options=()):
        workflow = tmp_path / "acceptance.json"
        workflow.write_text(json.dumps({
            "name": "Guards acceptance",
            "variables": variables or {},
            "steps": steps,
        }), encoding="utf-8")
        summary = tmp_path / "ci.json"
        env = {
            **os.environ,
            "STEPPER_HOME": str(tmp_path),
            "STEPPER_DB_PATH": str(tmp_path / "case.sqlite"),
            "BROWSER_EXECUTABLE_PATH": os.environ.get("BROWSER_EXECUTABLE_PATH", "/usr/bin/chromium"),
        }
        try:
            return subprocess.run(
                [sys.executable, "-m", "stepper", "run", str(workflow),
                 "--ci", "--ci-output", str(summary), "--screenshots", "failures", *options],
                env=env, capture_output=True, text=True, timeout=60,
            )
        except subprocess.TimeoutExpired:
            pytest.fail("Stepper CLI timed out", pytrace=False)

    return run
