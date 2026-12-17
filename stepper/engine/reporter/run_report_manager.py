"""
run_report_manager.py — Manages per-test report directories and outputs.

Pattern: Factory + Builder
  Creates test-specific report directories.
  Organizes screenshots, JSON, Allure, and logs by test ID.

OCP: Add new report types without modifying this module.
"""

from __future__ import annotations
import errno
import json
import logging
import math
import os
import stat
from datetime import datetime
from pathlib import Path
from typing import Any
from stepper.engine.reporter.redact import redact_output, redact_text

logger = logging.getLogger(__name__)

_HAS_RELATIVE_OPEN = os.open in os.supports_dir_fd and all(
    hasattr(os, flag) for flag in ("O_DIRECTORY", "O_NOFOLLOW", "O_NONBLOCK")
)


class RunReportManager:
    """
    Manages directory structure for reports organized by Test ID.
    
    Each test execution gets:
    - test-{ID}/ folder with screenshots/, logs/, attachments/
    - metadata.json with test environment info
    - summary.json with pass/fail counts
    - results.json with step details
    - performance.json with timing data
    """

    def __init__(self, reports_base: str = "reports"):
        self.reports_base = Path(reports_base)
        self.reports_base.mkdir(parents=True, exist_ok=True)
        
        self.current_test_id: str | None = None
        self.current_test_dir: Path | None = None
        
    def create_test_report_dir(self, test_name: str, run_num: int = 1) -> Path:
        """
        Create a new test report directory with unique ID.
        
        Args:
            test_name: Name of the test (e.g., 'smoke_001', 'search_and_add')
            run_num: Run number for this test today
            
        Returns:
            Path to the created test directory
            
        Example:
            manager.create_test_report_dir('smoke_001', 1)
            → reports/test-20260331_134509_smoke_001_001/
        """
        now = datetime.now()
        date_str = now.strftime("%Y-%m-%d")
        time_str = now.strftime("%H-%M-%S")

        # Sanitize test name
        safe_name = test_name.lower().replace(" ", "_").replace("/", "_")

        # Create unique ID: 2026-04-05_23-59-27_ol_search_and_add_001
        # Two runs of one workflow in the same second used to share a folder,
        # the second overwriting the first's report. Take the next free number.
        while True:
            self.current_test_id = f"{date_str}_{time_str}_{safe_name}_{run_num:03d}"
            self.current_test_dir = self.reports_base / self.current_test_id
            if run_num >= 999:
                self.current_test_dir.mkdir(parents=True, exist_ok=True)
                break
            try:
                # The claim is the mkdir itself, so two processes cannot both win.
                self.current_test_dir.mkdir(parents=True, exist_ok=False)
                break
            except FileExistsError:
                run_num += 1

        # Create sub-directories
        for name in ("screenshots", "videos", "logs", "attachments"):
            (self.current_test_dir / name).mkdir(parents=True, exist_ok=True)

        logger.info(f"Created test report directory: {self.current_test_dir}")
        
        return self.current_test_dir
    
    def get_screenshots_dir(self) -> Path:
        """Get screenshots directory for current test."""
        if not self.current_test_dir:
            raise RuntimeError("No test report directory created yet")
        return self.current_test_dir / "screenshots"
    
    def get_logs_dir(self) -> Path:
        """Get logs directory for current test."""
        if not self.current_test_dir:
            raise RuntimeError("No test report directory created yet")
        return self.current_test_dir / "logs"
    
    def save_metadata(self, metadata: dict[str, Any]) -> None:
        """
        Save test metadata (browser, environment, timestamps).
        
        Args:
            metadata: Dict with test environment info
        """
        if not self.current_test_dir:
            raise RuntimeError("No test report directory created yet")
        
        metadata_file = self.current_test_dir / "metadata.json"
        metadata["test_id"] = self.current_test_id
        metadata["created_at"] = datetime.now().isoformat()
        
        metadata_file.write_text(
            json.dumps(redact_output(metadata), indent=2, default=lambda item: redact_text(str(item))),
            encoding="utf-8"
        )
        logger.info(f"Saved metadata: {metadata_file}")
    
    def save_summary(self, summary: dict[str, Any]) -> None:
        """
        Save test summary (pass/fail counts, duration).
        
        Args:
            summary: Dict with test results summary
        """
        if not self.current_test_dir:
            raise RuntimeError("No test report directory created yet")
        
        summary_file = self.current_test_dir / "summary.json"
        summary["test_id"] = self.current_test_id
        summary["finished_at"] = datetime.now().isoformat()
        
        summary_file.write_text(
            json.dumps(redact_output(summary), indent=2, default=lambda item: redact_text(str(item))),
            encoding="utf-8"
        )
        logger.info(f"Saved summary: {summary_file}")
    
    def save_step_results(self, results: list[dict[str, Any]]) -> None:
        """
        Save detailed step-by-step results.
        
        Args:
            results: List of step result dicts
        """
        if not self.current_test_dir:
            raise RuntimeError("No test report directory created yet")
        
        results_file = self.current_test_dir / "results.json"
        output = {
            "test_id": self.current_test_id,
            "steps": results,
        }
        
        results_file.write_text(
            json.dumps(redact_output(output), indent=2, default=lambda item: redact_text(str(item))),
            encoding="utf-8"
        )
        logger.info(f"Saved results: {results_file}")
    
    def save_performance_metrics(self, metrics: dict[str, Any]) -> None:
        """
        Save performance metrics (step timings, page load times, etc.).
        
        Args:
            metrics: Dict with performance data
        """
        if not self.current_test_dir:
            raise RuntimeError("No test report directory created yet")
        
        perf_file = self.current_test_dir / "step_timings.json"
        metrics["test_id"] = self.current_test_id
        metrics["recorded_at"] = datetime.now().isoformat()
        
        perf_file.write_text(
            json.dumps(redact_output(metrics), indent=2, default=lambda item: redact_text(str(item))),
            encoding="utf-8"
        )
        logger.info(f"Saved step timings: {perf_file}")
    
    def copy_screenshot(self, source_path: Path, step_name: str, step_num: int) -> Path:
        """
        Copy screenshot to test report directory with standardized naming.
        
        Args:
            source_path: Path to source screenshot
            step_name: Name of the step (for filename)
            step_num: Sequential step number
            
        Returns:
            Path to destination screenshot
        """
        if not self.current_test_dir:
            raise RuntimeError("No test report directory created yet")
        
        # Sanitize step name
        safe_name = step_name.lower().replace(" ", "_").replace("/", "_")
        
        # Create filename: 01_step_name.png
        filename = f"{step_num:02d}_{safe_name}.png"
        dest_path = self.get_screenshots_dir() / filename
        
        if source_path.exists():
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            dest_path.write_bytes(source_path.read_bytes())
            logger.info(f"Copied screenshot: {source_path} → {dest_path}")
        
        return dest_path
    
    def save_console_log(self, log_content: str) -> Path:
        """
        Save console/browser output to logs directory.
        
        Args:
            log_content: Console output text
            
        Returns:
            Path to log file
        """
        if not self.current_test_dir:
            raise RuntimeError("No test report directory created yet")
        
        log_file = self.get_logs_dir() / "console.log"
        log_file.write_text(redact_text(log_content), encoding="utf-8")
        logger.info(f"Saved console log: {log_file}")
        
        return log_file
    
    def generate_cross_test_summary(self) -> Path:
        """
        Generate a summary report across all tests in reports/ folder.
        
        Returns:
            Path to summary JSON file
        """
        summary_file = self.reports_base / "summary" / "all_tests_summary.json"
        summary_file.parent.mkdir(parents=True, exist_ok=True)
        
        # Scan all test run directories (format: YYYY-MM-DD_HH-MM-SS_name_NNN)
        test_dirs = sorted(self.reports_base.glob("????-??-??_*"))
        
        rows = {}
        current_rows = {}
        historical = []
        total_passed = total_failed = 0
        current_passed = current_failed = 0

        for index, test_dir in enumerate(test_dirs):
            summary_path = test_dir / "summary.json"
            if test_dir == self.current_test_dir:
                try:
                    summary_path.lstat()
                except FileNotFoundError:
                    continue
                data = json.loads(summary_path.read_text(encoding="utf-8"))
                passed, failed = data.get("passed", 0), data.get("failed", 0)
                current_rows[index] = data
                current_passed, current_failed = passed, failed
            else:
                loaded = _load_historical_summary(test_dir)
                if loaded is None:
                    continue
                data, passed, failed = loaded
                historical.append((index, test_dir.name, data, passed, failed))

            rows[index] = data
            total_passed += passed
            total_failed += failed

        generated_at = datetime.now().isoformat()
        try:
            encoded = _encode_summary(generated_at, list(rows.values()), total_passed, total_failed)
        except (RecursionError, ValueError):
            # Reserve the current row before replaying history, even when it sorts last.
            encoded = _encode_summary(
                generated_at, list(current_rows.values()), current_passed, current_failed
            )
            accepted = current_rows
            passed, failed = current_passed, current_failed
            for index, name, data, row_passed, row_failed in historical:
                prospective = accepted | {index: data}
                ordered = [prospective[key] for key in sorted(prospective)]
                try:
                    candidate = _encode_summary(
                        generated_at, ordered, passed + row_passed, failed + row_failed
                    )
                except (RecursionError, ValueError):
                    _warn_archive(name, "cannot encode aggregate")
                    continue
                encoded = candidate
                accepted = prospective
                passed += row_passed
                failed += row_failed

        summary_file.write_text(encoded, encoding="utf-8")
        logger.info(f"Generated cross-test summary: {summary_file}")
        return summary_file


def _warn_archive(name: str, reason: str) -> None:
    logger.warning("Skipping historical summary %s: %s", ascii(name), reason)


def _load_historical_summary(test_dir: Path) -> tuple[dict[str, Any], int, int] | None:
    summary_path = test_dir / "summary.json"
    try:
        directory = test_dir.lstat()
        if not stat.S_ISDIR(directory.st_mode) or _is_reparse_point(directory):
            _warn_archive(test_dir.name, "unsafe run directory")
            return None
        summary = summary_path.lstat()
        if not stat.S_ISREG(summary.st_mode) or _is_reparse_point(summary):
            _warn_archive(test_dir.name, "unsafe summary path")
            return None
    except FileNotFoundError:
        return None
    except OSError:
        _warn_archive(test_dir.name, "cannot inspect archive")
        return None

    try:
        if _HAS_RELATIVE_OPEN:
            raw = _read_relative_summary(summary_path, directory, summary)
        else:
            # The pathname open is for trusted local report writers on platforms
            # without directory-relative no-follow support. Checks around it
            # cannot prevent a concurrent substitution during open.
            with summary_path.open(encoding="utf-8") as stream:
                opened = os.fstat(stream.fileno())
                current_directory = test_dir.lstat()
                if (
                    not stat.S_ISDIR(current_directory.st_mode)
                    or _is_reparse_point(current_directory)
                    or not os.path.samestat(directory, current_directory)
                ):
                    _warn_archive(test_dir.name, "unsafe run directory")
                    return None
                if (
                    not stat.S_ISREG(opened.st_mode)
                    or _is_reparse_point(opened)
                    or not os.path.samestat(opened, summary)
                ):
                    _warn_archive(test_dir.name, "unsafe summary path")
                    return None
                raw = stream.read()
            # Inspect the pathname after closing the handle so Windows can
            # obtain file identity without a sharing conflict with this read.
            current_summary = summary_path.lstat()
            if (
                not stat.S_ISREG(current_summary.st_mode)
                or _is_reparse_point(current_summary)
                or not os.path.samestat(summary, current_summary)
            ):
                _warn_archive(test_dir.name, "unsafe summary path")
                return None
        if raw is None:
            return None
        data = json.loads(raw, parse_float=_finite_float, parse_constant=_finite_float)
    except FileNotFoundError:
        return None
    except OSError as exc:
        reason = "unsafe archive path" if exc.errno in (errno.ELOOP, errno.ENOTDIR) else "cannot read archive"
        _warn_archive(test_dir.name, reason)
        return None
    except UnicodeDecodeError:
        _warn_archive(test_dir.name, "invalid UTF-8")
        return None
    except (ValueError, RecursionError):
        _warn_archive(test_dir.name, "invalid JSON")
        return None

    if not isinstance(data, dict):
        _warn_archive(test_dir.name, "expected a JSON object")
        return None
    passed, failed = data.get("passed", 0), data.get("failed", 0)
    if any(type(count) is not int or count < 0 for count in (passed, failed)):
        _warn_archive(test_dir.name, "invalid counts")
        return None
    return data, passed, failed


def _is_reparse_point(info: os.stat_result) -> bool:
    return bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _read_relative_summary(
    summary_path: Path, directory: os.stat_result, summary: os.stat_result
) -> str | None:
    test_dir = summary_path.parent
    dir_fd = os.open(test_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if not os.path.samestat(directory, os.fstat(dir_fd)):
            _warn_archive(test_dir.name, "unsafe run directory")
            return None
        # A FIFO substituted after inspection must not block the open.
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        summary_fd = os.open(summary_path.name, flags, dir_fd=dir_fd)
        try:
            opened = os.fstat(summary_fd)
            if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(opened, summary):
                _warn_archive(test_dir.name, "unsafe summary path")
                return None
            with os.fdopen(summary_fd, encoding="utf-8", closefd=False) as stream:
                return stream.read()
        finally:
            os.close(summary_fd)
    finally:
        os.close(dir_fd)


def _finite_float(value: str) -> float:
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ValueError("nonfinite JSON number")
    return parsed


def _encode_summary(generated_at: str, rows: list[dict[str, Any]], passed: int, failed: int) -> str:
    total = passed + failed
    output = {
        "generated_at": generated_at,
        "total_tests": len(rows),
        "total_passed": passed,
        "total_failed": failed,
        "success_rate": passed / total if total > 0 else 1.0,
        "tests": rows,
    }
    return json.dumps(redact_output(output), indent=2, default=lambda item: redact_text(str(item)))
