"""
The run queue behind the UI: at most N `stepper run` children at once, the rest
wait, and Stop ends one.

Each run is its own process, started with `agent_api.start_run`. This class
decides when each starts, follows it to its end and stops it. `tick()` runs in
a worker thread while `submit` / `stop` come from request threads, so all state
sits behind one lock; a kill never runs under it.
"""
from __future__ import annotations

import os
import secrets
import signal
import threading
import time
from pathlib import Path

from stepper import agent_api

MAX_PARALLEL_RANGE = (1, 8)
KEEP_FINISHED = 50
LINGER_S = 120.0        # how long a finished run stays on Live before Reports is its home
TAIL_LINES = 30
GRACE_S = 5.0

_LIVE = ("queued", "running")


class QueueFull(Exception):
    """More jobs are waiting than the queue allows; nothing was queued."""


class _Job:
    __slots__ = ("job_id", "flow", "state", "run_id", "error", "tag", "process", "output_path",
                 "ended_at", "started_wall", "ended_wall", "options", "size", "size_group")

    def __init__(self, flow: str, options: dict | None = None, *, size: str | None = None,
                 size_group: str | None = None):
        self.job_id = secrets.token_hex(8)
        self.flow = flow
        self.size, self.size_group = size, size_group
        #: start_run keyword arguments (run_settings.run_kwargs), fixed at
        #: submit: what the user saw when they pressed Run is what runs.
        self.options: dict = dict(options or {})
        if size:
            self.options.update(viewport=None, size=size, size_group=size_group)
        self.state = "queued"
        self.run_id: str | None = None
        self.error: str | None = None
        self.tag: str | None = None
        self.process = None
        self.output_path: str | None = None
        self.ended_at: float | None = None     # time.monotonic() when it left queued/running
        self.started_wall: float | None = None  # time.time() at launch, for "Started 14:51"
        self.ended_wall: float | None = None

    def row(self) -> dict:
        return {"job_id": self.job_id, "flow": self.flow, "size": self.size, "state": self.state,
                "run_id": self.run_id, "error": self.error,
                "started_at": self.started_wall, "ended_at": self.ended_wall}

    def on_live(self, now: float) -> bool:
        """Queued, running, or finished less than LINGER_S ago."""
        return self.state in _LIVE or self.ended_at is None or now - self.ended_at < LINGER_S


def _tail(path: str | None) -> str | None:
    if not path:
        return None
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return "\n".join(text.splitlines()[-TAIL_LINES:]) or None


def _discard(path: str | None) -> None:
    if path:
        Path(path).unlink(missing_ok=True)


def _kill_tree(process) -> None:
    """End `process` and everything it started: SIGTERM the group, SIGKILL after a grace."""
    if process.poll() is not None:
        return
    if os.name == "nt":
        import subprocess  # nosec B404 - taskkill ends the child's whole process tree
        try:
            done = subprocess.run(  # nosec B603 B607 - argv list, no shell; the pid is our own child's
                ["taskkill", "/pid", str(process.pid), "/t", "/f"],
                capture_output=True, check=False)
            failed = done.returncode != 0
        except OSError:
            failed = True
        if failed and process.poll() is None:
            process.terminate()     # that one process only
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return                      # already gone
    end = time.monotonic() + GRACE_S
    while time.monotonic() < end:
        if process.poll() is not None:
            return
        time.sleep(0.05)
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        return
    process.wait()


class RunQueue:
    def __init__(self, max_parallel: int = 3, *, stepper_root: Path | None = None,
                 start=None, find=None, max_queued: int = 50):
        low, high = MAX_PARALLEL_RANGE
        if not isinstance(max_parallel, int) or not low <= max_parallel <= high:
            raise ValueError(f"max_parallel must be {low} to {high}, not {max_parallel!r}")
        self._max_parallel = max_parallel
        self._root = stepper_root
        self._start = start or agent_api.start_run
        self._find = find or agent_api.find_run
        self._max_queued = max_queued
        self._lock = threading.Lock()
        self._jobs: list[_Job] = []

    # ── submit / stop ────────────────────────────────────────────────────────

    def submit(self, names: list[str], options: dict | None = None,
               sizes: tuple[str, ...] = ()) -> list[dict]:
        """
        Queue each flow. `options` maps a flow name to its start_run keyword
        arguments (show, viewport, heal, ...); a flow it does not name runs
        with start_run's defaults. With `sizes`, each flow is queued once per
        screen size, and those runs go one after another, as in `run --viewports`:
        two at once could change the same cart or account.
        """
        for name in names:
            if not isinstance(name, str) or not agent_api._NAME.fullmatch(name):
                raise ValueError(f"not a flow name: {name!r}")
        options = options or {}
        with self._lock:
            queued = sum(1 for j in self._jobs if j.state == "queued")
            if queued + len(names) * max(1, len(sizes)) > self._max_queued:
                raise QueueFull(f"{queued} runs already wait; at most {self._max_queued} may")
            jobs = []
            for name in names:
                group = secrets.token_hex(16) if sizes else None
                jobs += [_Job(name, options.get(name), size=size, size_group=group)
                         for size in sizes or (None,)]
            self._jobs.extend(jobs)
            return [j.row() for j in jobs]

    def stop(self, job_id: str) -> bool:
        with self._lock:
            job = next((j for j in self._jobs if j.job_id == job_id), None)
            if job is None or job.state not in _LIVE:
                return False
            was_running = job.state == "running"
            if was_running and job.process is not None and job.process.poll() is not None:
                return False        # it ended on its own; the next tick reports its real status
            job.state = "stopped"
            process, tag, path = job.process, job.tag, job.output_path
            job.process = job.output_path = None
        if was_running and process is not None:
            _kill_tree(process)
            if tag is not None:
                run_id = self._find(job.flow, tag, stepper_root=self._root)
                with self._lock:
                    job.run_id = job.run_id or run_id
            _discard(path)
        with self._lock:
            self._prune()
        return True

    def shutdown(self) -> None:
        with self._lock:
            ids = [j.job_id for j in self._jobs if j.state in _LIVE]
        for job_id in ids:
            self.stop(job_id)

    # ── the worker's turn ────────────────────────────────────────────────────

    def tick(self) -> None:
        with self._lock:
            for job in self._jobs:
                if job.state == "running":
                    self._follow(job)
            running = sum(1 for j in self._jobs if j.state == "running")
            busy = {j.size_group for j in self._jobs if j.state == "running" and j.size_group}
            for job in self._jobs:
                if running >= self._max_parallel:
                    break
                if job.state == "queued" and job.size_group not in busy:
                    self._launch(job)
                    if job.state == "running":
                        running += 1
                        if job.size_group:
                            busy.add(job.size_group)
            self._prune()

    def _launch(self, job: _Job) -> None:
        try:
            got = self._start(job.flow, stepper_root=self._root, **job.options)
        except Exception as exc:    # the job reports it; the queue goes on
            job.state, job.error = "not_started", f"the run could not be started: {exc}"
            return
        if not got.get("started"):
            job.state = "not_started"
            job.error = got.get("error") or "the run could not be started"
            return
        job.state = "running"
        job.started_wall = time.time()
        job.tag, job.process, job.output_path = got["tag"], got["process"], got["output_path"]

    def _follow(self, job: _Job) -> None:
        ended = job.process.poll() is not None
        try:
            if job.run_id is None:
                job.run_id = self._find(job.flow, job.tag, stepper_root=self._root)
            if not ended:
                return
            if job.run_id is None:
                job.state, job.error = "not_started", _tail(job.output_path) or "the run produced no output"
            else:
                read = agent_api.read_run(job.run_id, stepper_root=self._root)
                job.state = read.get("status") or "incomplete"
        except Exception as exc:    # one bad run folder must not stall the queue
            if not ended:
                return              # try again on the next tick
            job.state = "incomplete" if job.run_id else "not_started"
            job.error = f"the run's folder could not be read: {exc}"
        _discard(job.output_path)
        job.process = job.output_path = None

    def _prune(self) -> None:
        now = time.monotonic()
        finished = [j for j in self._jobs if j.state not in _LIVE]
        for job in finished:
            if job.ended_at is None:
                job.ended_at, job.ended_wall = now, time.time()
        drop = {id(j) for j in finished[:-KEEP_FINISHED]} if len(finished) > KEEP_FINISHED else set()
        if drop:
            self._jobs = [j for j in self._jobs if id(j) not in drop]

    # ── reading ──────────────────────────────────────────────────────────────

    def snapshot(self) -> list[dict]:
        with self._lock:
            return [j.row() for j in self._jobs]

    def live_snapshot(self) -> list[dict]:
        """What Live shows: queued and running jobs, and those that finished a moment ago.

        An older finished run has its report on Reports; keeping it here put a failed run
        from minutes before on top of the one actually running."""
        now = time.monotonic()
        with self._lock:
            rows, waiting = [], 0
            for j in self._jobs:
                if j.state == "queued":
                    waiting += 1
                if j.on_live(now):
                    rows.append({**j.row(), "queue_pos": waiting if j.state == "queued" else None})
            return rows

    @property
    def max_parallel(self) -> int:
        return self._max_parallel

    def active(self) -> bool:
        with self._lock:
            return any(j.state in _LIVE for j in self._jobs)
