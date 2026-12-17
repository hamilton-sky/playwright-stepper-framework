"""Regression coverage for archive aggregation at the CLI and report boundaries."""

import json
import os
import stat
import subprocess  # nosec B404 - the test starts child processes with argv lists
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from stepper.engine.reporter import run_report_manager
from stepper.engine.reporter.run_report_manager import RunReportManager

FIRST = "2000-01-01_first"
BAD = "2000-01-02_bad"
LAST = "2099-01-01_last"
HAS_RELATIVE_OPEN = os.open in os.supports_dir_fd and all(
    hasattr(os, flag) for flag in ("O_DIRECTORY", "O_NOFOLLOW", "O_NONBLOCK")
)


def _summary(base, name, raw):
    path = base / name / "summary.json"
    path.parent.mkdir()
    path.write_bytes(raw)
    return path


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_public_cli_ignores_unreadable_archive(tmp_path):
    reports = tmp_path / "reports"
    reports.mkdir()
    old = {"test_id": FIRST, "passed": 3, "failed": 1}
    _summary(reports, FIRST, json.dumps(old).encode())
    blocked = _summary(reports, BAD, b'{"passed": 999}')
    env = dict(os.environ, STEPPER_HOME=str(tmp_path), PYTHONIOENCODING="utf-8")
    blocked.chmod(0)
    try:
        try:
            blocked.read_bytes()
        except PermissionError:
            permission_source = "filesystem"
        else:
            permission_source = "path-specific fallback"
            (tmp_path / "sitecustomize.py").write_text(
                "import os\n"
                "from pathlib import Path\n"
                "target = Path(os.environ['BLOCKED_ARCHIVE_SUMMARY'])\n"
                "trace = target.parent / 'denied-via'\n"
                "original = Path.open\n"
                "def guarded(self, *args, **kwargs):\n"
                "    if self == target:\n"
                "        trace.write_text('path', encoding='ascii')\n"
                "        raise PermissionError('PRIVATE_ARCHIVE_ERROR')\n"
                "    return original(self, *args, **kwargs)\n"
                "Path.open = guarded\n"
                "original_os_open = os.open\n"
                "parent = target.parent.stat()\n"
                "def guarded_os_open(path, flags, *args, dir_fd=None):\n"
                "    if dir_fd is not None and path == target.name and os.path.samestat(os.fstat(dir_fd), parent):\n"
                "        trace.write_text('relative', encoding='ascii')\n"
                "        raise PermissionError('PRIVATE_ARCHIVE_ERROR')\n"
                "    return original_os_open(path, flags, *args, dir_fd=dir_fd)\n"
                "if original_os_open in os.supports_dir_fd:\n"
                "    os.supports_dir_fd.add(guarded_os_open)\n"
                "os.open = guarded_os_open\n",
                encoding="utf-8",
            )
            env["BLOCKED_ARCHIVE_SUMMARY"] = str(blocked)
            env["PYTHONPATH"] = os.pathsep.join(filter(None, (str(tmp_path), env.get("PYTHONPATH"))))
        result = subprocess.run(  # nosec B603 - sys.executable or a fixed tool, fixed argv, no shell
            [sys.executable, "-m", "stepper", "run", "noop_smoke"],
            env=env, encoding="utf-8", capture_output=True, timeout=30, check=False,
        )
    finally:
        blocked.chmod(0o600)

    current, = reports.glob("*_noop_smoke_*")
    for artifact in ("summary.json", "results.json", "step_timings.json", "metadata.json", "logs/run.log"):
        assert (current / artifact).is_file()
    row = _read(current / "summary.json")
    assert (row["passed"], row["failed"], row["skipped"]) == (2, 0, 1)
    permission_error = "PermissionError" in result.stdout + result.stderr
    assert (result.returncode, permission_error) == (0, False), permission_source
    aggregate = _read(reports / "summary/all_tests_summary.json")
    assert aggregate["tests"] == [old, row]
    assert (aggregate["total_passed"], aggregate["total_failed"]) == (5, 1)
    logs = result.stdout + result.stderr + (current / "logs/run.log").read_text(encoding="utf-8")
    assert f"Skipping historical summary {ascii(BAD)}: cannot read archive" in logs
    assert "PRIVATE_ARCHIVE_ERROR" not in logs
    if permission_source == "path-specific fallback":
        assert (blocked.parent / "denied-via").read_text(encoding="ascii") == (
            "relative" if HAS_RELATIVE_OPEN else "path"
        )


@pytest.fixture
def archive(tmp_path):
    manager = RunReportManager(str(tmp_path / "reports"))
    _summary(manager.reports_base, LAST, b'{"failed": 2, "legacy": true}')
    _summary(manager.reports_base, FIRST, b'{"passed": 3}')
    current = manager.create_test_report_dir("current") / "summary.json"
    current.write_bytes(b'{"passed": 5, "failed": 4}')
    return manager, current


def _assert_kept(archive):
    manager, current = archive
    summary = _read(manager.generate_cross_test_summary())
    assert summary["tests"] == [{"passed": 3}, _read(current), {"failed": 2, "legacy": True}]
    assert (summary["total_tests"], summary["total_passed"], summary["total_failed"]) == (3, 8, 6)
    assert summary["success_rate"] == 8 / 14


def _warnings(caplog):
    return [record.getMessage() for record in caplog.records if record.levelname == "WARNING"]


def _warning(caplog):
    warning, = _warnings(caplog)
    assert ascii(BAD)[1:-1] in warning
    assert warning.isprintable()
    assert "PRIVATE" not in warning
    return warning


def test_warning_escapes_control_characters(caplog):
    run_report_manager._warn_archive("2000-01-02_bad\n\x1b", "cannot inspect archive")
    assert _warnings(caplog) == [
        r"Skipping historical summary '2000-01-02_bad\n\x1b': cannot inspect archive"
    ]


def test_missing_summaries_are_quiet(archive, caplog):
    manager, current = archive
    (manager.reports_base / BAD).mkdir()
    current.unlink()
    summary = _read(manager.generate_cross_test_summary())
    assert summary["tests"] == [{"passed": 3}, {"failed": 2, "legacy": True}]
    assert not _warnings(caplog)


@pytest.mark.parametrize("raw", [
    b'\xffPRIVATE', b'{"PRIVATE":', b'["PRIVATE"]',
    b'{"passed":100,"failed":-1}', b'{"passed":true,"failed":100}',
    b'{"passed":100,"failed":"PRIVATE"}', b'{"passed":100,"failed":1.5}',
    b'{"passed":100,"failed":NaN}', b'{"passed":100,"failed":null}',
])
def test_invalid_history_is_skipped(archive, caplog, raw):
    manager, _ = archive
    _summary(manager.reports_base, BAD, raw)
    _assert_kept(archive)
    _warning(caplog)


@pytest.mark.parametrize("token", [b"NaN", b"Infinity", b"-Infinity", b"1e999"])
def test_nonfinite_historical_metadata_is_rejected(archive, caplog, token):
    manager, _ = archive
    raw = b'{"passed":100,"metadata":[{"number":' + token + b'}]}'
    _summary(manager.reports_base, BAD, raw)
    _assert_kept(archive)
    assert _warning(caplog).endswith("invalid JSON")


@pytest.mark.parametrize(
    "relative_open",
    [False, pytest.param(True, marks=pytest.mark.skipif(
        not HAS_RELATIVE_OPEN, reason="directory-relative no-follow open unavailable"
    ))],
)
def test_historical_reader_checks_opened_file_type(archive, monkeypatch, caplog, relative_open):
    monkeypatch.setattr(run_report_manager, "_HAS_RELATIVE_OPEN", relative_open, raising=False)
    manager, _ = archive
    path = _summary(manager.reports_base, BAD, b'{"passed":100}')
    identity = path.stat()
    original = os.fstat

    def inspected(fd):
        info = original(fd)
        if os.path.samestat(info, identity):
            return os.stat_result((stat.S_IFIFO, *info[1:]))
        return info

    monkeypatch.setattr(os, "fstat", inspected)
    _assert_kept(archive)
    assert _warning(caplog).endswith("unsafe summary path")


@pytest.mark.parametrize("source", ["opened file", "summary path"])
def test_compatibility_reader_rejects_reparse_attribute(archive, monkeypatch, caplog, source):
    monkeypatch.setattr(run_report_manager, "_HAS_RELATIVE_OPEN", False)
    manager, _ = archive
    path = _summary(manager.reports_base, BAD, b'{"passed":100}')
    identity = path.lstat()
    reparse = SimpleNamespace(
        st_mode=identity.st_mode, st_ino=identity.st_ino, st_dev=identity.st_dev,
        st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT,
    )

    if source == "opened file":
        original = os.fstat

        def inspected(fd):
            info = original(fd)
            return reparse if os.path.samestat(info, identity) else info

        monkeypatch.setattr(os, "fstat", inspected)
    else:
        original = Path.lstat
        inspections = 0

        def inspected(candidate):
            nonlocal inspections
            if candidate == path:
                inspections += 1
                if inspections == 2:
                    return reparse
            return original(candidate)

        monkeypatch.setattr(Path, "lstat", inspected)

    _assert_kept(archive)
    assert _warning(caplog).endswith("unsafe summary path")


def _symlink(path, target, *, directory=False):
    try:
        path.symlink_to(target, target_is_directory=directory)
    except NotImplementedError:
        pytest.skip("symbolic links unavailable")
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("creating symbolic links requires Windows privileges")
        raise


@pytest.mark.parametrize("kind", [
    "run_link", "summary_link", "run_file", "summary_dir",
    pytest.param("fifo", marks=pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFO unavailable")),
])
def test_unsafe_history_is_never_opened(archive, tmp_path, monkeypatch, caplog, kind):
    manager, _ = archive
    target = _summary(tmp_path, "outside", b'{"passed":100}')
    run = manager.reports_base / BAD
    path = run / "summary.json"
    if kind == "run_link":
        _symlink(run, target.parent, directory=True)
    elif kind == "run_file":
        run.touch()
    else:
        run.mkdir()
        if kind == "summary_link":
            _symlink(path, target)
        elif kind == "summary_dir":
            path.mkdir()
        else:
            os.mkfifo(path)

    identity = run.lstat()

    def reject_open(original):
        def guarded(candidate, *args, **kwargs):
            assert candidate not in (run, str(run), path, str(path))
            dir_fd = kwargs.get("dir_fd")
            if candidate == path.name and dir_fd is not None:
                assert not os.path.samestat(os.fstat(dir_fd), identity)
            return original(candidate, *args, **kwargs)
        return guarded

    monkeypatch.setattr(Path, "open", reject_open(Path.open))
    monkeypatch.setattr(os, "open", reject_open(os.open))
    _assert_kept(archive)
    _warning(caplog)


@pytest.mark.parametrize("method", ["lstat", "open"])
def test_historical_io_error_is_local(archive, monkeypatch, caplog, method):
    manager, _ = archive
    path = _summary(manager.reports_base, BAD, b'{"passed":100}')
    parent = path.parent.stat()
    owner = os if method == "open" and run_report_manager._HAS_RELATIVE_OPEN else Path
    original = getattr(owner, method)

    def denied(candidate, *args, **kwargs):
        dir_fd = kwargs.get("dir_fd")
        if candidate == path or (
            candidate == path.name and dir_fd is not None
            and os.path.samestat(os.fstat(dir_fd), parent)
        ):
            raise PermissionError(f"PRIVATE {path}")
        return original(candidate, *args, **kwargs)

    monkeypatch.setattr(owner, method, denied)
    _assert_kept(archive)
    _warning(caplog)


@pytest.mark.parametrize("fault", ["inspection", "read", "parse", "mkdir", "write"])
def test_required_failure_propagates(archive, monkeypatch, fault):
    manager, current = archive
    _summary(manager.reports_base, BAD, b'{"PRIVATE":')
    output_dir = manager.reports_base / "summary"
    if fault == "mkdir":
        output_dir.touch()
        expected = FileExistsError
    elif fault == "write":
        (output_dir / "all_tests_summary.json").mkdir(parents=True)
        expected = PermissionError if os.name == "nt" else IsADirectoryError
    elif fault == "parse":
        current.write_text('{"current":', encoding="utf-8")
        expected = json.JSONDecodeError
    else:
        method = "lstat" if fault == "inspection" else "open"
        original = getattr(Path, method)

        def denied(candidate, *args, **kwargs):
            if candidate == current:
                raise PermissionError("current summary")
            return original(candidate, *args, **kwargs)

        monkeypatch.setattr(Path, method, denied)
        expected = PermissionError

    with pytest.raises(expected) as error:
        manager.generate_cross_test_summary()
    if fault == "parse":
        assert error.value.doc == '{"current":'


def test_parser_limits_are_local(archive, caplog):
    manager, _ = archive
    limit = sys.get_int_max_str_digits() or sys.int_info.default_max_str_digits
    previous = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(limit)
    try:
        _summary(manager.reports_base, BAD, b'{"passed":' + b"9" * (limit + 1) + b"}")
        depth = sys.getrecursionlimit()
        _summary(manager.reports_base, "2000-01-03_nested", b'{"value":' + b"[" * depth + b"0" + b"]" * depth + b"}")
        _assert_kept(archive)
        assert len(_warnings(caplog)) == 2
    finally:
        sys.set_int_max_str_digits(previous)


def test_nested_row_fails_encoding_after_parse(archive, caplog):
    manager, _ = archive
    for depth in range(sys.getrecursionlimit(), 0, -1):
        raw = b'{"passed":100,"failed":100,"nested":' + b"[" * depth + b"0" + b"]" * depth + b"}"
        limit = sys.getrecursionlimit()
        try:
            # Allow for _assert_kept, aggregation, and the historical loader.
            sys.setrecursionlimit(limit - 3)
            row = json.loads(raw)
        except RecursionError:
            continue
        finally:
            sys.setrecursionlimit(limit)
        try:
            # The encoder runs at the same depth as the historical loader.
            sys.setrecursionlimit(limit - 3)
            json.dumps({"tests": [row]}, indent=2, default=str)
        except RecursionError:
            _summary(manager.reports_base, BAD, raw)
            break
        finally:
            sys.setrecursionlimit(limit)
    else:
        if sys.version_info >= (3, 13):
            # 3.13's C encoder handles indent= and is bounded by the C recursion
            # limit, which is deeper than the parser's Python one: every row
            # that parses also encodes, so the case cannot arise here.
            pytest.skip("json encodes deeper than it parses on Python 3.13+")
        pytest.fail("No parseable archive row exceeded aggregate encoding depth")

    _assert_kept(archive)
    assert "encod" in _warning(caplog).lower()


@pytest.mark.parametrize(("count", "prefix"), [("passed", 8), ("failed", 4)])
def test_prospective_count_fails_encoding_after_parse(archive, caplog, count, prefix):
    manager, _ = archive
    previous = sys.get_int_max_str_digits()
    limit = previous or sys.int_info.default_max_str_digits
    sys.set_int_max_str_digits(limit)
    try:
        row = {"passed": 100, "failed": 100}
        row[count] = 10 ** limit - prefix
        encoded = json.dumps(row)
        assert json.loads(encoded) == row
        with pytest.raises(ValueError):
            json.dumps({"total": row[count] + prefix})
        _summary(manager.reports_base, BAD, encoded.encode())
        _assert_kept(archive)
        assert "encod" in _warning(caplog).lower()
    finally:
        sys.set_int_max_str_digits(previous)


# ── Native Windows ────────────────────────────────────────────────────────────
#
# The tests above simulate Windows behaviour (a reparse attribute, a permission
# error) so they run everywhere. These need a real Windows filesystem and run on
# the CI job named "Windows": a directory junction made with the Win32 API,
# which needs no administrator rights, and a read denied by an ACL, which chmod
# cannot express on Windows.

windows_only = pytest.mark.skipif(os.name != "nt", reason="needs a real Windows filesystem")


@windows_only
def test_windows_junction_to_another_run_is_never_followed(archive, tmp_path, caplog):
    import _winapi

    manager, _ = archive
    outside = _summary(tmp_path, "outside", b'{"passed":100}')
    junction = manager.reports_base / BAD
    _winapi.CreateJunction(str(outside.parent), str(junction))
    assert junction.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
    assert (junction / "summary.json").read_bytes() == b'{"passed":100}'

    _assert_kept(archive)
    assert _warning(caplog).endswith("unsafe run directory")


@windows_only
def test_windows_acl_denied_summary_is_skipped(archive, caplog):
    manager, _ = archive
    path = _summary(manager.reports_base, BAD, b'{"passed":100}')
    user = os.environ["USERNAME"]
    icacls = [os.path.join(os.environ["SystemRoot"], "System32", "icacls.exe"), str(path)]
    subprocess.run([*icacls, "/deny", f"{user}:(R)"], check=True, capture_output=True)  # nosec B603 - icacls by absolute path, fixed argv
    try:
        with pytest.raises(PermissionError):
            path.read_bytes()
        _assert_kept(archive)
        assert _warning(caplog).endswith("cannot read archive")
    finally:
        subprocess.run([*icacls, "/remove:d", user], check=True, capture_output=True)  # nosec B603 - icacls by absolute path, fixed argv


@windows_only
def test_windows_summary_locked_by_another_process_is_skipped(archive, caplog):
    """A summary another process holds open with no sharing (a run still
    writing it) is a sharing violation on Windows, not a readable file."""
    import _winapi

    manager, _ = archive
    path = _summary(manager.reports_base, BAD, b'{"passed":100}')
    handle = _winapi.CreateFile(str(path), _winapi.GENERIC_READ, 0, 0,
                                _winapi.OPEN_EXISTING, 0, 0)
    try:
        with pytest.raises(PermissionError):
            path.read_bytes()
        _assert_kept(archive)
        assert _warning(caplog).endswith(("cannot read archive", "cannot inspect archive"))
    finally:
        _winapi.CloseHandle(handle)
