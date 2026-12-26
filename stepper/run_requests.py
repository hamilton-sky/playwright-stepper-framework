"""
Which request started which run, so a lost answer can be asked for again.

A caller of run_flow may send a `request_id` of its own. The request is saved in
reports/.requests/ before anything starts, with the tag its run will carry in
launch.json. When the same id comes again, the saved request leads to the run it
started, and the flow does not run twice.

Two files per request, named by a hash of the id so that an id cannot point outside
the folder: `<hash>.json`, what is known about it (never a variable's value), and
`<hash>.lock`, an OS lock held while its run may still open a folder. The run's
process inherits that lock on POSIX, so it stays held when the server that started
the run dies first. Windows has no such inheritance, so there a request whose
server died counts as starting for START_GRACE_S.

agent_api.run_flow and read_run are the callers; this module starts nothing.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import time
import uuid
from pathlib import Path
from typing import IO

from stepper.engine.reporter import run_lock

REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")
BAD_ID = "request_id must be 8 to 64 letters, digits, '-' or '_'"
KEEP_S = 30 * 24 * 3600
START_GRACE_S = 120


class Damaged(Exception):
    """A saved request that cannot be read: nobody can say what it started."""


class Busy(Exception):
    """Another caller holds this request: its run is starting or going."""


def valid_id(request_id) -> bool:
    return isinstance(request_id, str) and REQUEST_ID.fullmatch(request_id) is not None


def _fingerprint(asked: dict, salt: str) -> str:
    # Through JSON once, so that 1 and "1" as keys are what the run would get.
    plain = json.loads(json.dumps(asked, default=str))
    text = json.dumps(plain, sort_keys=True)
    # Slow on purpose: a short password among the variables should not be cheap to guess.
    return hashlib.pbkdf2_hmac("sha256", text.encode("utf-8"), bytes.fromhex(salt), 100_000).hex()


class Request:
    """One request id in one reports folder."""

    def __init__(self, reports: Path, request_id: str):
        name = hashlib.sha256(request_id.encode("utf-8")).hexdigest()
        self.request_id = request_id
        self.folder = Path(reports) / ".requests"
        self.path = self.folder / f"{name}.json"
        self.lock_path = self.folder / f"{name}.lock"
        self._lock: IO[bytes] | None = None

    # ── reading ───────────────────────────────────────────────────────────────

    def load(self) -> dict | None:
        """What was saved, or None for an unknown id. Raises Damaged."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError, RecursionError) as exc:
            raise Damaged(str(exc)) from exc
        if (not isinstance(data, dict) or data.get("request_id") != self.request_id
                or not all(isinstance(data.get(k), str) for k in ("flow", "tag", "salt", "asked"))
                or not isinstance(data.get("time"), (int, float))
                or not re.fullmatch(r"[0-9a-f]{32}", data["salt"])):
            raise Damaged("it does not have the shape of a request")
        return data

    def same(self, saved: dict, asked: dict) -> bool:
        return hmac.compare_digest(saved["asked"], _fingerprint(asked, saved["salt"]))

    def is_held(self) -> bool:
        """Whether someone else is running this request."""
        return self._lock is None and run_lock.is_held(self.lock_path)

    def may_still_start(self, saved: dict) -> bool:
        """Whether a run with no folder yet may still open one."""
        return self.is_held() or (os.name == "nt" and time.time() - saved["time"] < START_GRACE_S)

    # ── claiming ──────────────────────────────────────────────────────────────

    def hold(self) -> None:
        """Make this caller the only one that decides about the id. Raises Busy or OSError."""
        self.folder.mkdir(parents=True, exist_ok=True)
        while True:
            try:
                # Waits a moment: a reader asking "is it held?" takes the lock for an instant.
                lock = run_lock.hold_waiting(self.lock_path, 0.5)
            except TimeoutError:
                if self.lock_path.exists() and run_lock.is_held(self.lock_path):
                    raise Busy from None
                raise OSError(f"cannot lock {self.lock_path}") from None
            try:
                if os.path.samestat(os.fstat(lock.fileno()), os.stat(self.lock_path)):
                    self._lock = lock
                    return
            except FileNotFoundError:
                pass
            run_lock.release(lock)          # _prune removed the file under us: take the new one

    def release(self) -> None:
        run_lock.release(self._lock)
        self._lock = None

    def inherit(self) -> dict:
        """subprocess options that keep the lock held for as long as the child lives."""
        if os.name == "nt" or self._lock is None:
            return {}
        return {"pass_fds": (self._lock.fileno(),)}

    def save_new(self, flow: str, asked: dict) -> str:
        """Save the request before its run starts; answers the run's tag. Raises OSError."""
        tag, salt = uuid.uuid4().hex, secrets.token_hex(16)
        self._write({"request_id": self.request_id, "flow": flow, "tag": tag,
                     "time": time.time(), "salt": salt, "asked": _fingerprint(asked, salt)})
        _prune(self.folder)
        return tag

    def save_end(self, report: dict) -> None:
        """
        Keep how the run ended, or forget a request whose run never opened a folder.

        Best effort: without this the run is still found by its tag.
        """
        try:
            if report.get("run_id") is None:
                self.path.unlink(missing_ok=True)
                return
            saved = self.load()
            if saved is not None:
                self._write({**saved, "run_id": report["run_id"],
                             "exit_code": report.get("exit_code"),
                             "timed_out": bool(report.get("timed_out"))})
        except (OSError, Damaged):
            return

    def _write(self, data: dict) -> None:
        from stepper.agent_api import _replace_file
        _replace_file(self.path, json.dumps(data))


def remember_run(reports: Path, tag: str, run_id: str) -> None:
    """
    Note a run's id in the request that started it, before its report is deleted.

    Otherwise a run whose server died would look, once its folder is gone, like one
    that never started, and the same id would run the flow again.
    """
    for path in (Path(reports) / ".requests").glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            continue
        if isinstance(data, dict) and data.get("tag") == tag and "run_id" not in data:
            from stepper.agent_api import _replace_file
            try:
                _replace_file(path, json.dumps({**data, "run_id": run_id}))
            except OSError:
                return          # a full disk must not stop the delete that would free it


def _prune(folder: Path) -> None:
    """Remove requests older than KEEP_S, except one whose run is still going."""
    oldest = time.time() - KEEP_S
    # Either file may be there alone: a request whose run never started leaves its lock.
    for name in {p.stem for kind in ("*.json", "*.lock") for p in folder.glob(kind)}:
        path, lock_path = folder / f"{name}.json", folder / f"{name}.lock"
        try:
            if (path if path.exists() else lock_path).stat().st_mtime >= oldest:
                continue
            lock = run_lock.hold(lock_path)
        except OSError:
            continue
        try:
            path.unlink(missing_ok=True)
            if os.name != "nt":             # while held, so nobody can lock the old file
                lock_path.unlink(missing_ok=True)
        except OSError:
            continue
        finally:
            run_lock.release(lock)
        if os.name == "nt":
            try:                            # Windows refuses this while anyone has it open
                lock_path.unlink(missing_ok=True)
            except OSError:
                continue
