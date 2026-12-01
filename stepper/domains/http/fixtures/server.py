"""
A tiny todo API on loopback, for the `http` workflows.

The http domain points at an app that is already running; it starts nothing.
So that `http_smoke` can run with no app of your own, no network and no
credentials, this serves a small in-memory todo API from the standard library:

    python stepper/domains/http/fixtures/server.py --port 8096
    STEPPER_HTTP_BASE_URL=http://127.0.0.1:8096 python stepper/main.py run http_smoke

    GET    /todos          every todo, oldest first
    POST   /todos          {"title": str, "completed"?: bool} -> 201 and the todo
    GET    /todos/<id>     the todo, or 404 {"error": ...}
    PATCH  /todos/<id>     merge {"title"?, "completed"?} -> 200 and the todo
    DELETE /todos/<id>     204, or 404 {"error": ...}

A bad body is a 400 {"error": ...}, and any other path is a 404. Ids are
numbers from 1. Everything is lost when the process stops, which is the point:
each run starts clean.

A flow passing here proves the domain's actions work end to end through the
engine. It says nothing about your own app; point STEPPER_HTTP_BASE_URL at
that to check it.
"""
from __future__ import annotations

import argparse
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_ITEM = re.compile(r"^/todos/(\d+)$")


class Store:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.todos: dict[int, dict] = {}
        self.next_id = 1


def make_handler(store: Store) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:   # quiet: the run's log is the report
            pass

        # ── plumbing ────────────────────────────────────────────────────────
        def _send(self, status: int, body=None) -> None:
            data = b"" if body is None else json.dumps(body).encode()
            self.send_response(status)
            if body is not None:
                self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _body(self) -> tuple[dict | None, str]:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            try:
                body = json.loads(raw or b"null")
            except ValueError:
                return None, "the body is not JSON"
            if not isinstance(body, dict):
                return None, "the body must be a JSON object"
            return body, ""

        @staticmethod
        def _check(body: dict, *, creating: bool) -> str:
            if creating and "title" not in body:
                return "title is required"
            if "title" in body and not (isinstance(body["title"], str) and body["title"].strip()):
                return "title must be a non-empty string"
            if "completed" in body and not isinstance(body["completed"], bool):
                return "completed must be true or false"
            unknown = set(body) - {"title", "completed"}
            if unknown:
                return f"unknown field(s): {sorted(unknown)}"
            return ""

        def _item_id(self) -> int | None:
            m = _ITEM.match(self.path.split("?", 1)[0])
            return int(m.group(1)) if m else None

        def _not_found(self) -> None:
            self._send(404, {"error": f"no such path or todo: {self.path}"})

        # ── routes ──────────────────────────────────────────────────────────
        def do_GET(self) -> None:
            if self.path.split("?", 1)[0] == "/todos":
                with store.lock:
                    return self._send(200, list(store.todos.values()))
            todo_id = self._item_id()
            with store.lock:
                todo = store.todos.get(todo_id) if todo_id is not None else None
            if todo_id is None:
                return self._not_found()
            if todo is None:
                return self._send(404, {"error": f"todo {todo_id} not found"})
            self._send(200, todo)

        def do_POST(self) -> None:
            if self.path.split("?", 1)[0] != "/todos":
                return self._not_found()
            body, problem = self._body()
            problem = problem or self._check(body, creating=True)
            if problem:
                return self._send(400, {"error": problem})
            with store.lock:
                todo = {"id": store.next_id, "title": body["title"],
                        "completed": body.get("completed", False)}
                store.todos[todo["id"]] = todo
                store.next_id += 1
            self._send(201, todo)

        def do_PATCH(self) -> None:
            todo_id = self._item_id()
            if todo_id is None:
                return self._not_found()
            body, problem = self._body()
            problem = problem or self._check(body, creating=False)
            if problem:
                return self._send(400, {"error": problem})
            with store.lock:
                todo = store.todos.get(todo_id)
                if todo is not None:
                    todo.update(body)
            if todo is None:
                return self._send(404, {"error": f"todo {todo_id} not found"})
            self._send(200, todo)

        def do_DELETE(self) -> None:
            todo_id = self._item_id()
            if todo_id is None:
                return self._not_found()
            with store.lock:
                todo = store.todos.pop(todo_id, None)
            if todo is None:
                return self._send(404, {"error": f"todo {todo_id} not found"})
            self._send(204)

    return Handler


def make_server(host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
    """A server with an empty store; port 0 picks a free one (see server_address)."""
    server = ThreadingHTTPServer((host, port), make_handler(Store()))
    server.daemon_threads = True
    return server


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8096)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    server = make_server(args.host, args.port)
    print(f"http fixtures (todo API) on http://{args.host}:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
