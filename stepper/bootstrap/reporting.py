from __future__ import annotations
import logging
import subprocess
from pathlib import Path

from stepper.bootstrap.project import reports_dir

logger = logging.getLogger(__name__)


def build_reporters(run_label: str, cfg_browser: str, headless: bool, stepper_root: Path):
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
        AllureReporter(str(reports_dir(stepper_root) / "allure-results")),
    ]
    return CompositeReporter(reporters), test_reporter


def serve_allure(stepper_root: Path) -> None:
    allure_dir = str(reports_dir(stepper_root) / "allure-results")
    logger.info(f"Launching: allure serve {allure_dir}")
    subprocess.run(["allure", "serve", allure_dir])
