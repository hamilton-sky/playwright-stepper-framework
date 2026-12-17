"""Regressions for the PyRepnix (bandit) findings fixed for 0.2.0.

docs/static-analysis.md lists every finding, what was fixed and why the rest
are false positives.
"""
from __future__ import annotations

import logging

import pytest

from stepper.bootstrap import reporting


def test_serve_allure_without_allure_on_path_logs_instead_of_crashing(
        tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(reporting.shutil, "which", lambda name: None)
    called = []
    monkeypatch.setattr(reporting.subprocess, "run", lambda *a, **k: called.append(a))
    with caplog.at_level(logging.ERROR, logger=reporting.__name__):
        reporting.serve_allure(tmp_path)
    assert called == []
    assert "allure" in caplog.text and "PATH" in caplog.text


def test_serve_allure_runs_the_resolved_executable(tmp_path, monkeypatch):
    monkeypatch.setattr(reporting.shutil, "which", lambda name: f"/opt/bin/{name}")
    called = []
    monkeypatch.setattr(reporting.subprocess, "run",
                        lambda argv, **k: called.append(argv))
    reporting.serve_allure(tmp_path)
    assert called and called[0][0] == "/opt/bin/allure"
    assert called[0][1] == "serve"


def test_mac_tools_are_called_by_absolute_path(monkeypatch):
    from stepper.domains.mac import session
    seen = []

    class Done:
        returncode, stdout, stderr = 0, "", ""

    monkeypatch.setattr(session.subprocess, "run",
                        lambda argv, **k: (seen.append(argv), Done())[1])
    handle = session.MacHandle()
    handle.run_script('return "x"')
    handle.run_screenshot("/dev/null/x.png")
    assert seen[0][0] == "/usr/bin/osascript"
    assert seen[1][0] == "/usr/sbin/screencapture"


@pytest.mark.asyncio
async def test_captcha_probe_logs_a_selector_that_throws(caplog):
    from stepper.domains.web.anti_detection import AntiDetection

    class Page:
        async def query_selector(self, selector):
            raise RuntimeError("navigating")

    with caplog.at_level(logging.DEBUG):
        assert await AntiDetection.detect_captcha(Page()) is None
    assert "navigating" in caplog.text


@pytest.mark.asyncio
async def test_shadow_agreement_logs_a_getter_that_throws(caplog):
    from stepper.engine.resolvers.shadow_runner import _elements_agree

    class Loc:
        async def inner_text(self):
            raise RuntimeError("detached")

        async def get_attribute(self, name):
            return "same"

    with caplog.at_level(logging.DEBUG):
        assert await _elements_agree(Loc(), Loc()) is True
    assert "detached" in caplog.text
