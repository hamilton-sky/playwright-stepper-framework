"""
The schedules.json store: its shape, validation, safe writes and next run time.

Pure data. It knows nothing about the OS scheduler, and nothing about whether a
flow name resolves. `edit` is the only writer of the user's schedules.json.
"""

from __future__ import annotations

import json
import os
import re
import secrets
from datetime import datetime, timedelta
from pathlib import Path

from stepper.bootstrap import project as _project
from stepper.engine.reporter import run_lock

VERSION = 1
KINDS = ("daily", "weekly", "every")
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
EVERY_HOURS = (1, 2, 3, 4, 6, 8, 12)
MAX_FLOWS = 20
MAX_LABEL = 60
LOCK_WAIT_S = 10

_ID = re.compile(r"^[0-9a-f]{8}$")
_TIME = re.compile(r"^([01][0-9]|2[0-3]):([0-5][0-9])$")
_FLOW = re.compile(r"^[a-z][a-z0-9_]{1,63}$")  # the pattern of agent_api._NAME


class ScheduleFileError(ValueError):
    """schedules.json (or its lock) cannot be used; nothing was changed."""


def _root(project) -> Path:
    if project is not None:
        return Path(project)
    found = _project.require_project()
    if found is None:
        raise _project.NoProject()
    return found


def schedules_path(project=None) -> Path:
    return _root(project) / "schedules.json"


def state_dir(project) -> Path:
    return _root(project) / "schedules"


# ── validation ───────────────────────────────────────────────────────────────

def _bad_time(value) -> str | None:
    if isinstance(value, str) and _TIME.fullmatch(value):
        return None
    shown = value if isinstance(value, str) else repr(value)
    return f"{shown} is not a time; use HH:MM, 00:00-23:59"


def validate(entry) -> str | None:
    """Why `entry` is wrong, or None."""
    if not isinstance(entry, dict):
        return f"entry must be an object, not {type(entry).__name__}"
    sid = entry.get("id")
    if not isinstance(sid, str) or not _ID.fullmatch(sid):
        return f"id {sid!r} is not valid; use 8 lowercase hex characters"
    kind = entry.get("kind")
    if kind not in KINDS:
        return f"kind {kind!r} is not valid; use one of {', '.join(KINDS)}"

    at = entry.get("at")
    if at is None:
        if kind != "every":
            return f"at is required for a {kind} schedule; use HH:MM, 00:00-23:59"
    else:
        problem = _bad_time(at)
        if problem:
            return problem

    if kind == "weekly":
        days = entry.get("days")
        if not isinstance(days, list) or not days:
            return "days must be a non-empty list of mon..sun for a weekly schedule"
        for day in days:
            if day not in DAYS:
                return f"days has {day!r}, which is not one of {', '.join(DAYS)}"
        if len(set(days)) != len(days):
            return f"days {days} has a duplicate; list each day once"
        if days != sorted(days, key=DAYS.index):
            return f"days {days} must be in week order, mon..sun"
    elif "days" in entry:
        return f"days is only for a weekly schedule, not {kind}"

    if kind == "every":
        hours = entry.get("every_hours")
        if type(hours) is not int or hours not in EVERY_HOURS:
            return (f"every_hours must be one of {', '.join(map(str, EVERY_HOURS))}"
                    f" (got {hours!r})")
    elif "every_hours" in entry:
        return f"every_hours is only for an every schedule, not {kind}"

    flows = entry.get("flows")
    if not isinstance(flows, list) or not 1 <= len(flows) <= MAX_FLOWS:
        return f"flows must be a list of 1 to {MAX_FLOWS} flow names"
    for name in flows:
        if not isinstance(name, str) or not _FLOW.fullmatch(name):
            return f"flows has {name!r}, which is not a flow name"

    label = entry.get("label")
    if label is not None:
        if not isinstance(label, str):
            return f"label must be text, not {type(label).__name__}"
        if len(label) > MAX_LABEL:
            return f"label is {len(label)} characters; the limit is {MAX_LABEL}"
        if not label.isprintable():
            return "label must not contain control characters or newlines"

    if "paused" in entry and not isinstance(entry["paused"], bool):
        return f"paused must be true or false, not {entry['paused']!r}"
    return None


def _check_all(entries, where: str) -> None:
    seen = set()
    for index, entry in enumerate(entries):
        problem = validate(entry)
        if problem:
            raise ScheduleFileError(f"{where}: schedule {index + 1}: {problem}")
        if entry["id"] in seen:
            raise ScheduleFileError(f"{where}: id {entry['id']} appears twice")
        seen.add(entry["id"])


# ── load / edit ──────────────────────────────────────────────────────────────

def load(project=None) -> list[dict]:
    """The entries; [] when there is no file. Raises ScheduleFileError, never drops."""
    path = schedules_path(project)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError) as exc:
        raise ScheduleFileError(f"{path} cannot be read: {exc}") from exc
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise ScheduleFileError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or data.get("version") != VERSION \
            or not isinstance(data.get("schedules"), list):
        raise ScheduleFileError(
            f'{path} must look like {{"version": {VERSION}, "schedules": [...]}}')
    _check_all(data["schedules"], str(path))
    return data["schedules"]


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{secrets.token_hex(3)}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def edit(project, change) -> list[dict]:
    """Load, apply `change(entries) -> new entries`, validate, write. The only writer."""
    root = _root(project)
    lock = root / "schedules.lock"
    if not root.is_dir():
        raise ScheduleFileError(f"project folder {root} does not exist; "
                                f"nothing was written")
    try:
        handle = run_lock.hold_waiting(lock, LOCK_WAIT_S)
    except TimeoutError as exc:
        raise ScheduleFileError(
            f"another Stepper process is changing schedules.json ({lock} is held); "
            f"try again in a moment") from exc
    except OSError as exc:
        raise ScheduleFileError(f"cannot lock {lock}: {exc}") from exc
    try:
        path = root / "schedules.json"
        entries = change(load(root))
        if not isinstance(entries, list):
            raise ScheduleFileError(f"{path}: the change returned {type(entries).__name__}, "
                                    f"not a list of schedules")
        _check_all(entries, str(path))
        _write_atomic(path, json.dumps({"version": VERSION, "schedules": entries}, indent=2) + "\n")
        return entries
    finally:
        run_lock.release(handle)


def new_id(existing) -> str:
    taken = {e.get("id") for e in existing}
    while True:
        candidate = secrets.token_hex(4)
        if candidate not in taken:
            return candidate


# ── times ────────────────────────────────────────────────────────────────────

def _minutes(at: str | None) -> int:
    hour, minute = (at or "00:00").split(":")
    return int(hour) * 60 + int(minute)


def next_run(entry: dict, now: datetime) -> datetime | None:
    """The first run strictly after `now` (naive local time); None when paused."""
    if entry.get("paused"):
        return None
    start = _minutes(entry.get("at"))
    kind = entry["kind"]
    if kind == "every":
        step = entry["every_hours"] * 60
        times = sorted({(start + k * step) % 1440 for k in range(24 * 60 // step)})
    else:
        times = [start]
    days = {DAYS.index(d) for d in entry["days"]} if kind == "weekly" else set(range(7))
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    for offset in range(8):
        day = midnight + timedelta(days=offset)
        if day.weekday() not in days:
            continue
        for minutes in times:
            candidate = day + timedelta(minutes=minutes)
            if candidate > now:
                return candidate
    return None  # unreachable for a valid entry


def describe(entry: dict) -> str:
    at = entry.get("at") or "00:00"
    kind = entry["kind"]
    if kind == "daily":
        return f"Daily at {at}"
    if kind == "weekly":
        return f"{', '.join(d.capitalize() for d in entry['days'])} at {at}"
    return f"Every {entry['every_hours']} hours from {at}"


# ── last result ──────────────────────────────────────────────────────────────

def _last_path(project, schedule_id) -> Path:
    if not isinstance(schedule_id, str) or not _ID.fullmatch(schedule_id):
        raise ValueError(f"id {schedule_id!r} is not a schedule id")
    return state_dir(project) / f"{schedule_id}.last.json"


def read_last(project, schedule_id) -> dict | None:
    try:
        path = _last_path(project, schedule_id)
        got = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None
    return got if isinstance(got, dict) else None


def write_last(project, schedule_id, result: dict) -> None:
    _write_atomic(_last_path(project, schedule_id), json.dumps(result, indent=2) + "\n")
