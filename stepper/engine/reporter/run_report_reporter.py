"""
Enhanced reporters with RunReportReporter for per-test directory organization.

Integrates with RunReportManager to organize outputs by test ID.
"""

from __future__ import annotations
import asyncio
import json
import logging
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from stepper.engine.interfaces import ReporterStrategy, StepResult
from stepper.engine.reporter import run_lock
from stepper.engine.reporter.redact import masked, redact_output, redact_text
from stepper.engine.reporter.run_report_manager import RunReportManager

logger = logging.getLogger(__name__)

_RUN_TAG = re.compile(r"[0-9a-f]{32}")


def step_row(num: int, r: StepResult) -> dict:
    """One step as results.json and progress.jsonl both record it."""
    return {
        "num": num,
        "description": r.step.description or r.step.action,
        "action": r.step.action,
        "status": r.status,
        # Which domain's session ran it. Omitted for a single-domain
        # run, where every row would carry the same value.
        **({"domain": r.domain} if r.domain else {}),
        "confidence": round(r.confidence, 3),
        "duration_ms": r.duration_ms,
        "screenshots": [Path(s).name for s in r.screenshots] if r.screenshots else (
            [Path(r.screenshot).name] if r.screenshot else []
        ),
        "error": r.error if r.status != "skipped" else "",
        "skip_reason": r.skip_reason if r.status == "skipped" else "",
        "output": r.output or None,
        **({"heal_attempts": r.heal_attempts} if r.heal_attempts > 0 else {}),
        **({"healed_element": _healed(r.healed_element)} if r.healed_element else {}),
    }


def _healed(he: dict) -> dict:
    """The selector the step named and the one that worked, without the bookkeeping."""
    return {k: he[k] for k in ("original", "healed", "tier") if he.get(k) not in (None, "")}


def step_snapshot(step) -> dict:
    """
    One planned step as JSON: the fields it sets, in StepConfig order.

    Fields left at their default are dropped, so the snapshot reads like the
    flow file it came from, with variables filled in and includes expanded.
    """
    import dataclasses

    out = {}
    for f in dataclasses.fields(step):
        v = getattr(step, f.name)
        if f.default is not dataclasses.MISSING:
            default = f.default
        elif f.default_factory is not dataclasses.MISSING:
            default = f.default_factory()
        else:
            out[f.name] = v
            continue
        if v != default:
            out[f.name] = v
    return out


class RunReportReporter(ReporterStrategy):
    """
    Organizes test reports in per-test directories using RunReportManager.
    
    Creates structure:
    reports/
    └── test-{ID}/
        ├── metadata.json
        ├── summary.json
        ├── results.json
        ├── performance.json
        ├── finished.json     (last, once the sessions are closed)
        ├── screenshots/
        ├── logs/
        └── attachments/
    """

    def __init__(
        self,
        reports_base: str = "reports",
        test_name: str = "unnamed_test",
        run_num: int = 1,
        browser: str = "chromium",
        headless: bool = True,
    ):
        self.manager = RunReportManager(reports_base=reports_base)
        self.test_name = test_name
        self.run_num = run_num
        self._browser = browser
        self._headless = headless
        #: The run's settings as they took effect (show, viewport, heal, ...),
        #: set by the pipeline; written to metadata.json as `run_options`.
        self.run_options: dict[str, Any] | None = None
        #: Which `--viewports` command made this run, at which size and data row, so
        #: `compare` finds a run's other sizes. None for a run on its own.
        self.size_run: dict[str, Any] | None = None
        #: The repo the project checks and its commit when the run started; None when
        #: the project does not say which repo that is.
        self.checked_repo: dict[str, Any] | None = None

        self._results: list[StepResult] = []
        self._suite_name = ""
        self._start_time: datetime | None = None
        self._metadata: dict[str, Any] = {}
        self._step_num = 0
        self._lock = None
        self._problem: str | None = None
        self._finished = False

    def open(self):
        """
        Create this run's report directory now, before the suite starts.

        The run has to know the directory while it is still being prepared:
        the actions are built with a screenshots folder, and run.log is opened
        before the first step. Both used to be decided while the directory did
        not exist yet, so every screenshot went to the site's artifacts folder
        and run.log was never written — the report held neither.

        Raises when the caller's tag cannot be saved: the caller would never find
        this run and would say it did not start, so no step may run.
        """
        if self.manager.current_test_dir is None:
            self.manager.create_test_report_dir(
                test_name=self.test_name, run_num=self.run_num)
            try:
                self._lock = run_lock.hold(self.manager.current_test_dir / "run.lock")
            except OSError as exc:
                logger.warning("could not lock the run folder: %s", exc)
            tag = os.environ.get("STEPPER_RUN_TAG", "")
            if _RUN_TAG.fullmatch(tag):
                try:
                    (self.manager.current_test_dir / "launch.json").write_text(
                        json.dumps({"tag": tag}), encoding="utf-8")
                except OSError as exc:
                    raise RuntimeError(
                        "the run was stopped before its first step: its tag could not "
                        f"be saved in launch.json ({exc})") from exc
        return self.manager.current_test_dir

    def save_flow(self, name: str, steps) -> None:
        """
        Write the flow as this run will run it to flow.json, secrets masked.

        The file on disk is not enough to explain a run afterwards: `--vars`
        and `{{variables}}` were filled in, `include` steps were expanded (so
        step N of the run need not be steps[N-1] of the file), and the file may
        have changed or gone since. A failure here is logged, never raised: a
        run is not refused for want of its own record.
        """
        run_dir = self.manager.current_test_dir
        if run_dir is None:
            return
        try:
            snapshots = [s if isinstance(s, dict) else step_snapshot(s) for s in steps]
            data = redact_output(masked({"name": name, "steps": snapshots}))
            (run_dir / "flow.json").write_text(
                json.dumps(data, indent=2, ensure_ascii=False, default=lambda item: redact_text(str(item))) + "\n",
                encoding="utf-8")
        except (OSError, TypeError, ValueError) as exc:
            logger.warning("could not write flow.json: %s", exc)

    def note_problem(self, exc: BaseException) -> None:
        """Keep what went wrong outside the steps, secrets hidden. The first one wins."""
        if self._problem is None:
            text = " ".join(redact_text(str(exc), data=True).split())
            if isinstance(exc, asyncio.CancelledError):     # a stop, not something that broke
                self._problem = text[:500] or "the run was stopped"
                return
            self._problem = f"{type(exc).__name__}: {text}"[:500] if text else type(exc).__name__

    def finish(self) -> None:
        """
        Write finished.json, the last file of a run, once its sessions are closed.

        Its absence is what tells a reader that the run was cut off. A failure here
        is therefore logged, not raised: without the file the run reads `incomplete`.
        """
        run_dir = self.manager.current_test_dir
        if run_dir is None or self._finished:
            return
        self._finished = True
        try:
            (run_dir / "finished.json").write_text(
                json.dumps({"finished_at": datetime.now().isoformat(),
                            "problem": self._problem}), encoding="utf-8")
        except OSError as exc:
            logger.error("could not write finished.json; this run will read as incomplete: %s", exc)

    def release(self) -> None:
        """Free the run folder's lock. Safe to call twice."""
        run_lock.release(self._lock)
        self._lock = None

    def discard(self) -> None:
        """Remove a directory open() made for a run that never started."""
        self.release()
        test_dir = self.manager.current_test_dir
        if test_dir is None or self._start_time is not None:
            return
        ours = (test_dir / "launch.json", test_dir / "run.lock")
        if all(p in ours and not p.is_symlink()
               for p in test_dir.rglob("*") if p.is_file() or p.is_symlink()):
            import shutil
            shutil.rmtree(test_dir, ignore_errors=True)
            self.manager.current_test_dir = None
            self.manager.current_test_id = None

    def start_suite(self, name: str):
        """Initialize test report directory."""
        # A directory open() made for this run is used; a second suite on the
        # same reporter gets a directory of its own, as it always did.
        reuse = self._start_time is None and self.manager.current_test_dir is not None
        self._suite_name = name
        self._results.clear()
        self._start_time = datetime.now()
        self._step_num = 0

        test_dir = self.manager.current_test_dir if reuse else \
            self.manager.create_test_report_dir(test_name=self.test_name, run_num=self.run_num)
        
        logger.info(f"Started test suite: {name} → {test_dir}")
        return test_dir

    def record_step(self, result: StepResult):
        """Record step result. Screenshots are already written directly to the
        run's reports/screenshots/ directory by the action — no copy needed."""
        self._results.append(result)
        self._step_num += 1
        logger.info(
            f"Recorded step {self._step_num}: "
            f"{result.step.action} → {result.status}"
        )
        run_dir = self.manager.current_test_dir
        if run_dir is None:
            return
        try:
            with open(run_dir / "progress.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps(redact_output(step_row(self._step_num, result)), default=lambda item: redact_text(str(item))) + "\n")
                fh.flush()
        except (OSError, TypeError, ValueError) as exc:
            logger.warning("could not write progress.jsonl: %s", exc)

    def finish_suite(self) -> str:
        """Finalize test report with all outputs."""
        if not self._start_time:
            return "No suite started"

        end_time = datetime.now()
        total_duration_ms = int((end_time - self._start_time).total_seconds() * 1000)

        suite_stem = Path(self._suite_name).stem if self._suite_name else self._suite_name
        self.manager.save_metadata({
            "test_name": self._test_name,
            "suite_name": suite_stem,
            "browser": self._browser,
            "headless": self._headless,
            "total_duration_ms": total_duration_ms,
            "step_count": len(self._results),
            **({"run_options": self.run_options} if self.run_options else {}),
            **({"size_run": self.size_run} if self.size_run else {}),
            **({"checked_repo": self.checked_repo} if self.checked_repo else {}),
        })

        passed  = sum(1 for r in self._results if r.status == "passed")
        failed  = sum(1 for r in self._results if r.status == "failed")
        skipped = sum(1 for r in self._results if r.status == "skipped")

        summary = {
            "suite": suite_stem,
            "started_at": self._start_time.isoformat(),
            "total_steps": len(self._results),
            "passed": passed,
            "failed": failed,
            "skipped": skipped,
            "total_duration_ms": total_duration_ms,
            "success_rate": passed / (passed + failed) if (passed + failed) > 0 else 1.0,
            # Tells readers that finished.json must exist; older reports have neither.
            "needs_finished": True,
        }
        self.manager.save_summary(summary)

        step_results = [step_row(i + 1, r) for i, r in enumerate(self._results)]
        self.manager.save_step_results(step_results)

        active_step_count = len(self._results) - skipped
        performance = {
            "total_duration_ms": total_duration_ms,
            "avg_step_duration_ms": total_duration_ms / active_step_count if active_step_count else 0,
            "steps": [
                {
                    "num": i + 1,
                    "name": r.step.description or r.step.action,
                    "duration_ms": r.duration_ms,
                }
                for i, r in enumerate(self._results)
            ],
        }
        self.manager.save_performance_metrics(performance)

        self.manager.generate_cross_test_summary()

        test_dir = self.manager.current_test_dir
        result_msg = f"{passed}/{len(self._results)} passed"
        logger.info(f"Test suite completed: {result_msg} → {test_dir}")

        return f"Report saved to: {test_dir}"

    @property
    def _test_name(self) -> str:
        return self.test_name
