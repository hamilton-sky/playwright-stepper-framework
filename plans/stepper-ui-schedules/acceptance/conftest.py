"""Shared harness for the stepper-ui-schedules acceptance tests.

Nothing here reaches the real crontab, launchctl or schtasks: fakes sit first on
PATH, HOME and STEPPER_HOME are temp folders.
"""
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import textwrap
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[3]
PORT = 8765
ORIGIN = f"http://127.0.0.1:{PORT}"
RUN_A = "2026-12-14_15-28-03_db_smoke_001"
RUN_B = "2026-12-14_16-00-00_sd_happy_path_001"
RUN_C = "2026-12-14_17-00-00_db_smoke_001"
ID_RE = re.compile(r"\b[0-9a-f]{8}\b")

_CRONTAB = """#!/bin/sh
# fake crontab: the table lives in $CRONTAB_FILE
case "$1" in
  -l)
    if [ -n "$CRONTAB_FAIL" ]; then echo "crontab: cannot read the table" >&2; exit 1; fi
    if [ -f "$CRONTAB_FILE" ]; then cat "$CRONTAB_FILE"; else echo "no crontab for tester" >&2; exit 1; fi
    ;;
  *)
    if [ -n "$CRONTAB_FAIL_WRITE" ]; then cat >/dev/null; echo "crontab: cannot write the table" >&2; exit 1; fi
    if [ -z "$1" ] || [ "$1" = "-" ]; then cat > "$CRONTAB_FILE.tmp"; else cat "$1" > "$CRONTAB_FILE.tmp"; fi
    mv "$CRONTAB_FILE.tmp" "$CRONTAB_FILE"
    echo x >> "$CRONTAB_FILE.writes"
    ;;
esac
"""

_LOGGER = """#!/bin/sh
printf '%%s\\n' "$*" >> "$FAKE_LOG_DIR/%(name)s.log"
if [ -n "$%(fail)s" ]; then echo "%(name)s: failed on purpose" >&2; exit 1; fi
exit 0
"""


def _script(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _make_project(folder: Path) -> Path:
    from stepper.bootstrap import project
    folder.mkdir(parents=True, exist_ok=True)
    project.init_project(folder)
    return folder.resolve()


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A temp HOME and project, fake OS schedulers first on PATH, Linux pretended."""
    import platform
    home = tmp_path / "home"
    home.mkdir()
    proj = _make_project(tmp_path / "proj")
    fake = tmp_path / "bin"
    fake.mkdir()
    logs = tmp_path / "fakelogs"
    logs.mkdir()
    _script(fake / "crontab", _CRONTAB)
    _script(fake / "launchctl", _LOGGER % {"name": "launchctl", "fail": "LAUNCHCTL_FAIL"})
    _script(fake / "schtasks", _LOGGER % {"name": "schtasks", "fail": "SCHTASKS_FAIL"})
    shim = tmp_path / "shim"
    shim.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("STEPPER_HOME", str(proj))
    monkeypatch.setenv("PATH", f"{fake}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("CRONTAB_FILE", str(tmp_path / "crontab.table"))
    monkeypatch.setenv("FAKE_LOG_DIR", str(logs))
    monkeypatch.setenv("STEPPER_DB_PATH", str(tmp_path / "stepper.db"))
    for k in ("CRONTAB_FAIL", "CRONTAB_FAIL_WRITE", "LAUNCHCTL_FAIL", "SCHTASKS_FAIL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    return SimpleNamespace(
        tmp=tmp_path, home=home, proj=proj, fake=fake, shim=shim, mp=monkeypatch,
        table=tmp_path / "crontab.table", logs=logs,
        reports=proj / "reports", schedules_json=proj / "schedules.json",
        schedules_dir=proj / "schedules",
    )


def cli(env, *args, input=None, extra_env=None, shim_system=None, cwd=None, timeout=300):
    """Run `python3 -m stepper ...` the way a user does; .out is stdout+stderr."""
    e = dict(os.environ)
    e.pop("PYTHONSTARTUP", None)
    pypath = [str(REPO)]
    if shim_system:
        (env.shim / "sitecustomize.py").write_text(
            f"import platform\nplatform.system = lambda: {shim_system!r}\n")
        pypath.insert(0, str(env.shim))
    e["PYTHONPATH"] = os.pathsep.join(pypath + ([e["PYTHONPATH"]] if e.get("PYTHONPATH") else []))
    e.update(extra_env or {})
    p = subprocess.run([sys.executable, "-m", "stepper", *args], input=input, text=True,
                       capture_output=True, cwd=str(cwd or env.tmp), env=e, timeout=timeout,
                       stdin=None if input is not None else subprocess.DEVNULL)
    p.out = (p.stdout or "") + (p.stderr or "")
    return p


def assert_refused(p):
    """A refusal from a command that exists: exit 1 or 2, not argparse's unknown command."""
    assert "invalid choice" not in p.out, p.out
    assert p.returncode in (1, 2), p.out


def project_flow(name="my_noop_flow"):
    """Save a small browser-free flow into the project folder; returns its path."""
    from stepper import agent_api
    r = agent_api.save_flow({"steps": [{"action": "noop_set", "description": "store a count",
                                        "extra": {"key": "widgets", "value": 3}}]},
                            name, "noop")
    assert r.get("saved"), r
    return Path(r["path"])


def make_run(proj, run_id=RUN_A, status="passed", shots=("step_01.png",)):
    run = proj / "reports" / run_id
    (run / "screenshots").mkdir(parents=True)
    (run / "logs").mkdir()
    label = re.match(r"^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}_(.+)_\d{3}$", run_id).group(1)
    steps = [{"num": 1, "action": "db_execute", "description": "make table", "status": status,
              "duration_ms": 10, "screenshots": list(shots), "error": ""}]
    (run / "results.json").write_text(json.dumps({"test_id": run_id, "steps": steps}))
    ok = status == "passed"
    (run / "summary.json").write_text(json.dumps({
        "suite": label, "started_at": run_id[:10] + "T" + run_id[11:19].replace("-", ":"),
        "total_steps": 1, "passed": int(ok), "failed": int(not ok), "skipped": 0,
        "total_duration_ms": 10}))
    for s in shots:
        (run / "screenshots" / s).write_bytes(b"\x89PNG\r\n\x1a\nfake")
    (run / "logs" / "run.log").write_text("line 1\n")
    return run


class LockHolder:
    """Holds reports/<run>/run.lock from another process, the way a live run does."""

    CODE = textwrap.dedent("""
        import sys
        from pathlib import Path
        from stepper.engine.reporter import run_lock
        h = run_lock.hold(Path(sys.argv[1]))
        print("held", flush=True)
        sys.stdin.read()
        run_lock.release(h)
    """)

    def __init__(self, path):
        e = dict(os.environ)
        e["PYTHONPATH"] = str(REPO)
        self.proc = subprocess.Popen([sys.executable, "-c", self.CODE, str(path)], text=True,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, env=e)
        line = self.proc.stdout.readline()
        if line.strip() != "held":
            err = self.proc.stderr.read()
            self.proc.kill()
            raise AssertionError(f"could not hold the run lock: {err}")

    def release(self):
        if self.proc.poll() is None:
            self.proc.stdin.close()
            self.proc.wait(timeout=30)


@pytest.fixture
def running(env):
    """make a run folder whose process 'is still going'."""
    holders = []

    def _running(run_id=RUN_A, **kw):
        run = make_run(env.proj, run_id, **kw)
        holders.append(LockHolder(run / "run.lock"))
        return run

    yield _running
    for h in holders:
        h.release()


@pytest.fixture
def secret():
    return secrets.token_urlsafe(32)


@pytest.fixture
def ui(env, secret):
    from starlette.testclient import TestClient
    from stepper.ui.app import create_app
    c = TestClient(create_app(port=PORT, token=secret), base_url=ORIGIN, follow_redirects=False)
    c.cookies.set("stepper_ui", secret)
    env.secret = secret
    return c


def post(client, path, data=None, **headers):
    h = {"Origin": ORIGIN}
    h.update(headers)
    return client.post(path, data=data or {}, headers=h)


def schedule_ids(env):
    from stepper import agent_api
    return [s["id"] for s in agent_api.list_schedules()["schedules"]]


def add_cli(env, *flows, spec=("--daily", "09:00"), label=None, **kw):
    args = ["schedule", "add"]
    for f in flows:
        args += ["--flow", f]
    args += list(spec)
    if label:
        args += ["--label", label]
    p = cli(env, *args, **kw)
    assert p.returncode == 0, p.out
    m = ID_RE.search(p.out)
    assert m, p.out
    return m.group(0)
