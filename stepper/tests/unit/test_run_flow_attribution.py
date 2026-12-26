"""Blocking runs with the same label each return their own child's report."""
import builtins
import io
import json
import os
import re
import subprocess  # nosec B404 - the test starts child processes with argv lists
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock

import pytest

from stepper import agent_api, run_process
from stepper.bootstrap import project


def test_overlapping_blocking_runs_own_their_reports(tmp_path, monkeypatch):
    home, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv(project.ENV_VAR, str(home))
    tag_key = "STEPPER_RUN_TAG"
    inherited_tag = "a" * 32
    supplied_tag = "b" * 32
    monkeypatch.setenv(tag_key, inherited_tag)
    supplied_env = {tag_key: supplied_tag}

    label = "noop_smoke"
    reports = project.reports_dir()
    outer_run = reports / f"2026-12-14_15-28-03_{label}_001"
    inner_run = reports / f"2026-12-14_15-28-03_{label}_002"
    outer_step = {"num": 1, "description": "outer child", "status": "failed"}
    inner_step = {"num": 1, "description": "inner child", "status": "passed"}
    child_tags = []
    inner_answer = None

    def write_report(run, step, tag, code):
        run.mkdir()
        (run / "summary.json").write_text(json.dumps({"failed": code}), encoding="utf-8")
        (run / "results.json").write_text(json.dumps({"steps": [step]}), encoding="utf-8")
        if tag:
            (run / "launch.json").write_text(json.dumps({"tag": tag}), encoding="utf-8")

    def child(cmd, *, env, **kwargs):
        nonlocal inner_answer
        tag = env.get(tag_key)
        child_tags.append(tag)
        if len(child_tags) == 1:
            write_report(outer_run, outer_step, tag, 1)
            # Complete the newer run while the outer caller is waiting.
            inner_answer = agent_api.run_flow(label, env=supplied_env)
            return subprocess.CompletedProcess(cmd, 1, "", "")
        write_report(inner_run, inner_step, tag, 0)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(run_process, "run", child)
    outer_answer = agent_api.run_flow(label, bundle=True)

    for answer, run, step, code in (
        (outer_answer, outer_run, outer_step, 1),
        (inner_answer, inner_run, inner_step, 0),
    ):
        assert answer["ran"]
        assert (answer["run_id"], answer["status"], answer["exit_code"]) == (
            run.name, step["status"], code,
        )
        assert answer["report_dir"] == str(run)
        assert answer["steps"] == [step]

    assert [item["path"] for item in outer_answer["artifacts"]] == [str(outer_run / "report.zip")]
    assert not (inner_run / "report.zip").exists()
    assert len(set(child_tags)) == 2
    assert all(re.fullmatch("[0-9a-f]{32}", tag or "") for tag in child_tags)
    assert not set(child_tags) & {inherited_tag, supplied_tag}
    assert os.environ[tag_key] == inherited_tag
    assert supplied_env == {tag_key: supplied_tag}


def _make_nonregular_metadata(path, monkeypatch, *, aliases=()):
    make_fifo = getattr(os, "mkfifo", None)
    if make_fifo is None:
        path.mkdir()
    else:
        make_fifo(path)

    path_open = Path.open
    raw_open = os.open
    guarded_paths = {path, *aliases}

    def guarded(file):
        return isinstance(file, (str, bytes, os.PathLike)) and Path(os.fsdecode(file)) in guarded_paths

    def guard_path_open(file, *args, **kwargs):
        assert not guarded(file), "attempted a blocking open of non-regular launch metadata"
        return path_open(file, *args, **kwargs)

    def guard_file_open(real_open):
        def open_file(file, *args, **kwargs):
            if make_fifo is not None and guarded(file):
                opener = args[6] if len(args) > 6 else kwargs.get("opener")
                assert opener, "attempted a blocking open of launch metadata FIFO"
            return real_open(file, *args, **kwargs)
        return open_file

    def guard_raw_open(file, flags, *args, **kwargs):
        if make_fifo is not None and guarded(file):
            assert flags & os.O_NONBLOCK, "attempted a blocking open of launch metadata FIFO"
        return raw_open(file, flags, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guard_path_open)
    monkeypatch.setattr(builtins, "open", guard_file_open(builtins.open))
    monkeypatch.setattr(io, "open", guard_file_open(io.open))
    monkeypatch.setattr(os, "open", guard_raw_open)


@pytest.mark.parametrize("matching", [True, False], ids=["match", "no-match"])
@pytest.mark.parametrize("timed_out", [False, True], ids=["exit", "timeout"])
@pytest.mark.parametrize("launch_metadata", [
    pytest.param(b'{"tag":"\xff"}', id="invalid-utf8"),
    pytest.param(b'{"tag":', id="invalid-json"),
    pytest.param(None, id="nonregular"),
    pytest.param(b'{"tag":' + b"9" * 5000 + b"}", id="oversized-integer"),
    pytest.param(b'{"tag":' + b"[" * 2000 + b"0" + b"]" * 2000 + b"}", id="excessive-nesting"),
])
def test_malformed_launch_metadata(tmp_path, monkeypatch, matching, timed_out, launch_metadata):
    home, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv(project.ENV_VAR, str(home))
    label = "noop_smoke"
    reports = project.reports_dir()
    own_run = reports / f"2026-12-14_15-28-03_{label}_001"
    corrupt_run = reports / f"2026-12-14_15-28-03_{label}_002"
    step = {"num": 1, "description": "owned child step", "status": "passed"}
    stdout = "".join(f"line {n}\n" for n in range(35))
    stderr = "diagnostic é\n"
    tail = (stdout + stderr).splitlines()[-30:]

    def child(cmd, *, env, timeout, **kwargs):
        corrupt_run.mkdir()
        metadata_path = corrupt_run / "launch.json"
        if launch_metadata is None:
            _make_nonregular_metadata(metadata_path, monkeypatch)
        else:
            metadata_path.write_bytes(launch_metadata)
        if matching:
            own_run.mkdir()
            if tag := env.get("STEPPER_RUN_TAG"):
                (own_run / "launch.json").write_text(
                    json.dumps({"tag": tag}), encoding="utf-8")
            if timed_out:
                (own_run / "progress.jsonl").write_text(json.dumps(step) + "\n", encoding="utf-8")
            else:
                (own_run / "summary.json").write_text('{"failed": 0}', encoding="utf-8")
                (own_run / "results.json").write_text(
                    json.dumps({"steps": [step]}), encoding="utf-8")
        if timed_out:
            raise subprocess.TimeoutExpired(cmd, timeout, output=stdout.encode(),
                                            stderr=stderr.encode())
        return subprocess.CompletedProcess(cmd, 0, stdout, stderr)

    monkeypatch.setattr(run_process, "run", child)
    answer = agent_api.run_flow(label, timeout_s=15, bundle=True)

    assert answer["timed_out"] is timed_out
    assert answer["exit_code"] == (None if timed_out else 0)
    assert not (corrupt_run / "report.zip").exists()
    if not matching:
        assert answer["error"].startswith("the run did not start")
        assert answer == {"ran": False, "exit_code": None if timed_out else 0,
                          "timed_out": timed_out, "error": answer["error"], "output_tail": tail}
        return

    assert answer["ran"] is True
    assert answer["run_id"] == own_run.name
    assert answer["report_dir"] == str(own_run)
    assert answer["steps"] == [step]
    assert answer["status"] == ("incomplete" if timed_out else "passed")
    assert [artifact["path"] for artifact in answer["artifacts"]] == [str(own_run / "report.zip")]
    if timed_out:
        assert answer["error"].startswith("stopped after 15s")
        assert answer["output_tail"] == tail


@pytest.mark.parametrize("timed_out", [False, True], ids=["exit", "timeout"])
@pytest.mark.parametrize("linked_directory", [False, True], ids=["launch-link", "run-link"])
def test_linked_report_candidates_do_not_claim_the_child(tmp_path, monkeypatch, timed_out,
                                                        linked_directory):
    home, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv(project.ENV_VAR, str(home))
    reports = project.reports_dir()
    moved_reports = tmp_path / "reports"
    reports.rename(moved_reports)
    reports.symlink_to(moved_reports, target_is_directory=True)
    label = "noop_smoke"
    own_run = reports / f"2026-12-14_15-28-03_{label}_001"
    alias = reports / f"2026-12-14_15-28-03_{label}_002"
    step = {"num": 1, "description": "owned child step", "status": "failed"}

    def child(cmd, *, env, timeout, **kwargs):
        own_run.mkdir()
        launch = own_run / "launch.json"
        if tag := env.get("STEPPER_RUN_TAG"):
            launch.write_text(json.dumps({"tag": tag}), encoding="utf-8")
        if timed_out:
            (own_run / "progress.jsonl").write_text(json.dumps(step) + "\n", encoding="utf-8")
        else:
            (own_run / "summary.json").write_text('{"failed": 1}', encoding="utf-8")
            (own_run / "results.json").write_text(json.dumps({"steps": [step]}), encoding="utf-8")
        if linked_directory:
            alias.symlink_to(own_run, target_is_directory=True)
        else:
            alias.mkdir()
            (alias / "launch.json").symlink_to(launch)
            (alias / "summary.json").write_text('{"failed": 0}', encoding="utf-8")
        if timed_out:
            raise subprocess.TimeoutExpired(cmd, timeout)
        return subprocess.CompletedProcess(cmd, 1, "", "")

    monkeypatch.setattr(run_process, "run", child)
    answer = agent_api.run_flow(label, timeout_s=15, bundle=True)

    assert answer["ran"] is True
    assert answer["run_id"] == own_run.name
    assert answer["report_dir"] == str(own_run)
    assert answer["steps"] == [step]
    assert answer["status"] == ("incomplete" if timed_out else "failed")
    assert answer["timed_out"] is timed_out
    assert answer["exit_code"] == (None if timed_out else 1)
    assert [artifact["path"] for artifact in answer["artifacts"]] == [str(own_run / "report.zip")]


def test_find_run_can_find_an_archived_report_through_a_directory_link(tmp_path, monkeypatch):
    home, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv(project.ENV_VAR, str(home))
    label = "noop_smoke"
    run_id = f"2026-12-14_15-28-03_{label}_001"
    tag = "a" * 32
    archived_run = tmp_path / "archive" / run_id
    archived_run.mkdir(parents=True)
    (archived_run / "launch.json").write_text(json.dumps({"tag": tag}), encoding="utf-8")
    (project.reports_dir() / run_id).symlink_to(archived_run, target_is_directory=True)

    assert agent_api.find_run(label, tag) == run_id


def test_find_run_accepts_linked_regular_launch_metadata(tmp_path, monkeypatch):
    home, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv(project.ENV_VAR, str(home))
    label = "noop_smoke"
    tag = "a" * 32
    reports = project.reports_dir()
    run = reports / f"2026-12-14_15-28-03_{label}_001"
    run.mkdir()
    archived_launch = tmp_path / "archived-launch.json"
    archived_launch.write_text(json.dumps({"tag": tag}), encoding="utf-8")
    (run / "launch.json").symlink_to(archived_launch)

    neighbor = reports / f"2026-12-14_15-28-03_{label}_002"
    neighbor.mkdir()
    nonregular = tmp_path / "nonregular"
    neighbor_launch = neighbor / "launch.json"
    _make_nonregular_metadata(nonregular, monkeypatch, aliases=(neighbor_launch,))
    neighbor_launch.symlink_to(nonregular, target_is_directory=nonregular.is_dir())
    assert agent_api.find_run(label, tag) == run.name


def test_blocking_run_finds_its_archived_report(tmp_path, monkeypatch):
    home, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv(project.ENV_VAR, str(home))
    reports = project.reports_dir()
    archive = tmp_path / "archive"
    archive.mkdir()
    launch_child = run_process.run

    def child(cmd, *, env, **kwargs):
        proc = launch_child(cmd, env=env, **kwargs)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        (run,) = reports.glob("*_noop_smoke_???")
        launch = run / "launch.json"
        if env.get("STEPPER_RUN_TAG") or launch.exists():
            assert json.loads(launch.read_text(encoding="utf-8")) == {
                "tag": env["STEPPER_RUN_TAG"],
            }
        archived_run = archive / run.name
        run.rename(archived_run)
        run.symlink_to(archived_run, target_is_directory=True)
        return proc

    monkeypatch.setattr(run_process, "run", child)
    answer = agent_api.run_flow("noop_smoke", timeout_s=60, bundle=True)

    assert answer["ran"] is True
    (run,) = reports.glob("*_noop_smoke_???")
    assert answer["run_id"] == run.name
    assert answer["report_dir"] == str(run)
    assert answer["status"] == "passed"
    assert answer["exit_code"] == 0
    assert answer["timed_out"] is False
    assert answer["steps"]
    assert [artifact["path"] for artifact in answer["artifacts"]] == [str(run / "report.zip")]
    assert (archive / run.name / "report.zip").is_file()


def test_blocking_lookup_bounds_oversized_launch_reads(tmp_path, monkeypatch):
    home, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv(project.ENV_VAR, str(home))
    label = "noop_smoke"
    reports = project.reports_dir()
    own_run = reports / f"2026-12-14_15-28-03_{label}_001"
    neighbor = reports / f"2026-12-14_15-28-03_{label}_002"
    oversized_launch = neighbor / "launch.json"
    oversized_bytes = 1024 * 1024
    real_open = builtins.open

    def child(cmd, *, env, **kwargs):
        own_run.mkdir()
        if tag := env.get("STEPPER_RUN_TAG"):
            (own_run / "launch.json").write_text(json.dumps({"tag": tag}), encoding="utf-8")
        neighbor.mkdir()
        with oversized_launch.open("wb") as launch:
            launch.write(b'{"tag":')
            launch.truncate(oversized_bytes)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    @contextmanager
    def guarded_open(file, *args, **kwargs):
        with real_open(file, *args, **kwargs) as launch:
            if file != oversized_launch:
                yield launch
                return

            def bounded_read(size=-1):
                assert 0 < size < oversized_bytes, "read of oversized launch metadata is unbounded"
                return launch.read(size)

            yield Mock(wraps=launch, read=bounded_read)

    monkeypatch.setattr(run_process, "run", child)
    monkeypatch.setattr(agent_api, "open", guarded_open, raising=False)
    answer = agent_api.run_flow(label)

    assert answer["ran"] is True
    assert answer["run_id"] == own_run.name


def test_blocking_run_owns_archive_over_newer_linked_report(tmp_path, monkeypatch):
    home, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv(project.ENV_VAR, str(home))
    reports = project.reports_dir()
    label = "same_db"
    neighbor = reports / f"2099-12-01_10-00-00_{label}_001"
    neighbor.mkdir()
    (neighbor / "summary.json").write_text('{"failed": 0}', encoding="utf-8")
    (neighbor / "results.json").write_text(
        '{"steps": [{"num": 1, "status": "passed"}]}', encoding="utf-8")
    flow = agent_api.read_flow("db_smoke")["flow"]
    flow["steps"][3]["extra"]["expected"] = 2
    launch_child = run_process.run
    scratch_paths = []

    def child(cmd, *, env, **kwargs):
        scratch_paths.append(Path(cmd[4]))
        proc = launch_child(cmd, env=env, **kwargs)
        assert proc.returncode == 1, proc.stdout + proc.stderr
        (run,) = (path for path in reports.glob(f"*_{label}_???") if path != neighbor)
        archived_run = tmp_path / run.name
        run.rename(archived_run)
        run.symlink_to(archived_run, target_is_directory=True)
        (neighbor / "launch.json").symlink_to(archived_run / "launch.json")
        return proc

    monkeypatch.setattr(run_process, "run", child)
    answer = agent_api.run_flow(label, flow=flow, bundle=True,
                                env={"STEPPER_DB_PATH": str(home / "child.sqlite")})

    (run,) = (path for path in reports.glob(f"*_{label}_???") if path != neighbor)
    assert (answer["run_id"], answer["status"], answer["exit_code"]) == (run.name, "failed", 1)
    assert answer["report_dir"] == str(run)
    assert answer["steps"][3]["description"] == flow["steps"][3]["description"]
    assert answer["steps"][3]["status"] == "failed"
    assert [artifact["path"] for artifact in answer["artifacts"]] == [str(run / "report.zip")]
    assert (tmp_path / run.name / "report.zip").is_file()
    assert not (neighbor / "report.zip").exists()
    report = agent_api.read_run(run.name)
    assert answer == {**report, "ran": True, "exit_code": 1, "timed_out": False,
                      "artifacts": answer["artifacts"]}
    (scratch,) = scratch_paths
    assert scratch.stem == label
    assert not scratch.parent.exists()


@pytest.mark.parametrize("candidate", ["pre-launch", "launch-link", "run-link"])
def test_blocking_lookup_requires_an_eligible_report(tmp_path, monkeypatch, candidate):
    home, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv(project.ENV_VAR, str(home))
    label = "noop_smoke"
    run = project.reports_dir() / f"2026-12-14_15-28-03_{label}_001"
    unrelated = tmp_path / "unrelated"
    unrelated.mkdir()
    if candidate == "pre-launch":
        run.mkdir()

    def child(cmd, *, env, **kwargs):
        target = run if candidate == "pre-launch" else unrelated
        launch = target / "launch.json"
        if tag := env.get("STEPPER_RUN_TAG"):
            launch.write_text(json.dumps({"tag": tag}), encoding="utf-8")
        if candidate == "launch-link":
            run.mkdir()
            (run / launch.name).symlink_to(launch)
        elif candidate == "run-link":
            run.symlink_to(unrelated, target_is_directory=True)
        return subprocess.CompletedProcess(cmd, 1, "child exited\n", "")

    monkeypatch.setattr(run_process, "run", child)
    answer = agent_api.run_flow(label, bundle=True)

    assert answer.get("error", "").startswith("the run did not start")
    assert answer == {"ran": False, "exit_code": 1, "timed_out": False,
                      "error": answer["error"], "output_tail": ["child exited"]}
    assert not (run / "report.zip").exists()


@pytest.mark.parametrize("metadata", ["launch-link", "run-link", "padded-json"])
def test_find_run_returns_newest_valid_match(tmp_path, monkeypatch, metadata):
    home, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv(project.ENV_VAR, str(home))
    label = "noop_smoke"
    tag = "a" * 32
    reports = project.reports_dir()
    first = reports / f"2026-12-14_15-28-03_{label}_001"
    newest = reports / f"2026-12-14_15-28-03_{label}_002"
    first.mkdir()
    (first / "launch.json").write_text(json.dumps({"tag": tag}), encoding="utf-8")
    if metadata == "run-link":
        newest.symlink_to(first, target_is_directory=True)
    else:
        newest.mkdir()
        launch = newest / "launch.json"
        if metadata == "launch-link":
            launch.symlink_to(first / "launch.json")
        else:
            launch.write_text(" " * 17_000 + json.dumps({"tag": tag}), encoding="utf-8")

    assert agent_api.find_run(label, tag) == newest.name


@pytest.mark.parametrize("unavailable_at", ["snapshot", "lookup"])
@pytest.mark.parametrize("timed_out", [False, True], ids=["exit", "timeout"])
@pytest.mark.parametrize("matching", [True, False], ids=["match", "no-match"])
def test_blocking_run_skips_untraversable_archive(tmp_path, monkeypatch, unavailable_at,
                                                 timed_out, matching):
    home, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv(project.ENV_VAR, str(home))
    reports = project.reports_dir()
    label = "noop_smoke"
    owned = reports / f"2026-12-14_15-28-03_{label}_001"
    neighbor = reports / f"2026-12-14_15-28-03_{label}_002"
    archived = tmp_path / neighbor.name
    archived.mkdir()
    unavailable = unavailable_at == "snapshot"
    if unavailable:
        neighbor.symlink_to(archived, target_is_directory=True)

    real_stat, real_is_dir = Path.stat, Path.is_dir

    def archive_stat(path, **kwargs):
        if unavailable and path in (neighbor, archived):
            raise PermissionError(f"cannot traverse {path}")
        return real_stat(path, **kwargs)

    def archive_is_dir(path, **kwargs):
        # is_dir() answers False for a folder it may not look into. From Python 3.14 it
        # asks the OS without calling Path.stat, so the refusal has to be set here too.
        return not (unavailable and path in (neighbor, archived)) and real_is_dir(path, **kwargs)

    # Keep the permission failure deterministic even when pytest runs as root.
    monkeypatch.setattr(Path, "stat", archive_stat)
    monkeypatch.setattr(Path, "is_dir", archive_is_dir)

    def child(cmd, *, env, timeout, **kwargs):
        nonlocal unavailable
        if tag := env.get("STEPPER_RUN_TAG"):
            (archived / "launch.json").write_text(json.dumps({"tag": tag}), encoding="utf-8")
        if unavailable_at == "lookup":
            neighbor.symlink_to(archived, target_is_directory=True)
        unavailable = unavailable_at == "lookup"
        if matching:
            owned.mkdir()
            if tag:
                (owned / "launch.json").write_text(json.dumps({"tag": tag}), encoding="utf-8")
        if timed_out:
            raise subprocess.TimeoutExpired(cmd, timeout, output=b"child output\n")
        return subprocess.CompletedProcess(cmd, 0, "child output\n", "")

    monkeypatch.setattr(run_process, "run", child)
    answer = agent_api.run_flow(label, timeout_s=15, bundle=True)

    assert answer["timed_out"] is timed_out
    assert answer["exit_code"] == (None if timed_out else 0)
    if matching:
        assert answer["ran"] is True
        assert answer["run_id"] == owned.name
        assert [artifact["path"] for artifact in answer["artifacts"]] == [str(owned / "report.zip")]
    else:
        assert answer["error"].startswith("the run did not start")
        assert answer == {"ran": False, "exit_code": None if timed_out else 0,
                          "timed_out": timed_out, "error": answer["error"],
                          "output_tail": ["child output"]}
    assert not (archived / "report.zip").exists()
