"""The computer's own scheduler, one backend per OS: launchd, crontab, Task Scheduler.

Each backend installs and removes the job for one schedules.json entry. The job runs
`python -m stepper schedule fire <id>` in the project folder, so a schedule runs with
the UI closed. When to install or remove is the caller's business, not this module's.
"""

from __future__ import annotations

import os
import platform
import plistlib
import re
import shlex
import shutil
import subprocess  # nosec B404 - runs the OS's own scheduler tools with argv lists, never user input
import sys
import xml.etree.ElementTree as ET  # nosec B405 - builds Task Scheduler XML, never parses it
from contextlib import contextmanager
from collections import namedtuple
from pathlib import Path

from stepper.bootstrap import project as _project
from stepper.engine.reporter import run_lock
from stepper.schedules import store

TOOL_TIMEOUT_S = 30
LABEL = "com.stepper.schedule."
_ID = re.compile(r"^[0-9a-f]{8}$")
_NS = "http://schemas.microsoft.com/windows/2004/02/mit/task"
_DAY_NAMES = {"mon": "Monday", "tue": "Tuesday", "wed": "Wednesday", "thu": "Thursday",
              "fri": "Friday", "sat": "Saturday", "sun": "Sunday"}
_WEEKDAY = {"sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6}

Job = namedtuple("Job", "argv cwd env log")


class JobError(Exception):
    """The OS job could not be installed or removed; the message says why."""


class UnsupportedOS(JobError):
    """No backend for this operating system."""


def _check_id(schedule_id) -> str:
    if not isinstance(schedule_id, str) or not _ID.fullmatch(schedule_id):
        raise JobError(f"schedule id {schedule_id!r} is not valid; use 8 lowercase hex characters")
    return schedule_id


def _no_breaks(label: str, value: str) -> None:
    if "\n" in value or "\r" in value:
        raise JobError(f"the {label} {value!r} holds a line break; a job cannot hold it safely")


def job_command(project, schedule_id) -> Job:
    """What every backend runs: argv, working directory, environment, log file."""
    sid = _check_id(schedule_id)
    root = os.path.abspath(project)
    python = sys.executable
    _no_breaks("project path", root)
    _no_breaks("Python path", python)
    env = {_project.ENV_VAR: root}
    if _project.is_source_checkout():
        checkout = str(_project.PACKAGE_ROOT.parent)
        _no_breaks("checkout path", checkout)
        env["PYTHONPATH"] = checkout
    log = os.path.join(root, "schedules", f"{sid}.log")
    return Job([python, "-m", "stepper", "schedule", "fire", sid], root, env, log)


def _prepare(entry, project) -> tuple[Job, int, int]:
    problem = store.validate(entry)
    if problem:
        raise JobError(f"schedule entry is not valid: {problem}")
    job = job_command(project, entry["id"])
    hour, minute = map(int, (entry.get("at") or "00:00").split(":"))
    return job, hour, minute


def _hours(entry, hour: int) -> list[int]:
    if entry["kind"] != "every":
        return [hour]
    step = entry["every_hours"]
    return sorted((hour + k * step) % 24 for k in range(24 // step))


def _tool(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise JobError(f"{name} was not found on PATH; Stepper needs it to manage the schedule's job")
    return found


def _run(name: str, args: list[str], stdin: bytes | None = None, check: bool = True):
    argv = [_tool(name), *args]
    try:
        done = subprocess.run(  # nosec B603 - argv list, no shell; tool found on PATH, args built here from a validated entry
            argv, input=stdin, capture_output=True, timeout=TOOL_TIMEOUT_S, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise JobError(f"{name} {' '.join(args)} could not run: {exc}") from exc
    if check and done.returncode != 0:
        detail = (done.stderr or done.stdout).decode("utf-8", "replace").strip()
        raise JobError(f"{name} {' '.join(args)} failed (exit {done.returncode}): {detail}")
    return done


@contextmanager
def _table_lock(project):
    """The store's own lock, held across a crontab read and rewrite."""
    root = store._root(project)
    lock = root / "schedules.lock"
    try:
        root.mkdir(parents=True, exist_ok=True)
        handle = run_lock.hold_waiting(lock, store.LOCK_WAIT_S)
    except (TimeoutError, OSError) as exc:
        raise JobError(f"cannot lock {lock} to change the crontab: {exc}") from exc
    try:
        yield
    finally:
        run_lock.release(handle)


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except OSError as exc:
        raise JobError(f"cannot write {path}: {exc}") from exc
    finally:
        tmp.unlink(missing_ok=True)


def _make_dir(path: Path) -> None:
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise JobError(f"cannot create {path}: {exc}") from exc


# ── cron ─────────────────────────────────────────────────────────────────────

class CronBackend:
    name = "cron"

    @staticmethod
    def _marker(sid: str) -> bytes:
        return f"# stepper-schedule:{sid}".encode()

    def _read(self) -> list[bytes]:
        done = _run("crontab", ["-l"], check=False)
        if done.returncode != 0:
            if b"no crontab for" in done.stderr:
                return []
            detail = done.stderr.decode("utf-8", "replace").strip()
            raise JobError(f"crontab -l failed (exit {done.returncode}): {detail}; nothing was written")
        return done.stdout.splitlines(keepends=True)

    def _others(self, lines: list[bytes], sid: str) -> list[bytes]:
        marker = self._marker(sid)
        return [ln for ln in lines if not ln.rstrip(b"\r\n").endswith(marker)]

    @staticmethod
    def _sq(value: str) -> str:
        return "'" + str(value).replace("'", "'\\''") + "'"

    def _line(self, entry, job: Job, hour: int, minute: int) -> str:
        if entry["kind"] == "weekly":
            dow = ",".join(str(n) for n in sorted(_WEEKDAY[d] for d in entry["days"]))
        else:
            dow = "*"
        hours = ",".join(map(str, _hours(entry, hour)))
        q = shlex.quote
        sq = self._sq
        env = [f"{_project.ENV_VAR}={sq(job.env[_project.ENV_VAR])}"]
        if "PYTHONPATH" in job.env:
            env.append(f"PYTHONPATH={sq(job.env['PYTHONPATH'])}")
        command = (f"cd {sq(job.cwd)} && {' '.join(env)} {q(job.argv[0])} "
                   f"{' '.join(job.argv[1:])} >> {sq(job.log)} 2>&1")
        return f"{minute} {hours} * * {dow} {command.replace('%', chr(92) + '%')} # stepper-schedule:{entry['id']}"

    def _install_table(self, lines: list[bytes]) -> None:
        _run("crontab", [], stdin=b"".join(lines))

    def install(self, entry, project) -> dict:
        job, hour, minute = _prepare(entry, project)
        _make_dir(Path(job.log).parent)
        with _table_lock(project):
            lines = self._others(self._read(), entry["id"])
            if lines and not lines[-1].endswith((b"\n", b"\r")):
                lines[-1] += b"\n"
            lines.append((self._line(entry, job, hour, minute) + "\n").encode())
            self._install_table(lines)
        return {"backend": "cron", "path": "crontab"}

    def uninstall(self, schedule_id, project) -> None:
        sid = _check_id(schedule_id)
        with _table_lock(project):
            lines = self._read()
            kept = self._others(lines, sid)
            if len(kept) != len(lines):
                self._install_table(kept)


# ── launchd ──────────────────────────────────────────────────────────────────

class LaunchdBackend:
    name = "launchd"

    @staticmethod
    def _plist(sid: str) -> Path:
        return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}{sid}.plist"

    @staticmethod
    def _interval(entry, hour: int, minute: int):
        times = [{"Hour": h, "Minute": minute} for h in _hours(entry, hour)]
        if entry["kind"] == "weekly":
            times = [{"Weekday": _WEEKDAY[d], **t} for d in entry["days"] for t in times]
        return times[0] if len(times) == 1 else times

    def install(self, entry, project) -> dict:
        job, hour, minute = _prepare(entry, project)
        sid = entry["id"]
        plist = self._plist(sid)
        data = {
            "Label": f"{LABEL}{sid}",
            "ProgramArguments": job.argv,
            "EnvironmentVariables": job.env,
            "WorkingDirectory": job.cwd,
            "StandardOutPath": job.log,
            "StandardErrorPath": job.log,
            "StartCalendarInterval": self._interval(entry, hour, minute),
        }
        _make_dir(Path(job.log).parent)
        _write_atomic(plist, plistlib.dumps(data))
        domain = f"gui/{os.getuid()}"
        _run("launchctl", ["bootout", f"{domain}/{LABEL}{sid}"], check=False)  # not loaded is fine
        try:
            _run("launchctl", ["bootstrap", domain, str(plist)])
        except JobError:
            plist.unlink(missing_ok=True)
            raise
        return {"backend": "launchd", "path": str(plist)}

    def uninstall(self, schedule_id, project) -> None:
        sid = _check_id(schedule_id)
        _run("launchctl", ["bootout", f"gui/{os.getuid()}/{LABEL}{sid}"], check=False)
        try:
            self._plist(sid).unlink(missing_ok=True)
        except OSError as exc:
            raise JobError(f"cannot remove {self._plist(sid)}: {exc}") from exc


# ── Task Scheduler ───────────────────────────────────────────────────────────

class SchtasksBackend:
    name = "schtasks"

    @staticmethod
    def _task(sid: str) -> str:
        return f"\\Stepper\\{sid}"

    @staticmethod
    def _files(project, sid: str) -> tuple[Path, Path]:
        folder = store.state_dir(project)
        return folder / f"{sid}.cmd", folder / f"{sid}.xml"

    @staticmethod
    def _cmd_text(job: Job) -> str:
        for label, value in [("project path", job.cwd), ("Python path", job.argv[0]),
                             *[("environment value", v) for v in job.env.values()]]:
            if any(c in value for c in '"%!'):
                raise JobError(f"the {label} {value!r} holds a \", % or ! that the .cmd would expand")
        lines = ["@echo off"]
        lines += [f'set "{k}={v}"' for k, v in job.env.items()]
        lines.append(f'cd /d "{job.cwd}"')
        lines.append(f'"{job.argv[0]}" {" ".join(job.argv[1:])} >> "{job.log}" 2>&1')
        return "\r\n".join(lines) + "\r\n"

    @staticmethod
    def _xml(entry, cmd: Path, hour: int, minute: int) -> bytes:
        def sub(parent, tag, text=None):
            node = ET.SubElement(parent, f"{{{_NS}}}{tag}")
            if text is not None:
                node.text = text
            return node

        ET.register_namespace("", _NS)
        root = ET.Element(f"{{{_NS}}}Task", {"version": "1.2"})
        trigger = sub(sub(root, "Triggers"), "CalendarTrigger")
        if entry["kind"] == "every":
            step = entry["every_hours"]
            rep = sub(trigger, "Repetition")
            sub(rep, "Interval", f"PT{step}H")
            sub(rep, "Duration", f"PT{24 - step}H")
        sub(trigger, "StartBoundary", f"2000-01-01T{hour:02d}:{minute:02d}:00")
        sub(trigger, "Enabled", "true")
        if entry["kind"] == "weekly":
            week = sub(trigger, "ScheduleByWeek")
            days = sub(week, "DaysOfWeek")
            for day in entry["days"]:
                sub(days, _DAY_NAMES[day])
            sub(week, "WeeksInterval", "1")
        else:
            sub(sub(trigger, "ScheduleByDay"), "DaysInterval", "1")
        sub(sub(root, "Settings"), "StartWhenAvailable", "true")
        sub(sub(sub(root, "Actions"), "Exec"), "Command", str(cmd))
        return ET.tostring(root, encoding="UTF-16")

    def install(self, entry, project) -> dict:
        job, hour, minute = _prepare(entry, project)
        sid = entry["id"]
        cmd_text = self._cmd_text(job)
        cmd, xml = self._files(project, sid)
        _make_dir(cmd.parent)
        _write_atomic(cmd, cmd_text.encode("utf-8"))
        _write_atomic(xml, self._xml(entry, cmd, hour, minute))
        _run("schtasks", ["/Create", "/XML", str(xml), "/TN", self._task(sid), "/F"])
        return {"backend": "schtasks", "path": self._task(sid)}

    def uninstall(self, schedule_id, project) -> None:
        sid = _check_id(schedule_id)
        task = self._task(sid)
        done = _run("schtasks", ["/Delete", "/TN", task, "/F"], check=False)
        if done.returncode != 0:
            # A failed delete is fine when the task is gone; ask rather than read the text.
            if _run("schtasks", ["/Query", "/TN", task], check=False).returncode == 0:
                detail = (done.stderr or done.stdout).decode("utf-8", "replace").strip()
                raise JobError(f"schtasks /Delete /TN {task} failed (exit {done.returncode}) "
                               f"and the task is still there: {detail}")
        for path in self._files(project, sid):
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                raise JobError(f"cannot remove {path}: {exc}") from exc


def backend_for(system: str | None = None):
    """The backend for `system`, or for this machine; raises UnsupportedOS."""
    system = system if system is not None else platform.system()
    found = {"Darwin": LaunchdBackend, "Linux": CronBackend, "Windows": SchtasksBackend}.get(system)
    if found is None:
        raise UnsupportedOS(f"scheduling is not supported on {system!r}; use macOS, Linux or Windows")
    return found()
