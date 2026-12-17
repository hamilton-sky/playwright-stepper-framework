import json
import logging
import os
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import pytest

from stepper.engine.reporter.run_report_manager import RunReportManager


LOGGER = "stepper.engine.reporter.run_report_manager"
BAD_ID = "2001-01-02_01-00-00_bad\nentry_001"
BEFORE_ID = "2001-01-01_01-00-00_before_001"
AFTER_ID = "2001-01-03_01-00-00_after_001"
BEFORE = {"test_id": BEFORE_ID, "passed": 2, "failed": 1}
AFTER = {"test_id": AFTER_ID, "passed": 3, "failed": 2}


class UnexpectedFifoOpen(RuntimeError):
    pass


def write_summary(reports, run_id, row):
    path = reports / run_id / "summary.json"
    path.parent.mkdir()
    path.write_text(json.dumps(row), encoding="utf-8")
    return path


def write_malformed_summary(reports, run_id):
    path = reports / run_id / "summary.json"
    path.parent.mkdir()
    path.write_text('{"incomplete":', encoding="utf-8")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def manager(tmp_path):
    return RunReportManager(str(tmp_path / "reports"))


def assert_aggregate(manager, rows, passed, failed):
    try:
        path = manager.generate_cross_test_summary()
    except (OSError, ValueError, TypeError, AttributeError, RecursionError, UnexpectedFifoOpen) as exc:
        path = type(exc).__name__
    expected_path = manager.reports_base / "summary" / "all_tests_summary.json"
    assert str(path) == str(expected_path)
    aggregate = read_json(path)
    datetime.fromisoformat(aggregate.pop("generated_at"))
    assert aggregate == {
        "total_tests": len(rows),
        "total_passed": passed,
        "total_failed": failed,
        "success_rate": passed / (passed + failed) if passed + failed else 1.0,
        "tests": rows,
    }


def warning_messages(caplog):
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == LOGGER and record.levelno == logging.WARNING
    ]


def assert_safe_warning(caplog, reports):
    warnings = warning_messages(caplog)
    assert len(warnings) == 1
    warning = warnings[0]
    escaped_ids = [BAD_ID.replace("\n", escape) for escape in (r"\n", r"\x0a", r"\u000a")]
    escaped_id = next((run_id for run_id in escaped_ids if run_id in warning), None)
    assert escaped_id is not None, warning
    assert any(character.isalpha() for character in warning.replace(escaped_id, ""))
    assert all(character.isprintable() for character in warning)
    for private_text in (str(reports), "PRIVATE_ARCHIVE_CONTENT", "PRIVATE_OS_DETAIL"):
        assert private_text not in warning


# In an isolated project with an unreadable older summary and a valid older run,
# `python -m stepper run noop_smoke` exits 0. Its current `summary.json`, `results.json`,
# `step_timings.json`, `metadata.json` and run log remain available. The summary
# reports two passes and one skipped step. The aggregate includes the current and valid older rows.
def test_public_cli_success_and_artifacts(tmp_path):
    reports = tmp_path / "reports"
    reports.mkdir()
    write_summary(reports, BEFORE_ID, BEFORE)
    unreadable = write_summary(reports, BAD_ID, {"passed": 99})
    unreadable.chmod(0)
    env = dict(os.environ, STEPPER_HOME=str(tmp_path))

    permission_fallback = os.access(unreadable, os.R_OK)
    if permission_fallback:
        # A privileged Python process may still read mode-000 files.
        (tmp_path / "sitecustomize.py").write_text(
            "import os\n"
            "from pathlib import Path\n"
            "target = Path(os.environ['ARCHIVE_PERMISSION_FIXTURE'])\n"
            "def deny_target(original):\n"
            "    def guarded(path, *args, **kwargs):\n"
            "        if isinstance(path, (str, bytes, os.PathLike)) and Path(os.fsdecode(path)) == target:\n"
            "            raise PermissionError('PRIVATE_OS_DETAIL')\n"
            "        return original(path, *args, **kwargs)\n"
            "    return guarded\n"
            "os.stat = deny_target(os.stat)\n"
            "os.lstat = deny_target(os.lstat)\n"
            "os.open = deny_target(os.open)\n"
            "Path.open = deny_target(Path.open)\n",
            encoding="utf-8",
        )
        env["ARCHIVE_PERMISSION_FIXTURE"] = str(unreadable)
        env["PYTHONPATH"] = os.pathsep.join(
            filter(None, [str(tmp_path), env.get("PYTHONPATH")])
        )

    try:
        result = subprocess.run(
            [sys.executable, "-m", "stepper", "run", "noop_smoke"],
            env=env, capture_output=True, text=True, timeout=30,
        )
    finally:
        unreadable.chmod(0o600)

    runs = list(reports.glob("*_noop_smoke_*"))
    assert len(runs) == 1
    current, = runs
    for filename in ("summary.json", "results.json", "step_timings.json", "metadata.json", "logs/run.log"):
        assert (current / filename).is_file()
    summary = read_json(current / "summary.json")
    assert (summary["passed"], summary["failed"], summary["skipped"]) == (2, 0, 1)
    permission_denied = "PermissionError" in result.stderr or "Permission denied" in result.stderr
    assert (result.returncode, permission_denied) == (0, False), (
        "simulated denial" if permission_fallback else "filesystem denial"
    )
    aggregate = read_json(reports / "summary" / "all_tests_summary.json")
    assert aggregate["tests"] == [BEFORE, summary]
    assert (aggregate["total_tests"], aggregate["total_passed"], aggregate["total_failed"]) == (2, 4, 1)
    assert aggregate["success_rate"] == 0.8


# The existing date-shaped scan order, original rows, output keys, counts, and
# success rate are preserved. Omitted `passed` or `failed` contributes zero without
# modifying the row. A zero denominator retains success rate 1.0.
@pytest.mark.parametrize(("passed", "failed"), [(5, 2), (0, 0)])
def test_valid_aggregation_and_legacy_defaults(manager, passed, failed):
    first = {"failed": failed, "extra": {"kept": True}}
    last = {"passed": passed}
    write_summary(manager.reports_base, AFTER_ID, last)
    write_summary(manager.reports_base, BEFORE_ID, first)
    write_summary(manager.reports_base, "not-a-run", {"passed": 100})
    assert_aggregate(manager, [first, last], passed, failed)

    write_malformed_summary(manager.reports_base, BAD_ID)
    assert_aggregate(manager, [first, last], passed, failed)


# A genuinely absent summary is omitted quietly, including for the current run.
def test_absent_historical_and_current_summaries_are_quiet(manager, caplog):
    manager.create_test_report_dir("current")
    (manager.reports_base / BEFORE_ID).mkdir()
    write_summary(manager.reports_base, AFTER_ID, AFTER)
    assert_aggregate(manager, [AFTER], 3, 2)
    assert warning_messages(caplog) == []

    write_malformed_summary(manager.reports_base, BAD_ID)
    assert_aggregate(manager, [AFTER], 3, 2)
    assert_safe_warning(caplog, manager.reports_base)


# An unreadable historical path, a nonregular or symlinked candidate, invalid
# UTF-8, malformed JSON, a non-object summary, invalid count metadata, an
# unencodable nested row, or a row that makes either aggregate count unencodable
# excludes only that row. The warning gives an escaped run identifier and a
# fixed reason, without raw archive content, exception text, absolute paths or
# literal control characters from the entry name.
@pytest.mark.parametrize("fault", [
    "unreadable", "uninspectable", "directory", "fifo", "summary_symlink", "run_symlink", "utf8", "json",
    "non_object", "negative", "boolean", "string", "fraction", "nonfinite", "null",
])
def test_historical_isolation_and_safe_warning(manager, tmp_path, caplog, monkeypatch, fault):
    reports = manager.reports_base
    write_summary(reports, BEFORE_ID, BEFORE)
    write_summary(reports, AFTER_ID, AFTER)
    current_dir = manager.create_test_report_dir("current")
    current = {"passed": 4, "failed": 0}
    manager.save_summary(current)
    run = reports / BAD_ID
    bad = run / "summary.json"
    if fault == "run_symlink":
        target = write_summary(tmp_path, "outside", {"passed": 100})
        run.symlink_to(target.parent, target_is_directory=True)
    else:
        run.mkdir()
        if fault == "directory":
            bad.mkdir()
        elif fault == "fifo":
            os.mkfifo(bad)
            reject_fifo_open(monkeypatch, bad)
        elif fault == "summary_symlink":
            target = write_summary(tmp_path, "outside", {"passed": 100})
            bad.symlink_to(target)
        elif fault in {"unreadable", "uninspectable"}:
            bad.write_text('{"passed": 100}', encoding="utf-8")
        elif fault == "utf8":
            bad.write_bytes(b"PRIVATE_ARCHIVE_CONTENT\xff")
        elif fault == "json":
            bad.write_text('{"PRIVATE_ARCHIVE_CONTENT":', encoding="utf-8")
        elif fault == "non_object":
            bad.write_text('["PRIVATE_ARCHIVE_CONTENT"]', encoding="utf-8")
        else:
            invalid = {
                "negative": -1, "boolean": True, "string": "PRIVATE_ARCHIVE_CONTENT",
                "fraction": 1.5, "nonfinite": float("inf"), "null": None,
            }
            bad.write_text(json.dumps({"passed": 100, "failed": invalid[fault]}), encoding="utf-8")
    current = read_json(current_dir / "summary.json")
    if fault in {"unreadable", "uninspectable"}:
        with deny_access(monkeypatch, bad, inspect=fault == "uninspectable"):
            assert_aggregate(manager, [BEFORE, AFTER, current], 9, 3)
    else:
        assert_aggregate(manager, [BEFORE, AFTER, current], 9, 3)
    assert_safe_warning(caplog, reports)


def matches_target(candidate, target, dir_fd):
    if not isinstance(candidate, (str, bytes, os.PathLike)):
        return False
    path = Path(os.fsdecode(candidate))
    return path == target or (
        dir_fd is not None and path == Path(target.name)
        and os.path.samestat(os.fstat(dir_fd), target.parent.stat())
    )


def reject_fifo_open(monkeypatch, fifo):
    for owner, method in [(os, "open"), (Path, "open")]:
        original = getattr(owner, method)

        def guarded(candidate, *args, original=original, **kwargs):
            if matches_target(candidate, fifo, kwargs.get("dir_fd")):
                raise UnexpectedFifoOpen("A historical FIFO reached the file reader")
            return original(candidate, *args, **kwargs)

        monkeypatch.setattr(owner, method, guarded)


@contextmanager
def deny_access(monkeypatch, summary, *, inspect):
    # Removing search permission prevents inspection. Removing read permission
    # leaves the summary inspectable but prevents reading it.
    blocked = summary.parent if inspect else summary
    mode = blocked.stat().st_mode
    blocked.chmod(0)
    try:
        access = os.X_OK if inspect else os.R_OK
        if os.access(blocked, access):
            # Fall back to path-scoped faults on privileged hosts.
            targets = [(os, "stat"), (os, "lstat")] if inspect else [
                (os, "open"), (Path, "open"),
            ]
            with monkeypatch.context() as scoped_patch:
                for owner, method in targets:
                    original = getattr(owner, method)

                    def guarded(candidate, *args, original=original, **kwargs):
                        if matches_target(candidate, summary, kwargs.get("dir_fd")):
                            raise PermissionError(f"PRIVATE_OS_DETAIL: {summary}")
                        return original(candidate, *args, **kwargs)

                    scoped_patch.setattr(owner, method, guarded)
                yield
        else:
            yield
    finally:
        blocked.chmod(mode)


# An unencodable nested row excludes only that row.
def test_historical_nested_row_encoding_failure_preserves_rows_and_totals(manager, caplog):
    reports = manager.reports_base
    write_summary(reports, BEFORE_ID, BEFORE)
    write_summary(reports, AFTER_ID, AFTER)
    current_dir = manager.create_test_report_dir("current")
    manager.save_summary({"passed": 4, "failed": 4})
    current = read_json(current_dir / "summary.json")
    bad = reports / BAD_ID / "summary.json"
    bad.parent.mkdir()

    # Build raw JSON so fixture creation does not hit the encoder's limit.
    # The aggregate adds an object and an array around the historical row.
    for depth in range(sys.getrecursionlimit(), 0, -1):
        raw = '{"passed": 100, "failed": 100, "nested":' + "[" * depth + "0" + "]" * depth + "}"
        try:
            json.loads(raw)
        except RecursionError:
            continue
        # Leave room for the call frames between this test and parsing.
        depth -= 3
        raw = '{"passed": 100, "failed": 100, "nested":' + "[" * depth + "0" + "]" * depth + "}"
        json.loads(raw)
        break
    else:
        pytest.fail("Could not construct a parseable nested archive fixture")
    bad.write_text(raw, encoding="utf-8")

    assert_aggregate(manager, [BEFORE, AFTER, current], 9, 7)
    assert_safe_warning(caplog, reports)


# A row that makes either aggregate count unencodable excludes only that row.
@pytest.mark.parametrize("count", ["passed", "failed"])
def test_historical_count_encoding_overflow_preserves_both_totals(manager, caplog, count):
    limit = sys.int_info.str_digits_check_threshold
    previous_limit = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(limit)
    try:
        reports = manager.reports_base
        write_summary(reports, BEFORE_ID, BEFORE)
        write_summary(reports, AFTER_ID, AFTER)
        current_dir = manager.create_test_report_dir("current")
        manager.save_summary({"passed": 4, "failed": 4})
        bad = {"passed": 100, "failed": 100}
        bad[count] = int("9" * limit) - BEFORE[count] - AFTER[count]
        write_summary(reports, BAD_ID, bad)
        assert_aggregate(manager, [BEFORE, AFTER, read_json(current_dir / "summary.json")], 9, 7)
        assert_safe_warning(caplog, reports)
    finally:
        sys.set_int_max_str_digits(previous_limit)


# Current-summary inspection, read and parse failures for an existing summary
# still propagate to the caller. So do aggregate directory creation and write failures.
@pytest.mark.parametrize("fault", ["inspection", "read", "parse", "mkdir", "write"])
def test_current_and_output_failure_visibility(manager, monkeypatch, fault):
    current = manager.create_test_report_dir("current") / "summary.json"
    current.write_text('{"passed": 1}', encoding="utf-8")
    out_dir = manager.reports_base / "summary"
    output = out_dir / "all_tests_summary.json"
    write_malformed_summary(manager.reports_base, BAD_ID)

    outcome = "required failure surfaced"
    try:
        assert_failure_propagates(manager, current, out_dir, output, fault, monkeypatch)
    except json.JSONDecodeError as exc:
        if exc.doc != '{"incomplete":':
            raise
        outcome = f"historical JSON masked the {fault} failure"
    assert outcome == "required failure surfaced"

    assert_aggregate(manager, [{"passed": 1}], 1, 0)


def assert_failure_propagates(manager, current, out_dir, output, fault, monkeypatch):
    if fault in {"inspection", "read"}:
        with deny_access(monkeypatch, current, inspect=fault == "inspection"):
            with pytest.raises(PermissionError):
                manager.generate_cross_test_summary()
    elif fault == "parse":
        current.write_text('{"current":', encoding="utf-8")
        with pytest.raises(json.JSONDecodeError) as error:
            manager.generate_cross_test_summary()
        assert error.value.doc == '{"current":'
        current.write_text('{"passed": 1}', encoding="utf-8")
    elif fault == "mkdir":
        out_dir.touch()
        with pytest.raises(FileExistsError):
            manager.generate_cross_test_summary()
        out_dir.unlink()
    else:
        output.mkdir(parents=True)
        with pytest.raises(IsADirectoryError):
            manager.generate_cross_test_summary()
        output.rmdir()


@pytest.mark.parametrize("fault", ["fifo", "unreadable"])
def test_guarded_open_matches_a_directory_relative_summary(monkeypatch, tmp_path, fault, request):
    target = tmp_path / "summary.json"
    target.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(os, "access", lambda *args: True)
    directory = os.open(tmp_path, os.O_RDONLY)
    request.addfinalizer(lambda: os.close(directory))
    with monkeypatch.context() as scoped:
        if fault == "fifo":
            reject_fifo_open(scoped, target)
            with pytest.raises(UnexpectedFifoOpen):
                os.close(os.open(target.name, os.O_RDONLY, dir_fd=directory))
        else:
            with deny_access(scoped, target, inspect=False):
                with pytest.raises(PermissionError, match="PRIVATE_OS_DETAIL"):
                    os.close(os.open(target.name, os.O_RDONLY, dir_fd=directory))
