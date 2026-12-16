"""
What a schedule does when it is due: run its flows in order and record the result.

`run-now` and the OS job's `fire` both come here. `fire` writes no log: the OS job's
redirect appends its stdout and stderr to schedules/<id>.log. The only file this
writes is the last result, schedules/<id>.last.json.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from stepper.bootstrap import project as _project
from stepper.schedules import os_jobs, store

FLOW_TIMEOUT_S = 3600
_OK = ("passed", "healed")


def overall(runs: list[dict]) -> str:
    """`failed` when any run is not passed or healed."""
    return "passed" if runs and all(r.get("status") in _OK for r in runs) else "failed"


def job_hint(schedule_id: str) -> str:
    """How to remove the OS job of a schedule that is no longer in schedules.json."""
    name = os_jobs.backend_for().name if _supported() else None
    if name == "launchd":
        return (f"launchctl bootout gui/{os.getuid()}/{os_jobs.LABEL}{schedule_id}"
                f" && rm ~/Library/LaunchAgents/{os_jobs.LABEL}{schedule_id}.plist")
    if name == "schtasks":
        return f"schtasks /Delete /TN \\Stepper\\{schedule_id} /F"
    return f"crontab -e (delete the line ending '# stepper-schedule:{schedule_id}')"


def _supported() -> bool:
    try:
        os_jobs.backend_for()
    except os_jobs.UnsupportedOS:
        return False
    return True


def job_info(entry: dict, project) -> dict | None:
    """The OS job an unpaused schedule holds: {"backend", "path"}; None when paused."""
    if entry.get("paused") or not _supported():
        return None
    backend = os_jobs.backend_for()
    sid = entry["id"]
    if backend.name == "launchd":
        path = str(backend._plist(sid))
    elif backend.name == "schtasks":
        path = str(backend._files(project, sid)[0])
    else:
        path = "crontab"
    return {"backend": backend.name, "path": path}


def _run_one(flow: str, root: Path) -> dict:
    """
    One flow, with its run settings (global, then the flow's own) — except
    `show`: a schedule runs with nobody watching, so the browser is always
    hidden. Settings that cannot be read fail this flow, naming the file.
    """
    from stepper import agent_api
    from stepper import run_settings as rs
    try:
        options = rs.run_kwargs(rs.resolve(flow, stepper_root=root)[0])
    except rs.RunSettingsError as exc:
        return {"flow": flow, "status": "failed", "error": f"run settings: {exc}"}
    options["show"] = False
    got = agent_api.run_flow(flow, timeout_s=FLOW_TIMEOUT_S, stepper_root=root, **options)
    if not got.get("ran"):
        error = got.get("error") or "the run did not start"
        return {"flow": flow, "status": "failed", "error": error}
    row = {"flow": flow, "run_id": got.get("run_id"), "status": got.get("status") or "failed"}
    if row["status"] in _OK and (got.get("timed_out") or got.get("exit_code") not in (0, None)):
        row["status"] = "failed"
    if row["status"] not in _OK and got.get("error"):
        row["error"] = got["error"]
    return row


def run(project, schedule_id: str, root: Path, *, scheduled: bool = False) -> dict:
    """
    Run every flow of one schedule, one after another, and record the result.

    `scheduled` is `fire`: a paused schedule then runs nothing. Answers
    {"error"} for an unknown id, {"ran": False, "paused": True} for a paused
    one under `fire`, else {"ran": True, "status", "runs"}.
    """
    entry = next((e for e in store.load(project) if e["id"] == schedule_id), None)
    if entry is None:
        error = f"no schedule '{schedule_id}'"
        if scheduled:
            error += f"; remove its OS job with: {job_hint(schedule_id)}"
        return {"ran": False, "error": error}
    if scheduled and entry.get("paused"):
        return {"ran": False, "paused": True,
                "message": f"schedule {schedule_id} is paused; nothing ran"}
    runs = [_run_one(flow, root) for flow in entry["flows"]]
    result = {"at": datetime.now().isoformat(timespec="seconds"),
              "status": overall(runs), "runs": runs}
    answer = {"ran": True, "status": result["status"], "runs": runs}
    try:
        store.write_last(project, schedule_id, result)
    except OSError as exc:
        answer["warning"] = f"could not record the last result: {exc}"
    return answer


def project_folder() -> Path:
    found = _project.require_project()
    if found is None:
        raise _project.NoProject()
    return found
