"""Shared helpers for the stepper-ui acceptance tests. Not a test file."""
from __future__ import annotations

import json
import os
import re
import secrets
import subprocess  # nosec B404 - the tests start `python -m stepper` and a sleeper child
import sys
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
PORT = 8765
ORIGIN = f"http://127.0.0.1:{PORT}"
HEX32 = re.compile(r"^[0-9a-f]{32}$")
CSP = ("default-src 'self'; img-src 'self'; style-src 'self' 'unsafe-inline'; "
       "script-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


def new_secret() -> str:
    return secrets.token_hex(16)


def run_id(flow: str, clock: str = "15-28-03", day: str = "2026-12-14", num: int = 1) -> str:
    return f"{day}_{clock}_{flow}_{num:03d}"


def make_project(tmp_path: Path, monkeypatch) -> Path:
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "stepper.toml").write_text("version = 1\n")
    monkeypatch.setenv("STEPPER_HOME", str(proj))
    monkeypatch.chdir(proj)
    return proj


def step_row(num: int, status: str = "passed", **kw) -> dict:
    row = {"num": num, "description": f"step {num} does a thing", "action": "noop_echo",
           "status": status, "duration_ms": 12.5, "screenshots": [], "error": "",
           "skip_reason": "", "output": None}
    row.update(kw)
    return row


def write_run(project: Path, flow: str, *, clock: str = "15-28-03", num: int = 1,
              steps: list[dict] | None = None, finished: bool = True,
              screenshots: dict[str, bytes] | None = None, log_lines: int = 0,
              progress_only: bool = False) -> Path:
    """A run folder as the engine leaves it: finished (results.json + summary.json) or not."""
    rid = run_id(flow, clock, num=num)
    run = project / "reports" / rid
    (run / "screenshots").mkdir(parents=True)
    (run / "logs").mkdir()
    steps = steps if steps is not None else [step_row(1), step_row(2)]
    for name, data in (screenshots or {}).items():
        (run / "screenshots" / name).write_bytes(data)
    if log_lines:
        (run / "logs" / "run.log").write_text("\n".join(f"log line {i}" for i in range(log_lines)))
    if progress_only:
        (run / "progress.jsonl").write_text("".join(json.dumps(s) + "\n" for s in steps))
    elif finished:
        failed = sum(1 for s in steps if s["status"] == "failed")
        (run / "results.json").write_text(json.dumps({"test_id": rid, "steps": steps}))
        (run / "summary.json").write_text(json.dumps({
            "suite": flow, "started_at": f"2026-12-14T{clock.replace('-', ':')}",
            "total_steps": len(steps), "passed": sum(1 for s in steps if s["status"] == "passed"),
            "failed": failed, "skipped": 0, "total_duration_ms": 2000}))
    return run


# ── HTML ──────────────────────────────────────────────────────────────────────

def tags(html: str, name: str) -> list[str]:
    return re.findall(rf"<{name}\b[^>]*>", html, flags=re.I)


def attr(tag: str, name: str) -> str | None:
    m = re.search(rf"""\b{name}\s*=\s*(?:"([^"]*)"|'([^']*)')""", tag, flags=re.I)
    return (m.group(1) if m.group(1) is not None else m.group(2)) if m else None


def li_states(html: str) -> dict[str, str]:
    out = {}
    for tag in tags(html, "li"):
        n = attr(tag, "data-step")
        if n is not None:
            out[n] = attr(tag, "data-state")
    return out


def sections(html: str) -> dict[str, str]:
    out = {}
    for tag in tags(html, "section"):
        j = attr(tag, "data-job")
        if j is not None:
            out[j] = attr(tag, "data-state")
    return out


# ── the app under test ────────────────────────────────────────────────────────

def build(queue=None, stepper_root=None, on_quit=None, secret: str | None = None, cookie=True):
    from starlette.testclient import TestClient
    from stepper.ui.app import create_app

    secret = secret or new_secret()
    app = create_app(port=PORT, token=secret, queue=queue, stepper_root=stepper_root,
                     on_quit=on_quit)
    client = TestClient(app, base_url=ORIGIN)
    if cookie:
        client.cookies.set("stepper_ui", secret)
    return client, secret


class FakeQueue:
    """The six methods create_app needs, recording what it is asked."""

    def __init__(self, jobs=None, active=False):
        self.jobs = list(jobs or [])
        self._active = active
        self.submitted: list[list[str]] = []
        self.stopped: list[str] = []
        self.shutdowns = 0
        self.stop_result = True
        self.submit_error: Exception | None = None
        self.events: list[str] = []

    def submit(self, names):
        if self.submit_error:
            raise self.submit_error
        self.submitted.append(list(names))
        return [{"job_id": f"j{i}", "flow": n, "state": "queued", "run_id": None, "error": None}
                for i, n in enumerate(names)]

    def stop(self, job_id):
        self.stopped.append(job_id)
        return self.stop_result

    def tick(self):
        return None

    def snapshot(self):
        return [dict(j) for j in self.jobs]

    def active(self):
        return self._active

    def shutdown(self):
        self.shutdowns += 1
        self.events.append("shutdown")


def job(job_id="j1", flow="noop_smoke", state="running", run_id=None, error=None) -> dict:
    return {"job_id": job_id, "flow": flow, "state": state, "run_id": run_id, "error": error}


# ── SSE ───────────────────────────────────────────────────────────────────────

def parse_sse(text: str) -> list[tuple[str, object]]:
    events = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        name, data = None, []
        for line in block.split("\n"):
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].lstrip())
        if name:
            events.append((name, json.loads("\n".join(data)) if data else None))
    return events


def read_stream(client, path: str = "/live/stream", timeout: float = 90):
    """GET the stream in a thread; fail (not hang) when it never ends."""
    box: dict = {}

    def go():
        box["r"] = client.get(path)

    t = threading.Thread(target=go, daemon=True)
    t.start()
    t.join(timeout)
    assert not t.is_alive(), f"{path} did not end within {timeout}s"
    return box["r"]


def step_nums(events, job_id: str) -> set[int]:
    nums: set[int] = set()
    for name, data in events:
        if name == "state":
            for j in data["jobs"]:
                if j["job_id"] == job_id:
                    nums |= {s["num"] for s in j["steps"]}
        elif name == "job" and data.get("job_id") == job_id:
            nums |= {s["num"] for s in data.get("steps", [])}
        elif name == "step" and data["job_id"] == job_id:
            nums.add(data["step"]["num"])
    return nums


def final_states(events) -> dict[str, str]:
    out: dict[str, str] = {}
    for name, data in events:
        if name == "state":
            for j in data["jobs"]:
                out[j["job_id"]] = j["state"]
        elif name == "job":
            out[data["job_id"]] = data["state"]
    return out


# ── processes ─────────────────────────────────────────────────────────────────

SLEEP = "import time; time.sleep(120)"
TREE = ("import subprocess, sys, time\n"
        "g = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
        "open(sys.argv[1], 'w').write(str(g.pid))\n"
        "time.sleep(120)\n")


class Starter:
    """A `start` for RunQueue that launches real, harmless child processes."""

    def __init__(self, tmp_path: Path, code: str = SLEEP, extra_args=()):
        self.tmp_path, self.code, self.extra = tmp_path, code, tuple(extra_args)
        self.calls: list[str] = []
        self.procs: list[subprocess.Popen] = []

    def __call__(self, name, *args, **kwargs):
        self.calls.append(name)
        out = self.tmp_path / f"{name}-{len(self.calls)}.out"
        handle = open(out, "w")                                   # noqa: SIM115
        proc = subprocess.Popen(  # nosec B603 - our own interpreter and a fixed script
            [sys.executable, "-c", self.code, *self.extra], stdout=handle,
            stderr=subprocess.STDOUT, start_new_session=True)
        self.procs.append(proc)
        return {"started": True, "flow": name, "tag": new_secret(), "process": proc,
                "output_path": str(out)}

    def cleanup(self):
        import signal
        for p in self.procs:
            if p.poll() is None:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except OSError:
                    p.kill()
            p.wait()


def no_run_yet(name, tag, **kwargs):
    return None


def wait_for(cond, timeout: float = 30, step: float = 0.1):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        got = cond()
        if got:
            return got
        time.sleep(step)
    return cond()


def pid_gone(pid: int) -> bool:
    try:
        text = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return True
    return text.rsplit(")", 1)[1].split()[0] == "Z"


# ── the CLI ───────────────────────────────────────────────────────────────────

def cli_env(tmp_path: Path, project: Path) -> dict:
    env = dict(os.environ)
    env.update(HOME=str(tmp_path / "home"), XDG_CONFIG_HOME=str(tmp_path / "cfg"),
               XDG_DATA_HOME=str(tmp_path / "data"), STEPPER_HOME=str(project),
               BROWSER="true", PYTHONIOENCODING="utf-8")
    env["PYTHONPATH"] = os.pathsep.join(p for p in (str(REPO), env.get("PYTHONPATH")) if p)
    (tmp_path / "home").mkdir(exist_ok=True)
    return env


def stepper_cli(args, env, cwd, timeout: float = 90):
    return subprocess.run(  # nosec B603 - our own interpreter running our own CLI
        [sys.executable, "-m", "stepper", *args], env=env, cwd=str(cwd),
        capture_output=True, text=True, timeout=timeout)


def state_file(tmp_path: Path) -> Path:
    return tmp_path / "cfg" / "stepper" / "ui.json"


def http(port: int, path: str, *, secret: str | None = None, method: str = "GET",
         data: bytes | None = None, origin: bool = False, timeout: float = 20):
    import urllib.error
    import urllib.request

    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method)
    if secret:
        req.add_header("Cookie", f"stepper_ui={secret}")
    if origin:
        req.add_header("Origin", f"http://127.0.0.1:{port}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310 - loopback
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
