"""Exercise saved flows and blocking callers through Stepper's public API."""
import copy
import json
import os
import re
import stat
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZipFile

import pytest

from stepper import agent_api
from stepper.bootstrap import project


NAME = "zz_steady_save"
LABEL = "noop_smoke"
TAG = "STEPPER_RUN_TAG"


def flow():
    return {"steps": [{"action": "noop_set", "description": "store",
                       "extra": {"key": "x", "value": 1}}]}


# - [ ] **Save failure** (`save_failure`, new). Save a valid noop workflow, capture its bytes,
# then replace it with the same steps and a lone surrogate (U+D800) in the top-level description.
# Validation succeeds, the original `UnicodeEncodeError` propagates and the bytes remain
# identical. Existing validation and overwrite refusals still return their error dictionaries. A
# failed first save creates no file. Neither failure leaves scratch files.
@pytest.mark.parametrize("replace", [False, True], ids=["first", "replace"])
def test_save_failure(home, tmp_path, monkeypatch, replace):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    path = home / "domains/noop/workflows" / f"{NAME}.json"
    if replace:
        assert agent_api.save_flow(flow(), NAME)["saved"]
        original = path.read_bytes()
        assert original
        refused = agent_api.save_flow(flow(), NAME)
        assert refused["saved"] is False and refused["path"] == str(path)
        assert "replace=true" in refused["error"]

    invalid = {"steps": [{"action": "not_a_stepper_action"}]}
    refused = agent_api.save_flow(invalid, NAME, replace=replace)
    assert refused["saved"] is False and refused["error"]
    assert refused["errors"] and refused["errors"] == agent_api.validate_flow(invalid)["errors"]
    assert "warnings" in refused

    bad = dict(flow(), description="\ud800")
    assert agent_api.validate_flow(bad)["ok"]
    before = {p for p in tmp_path.rglob("*") if p.is_file() or p.is_symlink()}
    with pytest.raises(UnicodeEncodeError) as caught:
        agent_api.save_flow(bad, NAME, replace=replace)
    error = caught.value
    assert error.encoding == "utf-8" and error.object[error.start:error.end] == "\ud800"
    if replace:
        assert path.read_bytes() == original
    else:
        assert not path.exists()
    assert {p for p in tmp_path.rglob("*") if p.is_file() or p.is_symlink()} == before


# - [ ] **Save success** (`save_success`, existing). Creating and replacing a workflow with
# Unicode text preserves the selected project or explicit root, file mode, symlink target, hard-
# link identity, JSON formatting, key order, final newline, domain stamping and caller input. The
# success answer still has `saved`, `path`, `component`, `domains`, `warnings` and `run`.
@pytest.mark.parametrize("explicit", [False, True], ids=["project", "explicit"])
def test_save_success(home, tmp_path, explicit):
    root = tmp_path / "other" if explicit else None
    path = (root or home) / "domains/noop/workflows" / f"{NAME}.json"
    if explicit:
        path.parent.mkdir(parents=True)

    def save(description, replace):
        data = dict(flow(), description=description)
        original = copy.deepcopy(data)
        answer = agent_api.save_flow(data, NAME, replace=replace, stepper_root=root)
        assert data == original
        assert answer == {"saved": True, "path": str(path), "component": "noop",
                          "domains": ["noop"], "warnings": [],
                          "run": f"stepper run {NAME}  (or run_flow)"}
        expected = {"name": NAME, "description": description, "steps": [
            {"action": "noop_set", "domain": "noop", "description": "store",
             "extra": {"key": "x", "value": 1}}]}
        text = json.dumps(expected, ensure_ascii=False, indent=2) + "\n"
        assert path.read_bytes() == text.replace("\n", os.linesep).encode("utf-8")

    save("Café 🥐", False)
    path.chmod(0o640)
    link = tmp_path / "hardlink"
    link.hardlink_to(path)
    save("Crème brûlée", True)
    assert link.samefile(path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o640
    target = path.rename(tmp_path / "target")
    path.symlink_to(target)
    save("二回目", True)
    assert path.is_symlink() and path.resolve() == target
    assert link.samefile(path) and stat.S_IMODE(target.stat().st_mode) == 0o640
    if explicit:
        assert not (home / "domains/noop/workflows" / path.name).exists()


def write_report(reports, number, tag, status):
    run = reports / f"2026-12-14_15-28-03_{LABEL}_{number:03}"
    run.mkdir(parents=True)
    if tag:
        (run / "launch.json").write_text(json.dumps({"tag": tag}), encoding="utf-8")
    step = {"num": 1, "action": "noop_set", "description": f"child {number}",
            "status": "passed" if status == "incomplete" else status}
    if status == "incomplete":
        (run / "progress.jsonl").write_text(json.dumps(step) + "\n", encoding="utf-8")
    else:
        summary = {"failed": int(status == "failed")}
        (run / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
        (run / "results.json").write_text(json.dumps({"steps": [step]}), encoding="utf-8")
    return run, step


# - [ ] **Report ownership** (`report_ownership`, new). Overlap two blocking calls with the same
# label and different results. Each sees its own run ID, report directory, steps, status and exit
# code. A failed child gives `failed` and 1 even when the newer report passed with 0. Each launch
# gets a fresh tag even if an inherited or supplied tag collides. Parent environment and caller
# inputs stay intact.
@pytest.mark.parametrize("supplied", [False, True], ids=["inherited", "supplied"])
def test_report_ownership(home, tmp_path, monkeypatch, supplied):
    root = None
    if supplied:
        root = tmp_path / "other"
        folder = root / "domains/noop/workflows"
        folder.mkdir(parents=True)
        (folder / f"{LABEL}.json").write_text(json.dumps(flow()), encoding="utf-8")
    monkeypatch.setenv(TAG, "a" * 32)
    env = {"STEADY_EXAMPLE": "kept"}
    if supplied:
        env[TAG] = "b" * 32
    variables = {"example": "text"}
    inputs = copy.deepcopy((env, variables))
    tags, runs, answers = [], {}, {}

    # Both calls are outstanding while the newer child completes. No scheduling race.
    def child(cmd, *, env, **kwargs):
        tags.append(env.get(TAG))
        number = len(tags)
        status = "failed" if number == 1 else "passed"
        runs[number] = write_report(project.reports_dir(root), number, tags[-1], status)
        if number == 1:
            answers[2] = launch()
        return subprocess.CompletedProcess(cmd, int(number == 1), "", "")

    def launch():
        return agent_api.run_flow(LABEL, variables, env=env, stepper_root=root)

    monkeypatch.setattr(subprocess, "run", child)
    answers[1] = launch()
    assert (env, variables) == inputs and os.environ[TAG] == "a" * 32
    for number, status, code in [(1, "failed", 1), (2, "passed", 0)]:
        run, step = runs[number]
        answer = answers[number]
        assert answer.get("ran") is True
        assert (answer["run_id"], answer["status"], answer["exit_code"]) == (run.name, status, code)
        assert answer["steps"] == [step] and Path(answer["report_dir"]) == run
        expected = agent_api.read_run(run.name, stepper_root=root)
        assert answer == dict(expected, ran=True, exit_code=code, timed_out=False)
    assert len(set(tags)) == 2 and not set(tags).intersection({"a" * 32, "b" * 32})
    assert all(re.fullmatch("[0-9a-f]{32}", tag or "") for tag in tags)


STDOUT = "".join(f"out {n}\n" for n in range(35))
STDERR = "diagnostic\nfin é\n"
TAIL = (STDOUT + STDERR).splitlines()[-30:]


def finish_child(cmd, timeout, timed_out):
    if timed_out:
        raise subprocess.TimeoutExpired(cmd, timeout, output=STDOUT.encode(), stderr=STDERR.encode())
    return subprocess.CompletedProcess(cmd, 1, STDOUT, STDERR)


def assert_missing(answer, timed_out):
    assert answer["ran"] is False
    assert answer["error"].startswith("the run did not start")
    assert answer == {"ran": False, "error": answer["error"], "output_tail": TAIL,
                      "exit_code": None if timed_out else 1, "timed_out": timed_out}


# - [ ] **Missing match** (`missing_match`, new). When the only new same-label report lacks a
# launch tag or carries the wrong tag, return the existing missing-report answer. Check both
# normal exit and timeout. No neighboring run ID, steps, report directory or artifacts may leak
# through, even with bundling requested.
@pytest.mark.parametrize("case", ["absent-exit", "absent-timeout", "wrong-exit", "wrong-timeout"])
def test_missing_match(home, monkeypatch, case):
    timed_out = case.endswith("timeout")

    def child(cmd, *, env, timeout, **kwargs):
        tag = "e" * 32 if env.get(TAG) != "e" * 32 else "f" * 32
        write_report(project.reports_dir(), 1, tag if case.startswith("wrong") else None, "passed")
        return finish_child(cmd, timeout, timed_out)

    monkeypatch.setattr(subprocess, "run", child)
    assert_missing(agent_api.run_flow(LABEL, bundle=True), timed_out)
    assert not list(project.reports_dir().rglob("report.zip"))


def check_inline(tmp_path, monkeypatch):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    for bundle in (False, True):
        name = "zz_steady_inline"
        data = flow()
        answer = agent_api.run_flow(name, flow=data, bundle=bundle, timeout_s=120)
        assert answer["ran"] and answer["flow"] == name and answer["status"] == "passed"
        assert answer["exit_code"] == 0 and answer["timed_out"] is False
        run = Path(answer["report_dir"])
        assert run.parent == project.reports_dir()
        assert not list(scratch.iterdir())
        assert not list(project.find_project().glob(f"domains/*/workflows/{name}.json"))
        assert data == flow()
        if bundle:
            archive = answer["artifacts"][0]
            assert archive["name"] == "report.zip" and Path(archive["path"]) == run / "report.zip"
            with ZipFile(archive["path"]) as z:
                assert "results.json" in z.namelist()
        else:
            assert "artifacts" not in answer


def check_async():
    answer = agent_api.start_run(LABEL)
    assert answer["started"] and answer["flow"] == LABEL
    output = Path(answer["output_path"])
    proc = answer["process"]
    try:
        assert proc.wait(timeout=120) == 0 and output.is_file()
        assert re.fullmatch("[0-9a-f]{32}", answer["tag"])
        run = agent_api.find_run(LABEL, answer["tag"])
        assert run and agent_api.read_run(run)["status"] == "passed"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        output.unlink(missing_ok=True)


# - [ ] **Inline and timeout compatibility** (`inline_timeout`, existing). A lone inline run keeps
# its label, scratch cleanup and optional bundle. A timeout with one matching report returns its
# partial results, an error starting "stopped after" and the final 30 lines of combined output
# when available. A launch with no new folder keeps the missing-report answer. A timeout always
# sets `exit_code=None` and `timed_out=True`. Preserve refusals and asynchronous launch results.
# These single-run examples must work before launch tags are added to blocking calls.
@pytest.mark.parametrize("case", ["inline", "partial", "no-folder", "no-folder-timeout",
                                  "refusals", "async"])
def test_inline_timeout(home, tmp_path, monkeypatch, case):
    if case == "inline":
        return check_inline(tmp_path, monkeypatch)
    if case == "async":
        return check_async()
    if case == "refusals":
        for launch, flag in [(agent_api.run_flow, "ran"), (agent_api.start_run, "started")]:
            for options, reason in [({"env": {"PATH": "refused"}}, "PATH"),
                                    ({"allow_domains": ["web"]}, "noop"),
                                    ({"variables": ["invalid"]}, "variables")]:
                answer = launch(LABEL, **options)
                assert answer[flag] is False and reason in answer["error"]
        answer = agent_api.run_flow("zz_steady_inline", flow=flow(), allow_domains=["web"])
        assert answer["ran"] is False and "noop" in answer["error"]
        return

    timed_out = case != "no-folder"
    reports = []

    def child(cmd, *, env, timeout, **kwargs):
        if case == "partial":
            reports.append(write_report(project.reports_dir(), 1, env.get(TAG), "incomplete"))
        return finish_child(cmd, timeout, timed_out)

    monkeypatch.setattr(subprocess, "run", child)
    answer = agent_api.run_flow(LABEL, timeout_s=15)
    if case != "partial":
        return assert_missing(answer, timed_out)
    run, step = reports[0]
    assert answer["ran"] is True and answer["error"].startswith("stopped after")
    assert answer["status"] == "incomplete" and answer["steps"] == [step]
    assert answer == dict(agent_api.read_run(run.name), ran=True, exit_code=None, timed_out=True,
                          output_tail=TAIL, error=answer["error"])
