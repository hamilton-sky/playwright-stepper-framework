"""
Protected mode: run only the flows an owner wrote down, and only reads.

    stepper run health --approved /srv/approved.json
    stepper mcp --approved /srv/approved.json

The approved file holds the flows themselves, the one address they may call and the folder
their reports go to. What is not on the short lists below is refused before anything of a
project is loaded and before any request is sent, so a step key or an action added to
Stepper later is refused until it is put here on purpose. See docs/protected-mode.md.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

#: The actions an approved flow may use, and the `extra` keys of each.
ACTIONS = {
    "http_request": frozenset({"method", "path"}),
    "http_assert_status": frozenset({"expected"}),
    "http_assert_json": frozenset({"path", "equals", "contains", "length", "exists"}),
}
METHODS = ("GET", "HEAD")
STEP_KEYS = frozenset({"action", "description", "extra"})

#: Each optional setting: its default, the least and the most it may be.
LIMITS = {
    "time_limit_s": (60, 5, 3600),
    "max_steps": (50, 1, 500),
    "keep_runs": (200, 1, 10_000),
}
_REQUIRED = ("version", "base_url", "folder", "flows")
_VERSION = 1
_MAX_FILE_BYTES = 1024 * 1024
_FLOW_NAME = re.compile(r"[a-z][a-z0-9_]{1,63}")

#: Marks a folder that protected mode made. It deletes old reports there, so it never
#: works in a folder that held something before.
MARKER = ".stepper-protected"


#: The exit code of a run refused because another one is going ("try again later" in sysexits.h).
EXIT_BUSY = 75

#: What a run started by the server keeps of the server's environment: where Python and its
#: packages are, where temporary files go, the language, and which certificates to trust.
_ENV_KEPT = ("PATH", "HOME", "USERPROFILE", "APPDATA", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR",
             "LANG", "LC_ALL", "SSL_CERT_FILE", "SSL_CERT_DIR")

#: What an answer to a client may hold. No log, no folder, no flow.
_ANSWER_KEYS = ("ran", "running", "repeated", "error", "code", "request_id", "run_id", "flow",
                "status", "problem", "exit_code", "timed_out", "started_at", "duration_ms",
                "total_steps", "passed", "failed", "skipped")
_STEP_KEYS = ("num", "action", "description", "status", "error", "duration_ms")


class Refused(Exception):
    """Protected mode does not start this; the message lists every reason."""

    def __init__(self, problems: list[str] | str):
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        super().__init__("; ".join(self.problems) if len(self.problems) == 1 else
                         "\n" + "\n".join(f"  - {p}" for p in self.problems))


class Busy(Refused):
    """Another run is going in the same folder."""


@dataclass(frozen=True)
class ApprovedFlow:
    """One flow to run, as the pipeline gets it (RunConfig.approved)."""

    name: str
    steps: list
    base_url: str


@dataclass(frozen=True)
class Approved:
    """An approved file that passed every check."""

    base_url: str
    folder: Path
    flows: dict[str, list]
    time_limit_s: int
    max_steps: int
    keep_runs: int
    #: The file it was read from and the SHA-256 of what was read.
    path: Path | None = None
    digest: str = ""

    def flow(self, name) -> ApprovedFlow:
        if not isinstance(name, str) or name not in self.flows:
            raise Refused(f"{str(name)[:80]!r} is not an approved flow; approved: "
                          f"{', '.join(sorted(self.flows))}")
        return ApprovedFlow(name, self.flows[name], self.base_url)


# ── the approved file ─────────────────────────────────────────────────────────

def load(path) -> Approved:
    """Read and check an approved file. Refused, with every problem, when one is wrong."""
    try:
        with open(path, "rb") as fh:
            raw = fh.read(_MAX_FILE_BYTES + 1)
    except OSError as exc:
        raise Refused(f"the approved file cannot be read: {exc}") from exc
    if len(raw) > _MAX_FILE_BYTES:
        raise Refused(f"the approved file is larger than {_MAX_FILE_BYTES} bytes")
    return replace(parse(raw), path=Path(path).resolve())


def parse(raw: bytes) -> Approved:
    """`load` for a file's bytes."""
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_double_keys)
    except (ValueError, RecursionError) as exc:
        raise Refused(f"the approved file is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise Refused("the approved file must hold one JSON object")

    problems = [f"unknown key {key!r}" for key in data if key not in (*_REQUIRED, *LIMITS)]
    problems += [f"{key!r} is missing" for key in _REQUIRED if key not in data]
    if "version" in data and (data["version"] != _VERSION or isinstance(data["version"], bool)):
        problems.append(f"version must be {_VERSION}; got {data['version']!r}")
    limits = {}
    for key, (default, least, most) in LIMITS.items():
        value = data.get(key, default)
        if not isinstance(value, int) or isinstance(value, bool) or not least <= value <= most:
            problems.append(f"{key} must be a whole number from {least} to {most}; got {value!r}")
            value = default
        limits[key] = value
    if "base_url" in data:
        problems += _address_problems(data["base_url"])
    if "folder" in data and (not isinstance(data["folder"], str)
                             or not Path(data["folder"]).is_absolute()):
        problems.append(f"folder must be a full path, from the top; got {data['folder']!r}")
    if "flows" in data:
        problems += _flows_problems(data["flows"], limits["max_steps"])
    if problems:
        raise Refused(problems)
    return Approved(base_url=data["base_url"].rstrip("/"), folder=Path(data["folder"]),
                    flows=data["flows"], digest=hashlib.sha256(raw).hexdigest(), **limits)


def _no_double_keys(pairs):
    # json keeps the last of two equal keys, so a reader could approve the first one.
    found: dict = {}
    for key, value in pairs:
        if key in found:
            raise ValueError(f"the key {key!r} is there twice")
        found[key] = value
    return found


def _address_problems(url) -> list[str]:
    from stepper.domains.http.config import base_url_problem

    if not isinstance(url, str) or not url or any(c.isspace() or ord(c) < 32 for c in url):
        return ["base_url must be an address such as http://127.0.0.1:3000"]
    try:
        parts = urlsplit(url)
        named = bool(parts.hostname) and (parts.port is None or parts.port > 0)
    except ValueError:
        named = False
    if not named or base_url_problem(url):
        # Not the address itself: a wrong one may still hold a password.
        return ["base_url must be an http(s) address without a query or a fragment, "
                "such as http://127.0.0.1:3000"]
    if "@" in parts.netloc:
        return ["base_url must not hold a user name or a password"]
    return []


def _flows_problems(flows, max_steps: int) -> list[str]:
    if not isinstance(flows, dict) or not flows:
        return ["flows must hold at least one flow, by name"]
    problems = []
    for name, steps in flows.items():
        if not _FLOW_NAME.fullmatch(name):
            problems.append(f"flow name {name[:80]!r} must be lower_snake_case, 2-64 characters, "
                            "starting with a letter")
        elif not isinstance(steps, list) or not steps:
            problems.append(f"{name}: must be a list of at least one step")
        elif len(steps) > max_steps:
            problems.append(f"{name}: has {len(steps)} steps; max_steps is {max_steps}")
        else:
            own = [f"{name}, step {i}: {why}" for i, step in enumerate(steps, 1)
                   for why in _step_problems(step)]
            problems += own or _value_problems(name, steps)
    return problems


def _step_problems(step) -> list[str]:
    if not isinstance(step, dict):
        return ["must be an object"]
    problems = [f"the key {key!r} is not allowed in protected mode"
                for key in step if key not in STEP_KEYS]
    if "{{" in json.dumps(step):
        problems.append("a {{name}} is not allowed in protected mode; write the value")
    if not isinstance(step.get("description", ""), str):
        problems.append("description must be text")
    action, extra = step.get("action"), step.get("extra", {})
    if not isinstance(action, str) or action not in ACTIONS:
        return [*problems, f"the action {action!r} is not allowed in protected mode; allowed: "
                           f"{', '.join(ACTIONS)}"]
    if not isinstance(extra, dict):
        return [*problems, "extra must be an object"]
    problems += [f"{action} may not have {key!r} in protected mode"
                 for key in extra if key not in ACTIONS[action]]
    if action == "http_request" and extra.get("method") not in METHODS:
        problems.append(f"method must be {' or '.join(METHODS)}; got {extra.get('method')!r}")
    return problems


def _value_problems(name: str, steps: list) -> list[str]:
    """What the ordinary flow check says about the values, warnings included."""
    from stepper.engine.flowcheck import check_flow
    return [f"{name}, {issue.path or 'steps'}: {issue.message}"
            for issue in check_flow({"steps": steps}, registry())]


def registry():
    """A registry that holds the approved actions and no others."""
    from stepper.domains.http.register import register
    from stepper.engine.actions.factory import ActionRegistry

    every, approved = ActionRegistry(), ActionRegistry()
    register(every)
    for name in ACTIONS:
        approved.register(every.create(name))
    return approved


# ── one run ───────────────────────────────────────────────────────────────────

def prepare_folder(folder: Path) -> None:
    """Make the reports folder, or refuse one that something else already uses."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        marker = folder / MARKER
        if not marker.is_file():
            if any(folder.iterdir()):
                raise Refused(f"folder {folder} is not empty and was not made by protected mode, "
                              "which deletes old reports there; name a new folder")
            marker.write_text("Made by stepper --approved.\n", encoding="utf-8")
    except OSError as exc:
        raise Refused(f"folder {folder} cannot be used: {exc}") from exc


@contextlib.contextmanager
def only_run(approved: Approved):
    """Hold the folder for one run. The system frees it when the process ends, however it ends."""
    from stepper.engine.reporter import run_lock

    prepare_folder(approved.folder)
    try:
        handle = run_lock.hold(approved.folder / "active.lock")
    except OSError as exc:
        raise Busy(f"another run is going in {approved.folder}; try again when it has "
                   "ended") from exc
    try:
        yield
    finally:
        run_lock.release(handle)


def settle(approved: Approved) -> None:
    """Point this process at the approved folder and address, and at nothing else."""
    from stepper.bootstrap import project

    os.environ[project.ENV_VAR] = str(approved.folder)
    # A proxy would be a second address that sees and answers every request.
    os.environ["no_proxy"] = "*"
    # `python -m` puts the current folder first, so a file there could pose as a package.
    here, own = Path.cwd().resolve(), project.PACKAGE_ROOT.parent
    sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() not in {here} - {own}]


def remove_old_runs(keep: int) -> None:
    """Delete the oldest reports, so that `keep` are left once the next run has its own."""
    from stepper import agent_api

    for run in agent_api._run_dirs(agent_api._STEPPER_ROOT)[keep - 1:]:
        answer = agent_api.delete_run(run.name)
        if not answer["deleted"]:
            logger.warning("an old report was kept: %s", answer["error"])


# ── runs started by a server ──────────────────────────────────────────────────

def start_server(path) -> Approved:
    """Read the file a server serves, and settle the server itself on it."""
    approved = load(path)
    prepare_folder(approved.folder)
    settle(approved)
    return approved


def command(approved: Approved, name: str) -> tuple[list[str], dict, str]:
    """The argv, environment and working folder of one run."""
    from stepper.bootstrap import project

    # -P (Python 3.11): do not import from the working folder.
    alone = ["-P"] if sys.version_info >= (3, 11) else []
    cmd = [sys.executable, *alone, "-m", "stepper", "run", name, "--approved", str(approved.path),
           "--approved-sha256", approved.digest]
    env = {key: os.environ[key] for key in _ENV_KEPT if key in os.environ}
    env[project.ENV_VAR] = str(approved.folder)
    env["PYTHONIOENCODING"] = "utf-8"
    if project.is_source_checkout():
        env["PYTHONPATH"] = str(project.PACKAGE_ROOT.parent)
    return cmd, env, str(approved.folder)


def run(approved: Approved, name, request_id=None, cancel=None) -> dict:
    """run_flow for a protected server: run an approved flow and answer with its result."""
    from stepper import agent_api

    approved.flow(name)
    try:
        now = load(approved.path).digest
    except Refused:
        now = None
    if now != approved.digest:
        raise Refused(CHANGED)
    report = agent_api.run_approved(approved, name, request_id=request_id, cancel=cancel)
    if not report.get("ran") and "output_tail" in report:
        # The child refused, or broke before its report. What it printed can name folders.
        logger.error("the run did not start: %s", "\n".join(report["output_tail"]))
        if report.get("exit_code") == EXIT_BUSY:
            raise Busy("another run is going; try again when it has ended")
        raise Refused("the run did not start; the server's own output says why")
    return answer(approved, report)


CHANGED = "the approved file changed since the server started; its owner must restart the server"


def read_run(approved: Approved, run_id=None, request_id=None) -> dict:
    """One run's result, by its id or by the request that started it."""
    from stepper import agent_api

    report = agent_api.read_run(run_id, 0, request_id=request_id)
    found = report.get("run_id")
    if found is not None and _has_links(approved.folder / "reports", found):
        raise Refused(f"run '{found}' is, or holds, a symbolic link; it is not read")
    return answer(approved, report)


def _has_links(reports: Path, run_id: str) -> bool:
    run = reports / run_id
    return any(p.is_symlink() for p in (reports, run, *run.rglob("*")))


def list_flows(approved: Approved) -> dict:
    return {"flows": [{"name": name, "steps": [s.get("description") or s["action"] for s in steps]}
                      for name, steps in sorted(approved.flows.items())]}


def answer(approved: Approved, report: dict) -> dict:
    """The parts of a report a client may have."""
    def shown(value):
        # An operating system's error text can name the file it is about.
        return value.replace(str(approved.folder), "<folder>") if isinstance(value, str) else value

    told = {key: shown(report[key]) for key in _ANSWER_KEYS if report.get(key) is not None}
    if "steps" in report:
        told["steps"] = [{key: shown(step[key]) for key in _STEP_KEYS if key in step}
                         for step in report["steps"]]
    return told
