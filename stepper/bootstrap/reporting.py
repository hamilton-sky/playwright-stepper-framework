from __future__ import annotations
import logging
import shutil
import subprocess  # nosec B404 - runs the allure CLI with an argv list, no shell
from pathlib import Path

from stepper.bootstrap.project import reports_dir

logger = logging.getLogger(__name__)


def build_reporters(run_label: str, cfg_browser: str, headless: bool, stepper_root: Path,
                    allure: bool = True):
    from stepper.engine.reporter.reporters import CompositeReporter, ConsoleReporter, AllureReporter
    from stepper.engine.reporter.run_report_reporter import RunReportReporter
    test_reporter = RunReportReporter(
        reports_base=str(reports_dir(stepper_root)),
        test_name=run_label,
        browser=cfg_browser,
        # Was `not headless`, so every report's metadata.json said the opposite.
        headless=headless,
    )
    reporters = [
        ConsoleReporter(),
        test_reporter,
    ]
    if allure:
        reporters.append(AllureReporter(str(reports_dir(stepper_root) / "allure-results")))
    return CompositeReporter(reporters), test_reporter


def serve_allure(stepper_root: Path) -> None:
    allure_dir = str(reports_dir(stepper_root) / "allure-results")
    # Resolve the executable once, so a missing allure is a clear message rather
    # than a FileNotFoundError after the run has already finished and reported.
    allure = shutil.which("allure")
    if allure is None:
        logger.error("--allure-serve: the allure command is not on PATH; "
                     "results are in %s", allure_dir)
        return
    logger.info(f"Launching: allure serve {allure_dir}")
    subprocess.run([allure, "serve", allure_dir])  # nosec B603 - fixed argv, resolved executable, our own folder
