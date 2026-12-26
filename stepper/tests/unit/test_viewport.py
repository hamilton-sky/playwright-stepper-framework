"""
STEPPER_VIEWPORT / `run --viewport`: the size of the window a run drives.

Every context used to open at a hard-coded 1280x800, so no flow could look at a
phone layout. The value is parsed in one stdlib module (domains/web/viewport.py)
that preflight, the session and the CLI all share, so a malformed value is
refused at plan time instead of surfacing as a default-sized window.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from stepper import cli
from stepper.cli import CommandError, build_parser
from stepper.domains.web.session import WebSession, web_preflight
from stepper.domains.web.viewport import (VIEWPORT_VAR, Viewport, default_viewport,
                                          parse_viewport, parse_viewports,
                                          viewport_from_env, viewport_scope)


@pytest.fixture(autouse=True)
def no_ambient_viewport(monkeypatch):
    monkeypatch.delenv(VIEWPORT_VAR, raising=False)
    monkeypatch.delenv("STEPPER_ELECTRON_CDP_PORT", raising=False)


# ── Parsing ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw, expected", [
    ("390x844", Viewport(390, 844, False)),
    ("390x844@mobile", Viewport(390, 844, True)),
    ("1280X800", Viewport(1280, 800, False)),
    (" 390 x 844 @ mobile ", Viewport(390, 844, True)),
])
def test_a_size_with_an_optional_mobile_suffix_parses(raw, expected):
    assert parse_viewport(raw) == expected


@pytest.mark.parametrize("raw", [
    "", "390", "390x", "x844", "390x844@tablet", "390x844@", "wide", "-390x844",
    "100x844",       # under the floor: a typo, not a phone
    "390x99999",
])
def test_anything_else_is_refused_naming_the_variable(raw):
    with pytest.raises(ValueError, match=VIEWPORT_VAR):
        parse_viewport(raw)


def test_unset_means_the_default_window(monkeypatch):
    assert viewport_from_env() is None
    assert (default_viewport().width, default_viewport().height) == (1280, 800)
    monkeypatch.setenv(VIEWPORT_VAR, "   ")
    assert viewport_from_env() is None


def test_a_phone_is_touch_with_a_device_scale_of_one():
    kw = parse_viewport("390x844@mobile").context_kwargs()
    assert kw == {"viewport": {"width": 390, "height": 844},
                  "is_mobile": True, "has_touch": True, "device_scale_factor": 1}


def test_a_plain_size_sets_only_the_viewport():
    assert parse_viewport("800x600").context_kwargs() == {"viewport": {"width": 800, "height": 600}}


def test_str_round_trips():
    for raw in ("390x844", "390x844@mobile"):
        assert str(parse_viewport(raw)) == raw


# ── The session ───────────────────────────────────────────────────────────────

def _session():
    page = MagicMock()
    context = MagicMock()
    context.new_page = AsyncMock(return_value=page)
    browser = MagicMock()
    browser.new_context = AsyncMock(return_value=context)
    cfg = SimpleNamespace(record_video=False, headless=True)
    settings = SimpleNamespace(storage_state_path=None, browser="chromium", slow_mo=0)
    return WebSession(cfg, settings, shared=browser), browser, page


async def _context_kwargs(monkeypatch):
    # AntiDetection patches the page through Playwright; the double has none.
    monkeypatch.setattr("stepper.domains.web.anti_detection.AntiDetection.apply_page_patches",
                        AsyncMock())
    session, browser, _ = _session()
    await session.open()
    return browser.new_context.call_args.kwargs


async def test_the_default_context_is_1280_by_800(monkeypatch):
    kw = await _context_kwargs(monkeypatch)
    assert kw["viewport"] == {"width": 1280, "height": 800}
    assert "is_mobile" not in kw


async def test_the_environment_sizes_the_context(monkeypatch):
    monkeypatch.setenv(VIEWPORT_VAR, "390x844@mobile")
    kw = await _context_kwargs(monkeypatch)
    assert kw["viewport"] == {"width": 390, "height": 844}
    assert kw["is_mobile"] is True and kw["has_touch"] is True
    assert kw["device_scale_factor"] == 1
    assert "user_agent" in kw        # the anti-detection kwargs are still merged in


async def test_a_malformed_value_does_not_fall_back_to_a_default_window(monkeypatch):
    monkeypatch.setenv(VIEWPORT_VAR, "phone")
    with pytest.raises(ValueError, match=VIEWPORT_VAR):
        await _context_kwargs(monkeypatch)


def test_preflight_refuses_a_malformed_value_before_anything_opens(monkeypatch):
    monkeypatch.setenv(VIEWPORT_VAR, "phone")
    problems = web_preflight(None, SimpleNamespace(browser="chromium"))
    assert len(problems) == 1 and VIEWPORT_VAR in problems[0]


def test_preflight_accepts_a_good_value(monkeypatch):
    monkeypatch.setenv(VIEWPORT_VAR, "390x844@mobile")
    assert not any(VIEWPORT_VAR in p for p in web_preflight(None, SimpleNamespace(browser="chromium")))


# ── The flag ──────────────────────────────────────────────────────────────────

def test_run_has_a_viewport_flag():
    args = build_parser().parse_args(["run", "sd_happy_path", "--viewport", "390x844@mobile"])
    assert args.viewport == "390x844@mobile"
    assert build_parser().parse_args(["run", "sd_happy_path"]).viewport is None


def _pipeline(tmp_path, seen):
    from stepper.bootstrap import pipeline as real_main
    import os

    async def run(**kwargs):
        seen["env"] = os.environ.get(VIEWPORT_VAR)
        return []

    return SimpleNamespace(load_env=lambda: None, _stepper_root=tmp_path,
                           RunConfig=real_main.RunConfig, run=run)


def test_the_flag_reaches_the_session_through_the_environment(tmp_path, monkeypatch):
    wf = tmp_path / "wf.json"
    wf.write_text('{"steps": []}')
    seen: dict = {}
    args = build_parser().parse_args(["run", str(wf), "--viewport", "390x844@mobile"])
    # cmd_run sets the variable for the rest of the process; setenv first so
    # monkeypatch knows to remove it again afterwards.
    monkeypatch.setenv(VIEWPORT_VAR, "placeholder")

    assert cli.cmd_run(args, _pipeline(tmp_path, seen)) == 0
    assert seen["env"] == "390x844@mobile"


def test_a_bad_flag_is_a_command_error_naming_the_flag(tmp_path):
    wf = tmp_path / "wf.json"
    wf.write_text('{"steps": []}')
    seen: dict = {}
    args = build_parser().parse_args(["run", str(wf), "--viewport", "huge"])

    with pytest.raises(CommandError, match="--viewport"):
        cli.cmd_run(args, _pipeline(tmp_path, seen))
    assert seen == {}            # refused before the pipeline ran


# ── --viewports: one flow, several sizes ──────────────────────────────────────

def test_sizes_are_named_or_spelled_out():
    assert [(n, str(v)) for n, v in parse_viewports("Phone, tablet,desktop,1024x600")] == [
        ("phone", "390x844@mobile"), ("tablet", "768x1024@mobile"),
        ("desktop", "1440x900"), ("1024x600", "1024x600")]


@pytest.mark.parametrize("raw", ["", "phone,", "watch", "phone,phone", "phone,390x844@mobile"])
def test_a_bad_size_list_is_refused(raw):
    with pytest.raises(ValueError):
        parse_viewports(raw)


@pytest.mark.parametrize("before", [None, "800x600"])
def test_the_scope_puts_the_variable_back(monkeypatch, before):
    if before:
        monkeypatch.setenv(VIEWPORT_VAR, before)
    with pytest.raises(RuntimeError), viewport_scope(parse_viewport("390x844@mobile")):
        assert str(viewport_from_env()) == "390x844@mobile"
        raise RuntimeError
    assert (str(viewport_from_env()) if before else viewport_from_env()) == before


@pytest.mark.parametrize("flags", [
    ["--viewports", "watch"], ["--viewports", "phone", "--viewport", "390x844"]])
def test_a_bad_viewports_flag_is_a_command_error(tmp_path, flags):
    wf = tmp_path / "wf.json"
    wf.write_text('{"steps": []}')
    with pytest.raises(CommandError, match="--viewports"):
        cli.cmd_run(build_parser().parse_args(["run", str(wf), *flags]), _pipeline(tmp_path, {}))


def test_viewports_does_not_take_a_task(tmp_path):
    args = build_parser().parse_args(["run", "--task", "log in", "--viewports", "phone"])
    with pytest.raises(CommandError, match="workflow"):
        cli.cmd_run(args, _pipeline(tmp_path, {}))


@pytest.fixture
def web_flow(tmp_path, monkeypatch):
    """A web flow whose session is faked: it records the size it was opened at."""
    import os
    from contextlib import asynccontextmanager
    from dataclasses import replace
    from stepper.bootstrap import pipeline
    from stepper.engine.interfaces import StepConfig, StepResult
    monkeypatch.setenv("STEPPER_HOME", str(tmp_path))
    monkeypatch.delenv("STEPPER_ELECTRON_CDP_PORT", raising=False)
    wf = tmp_path / "wf.json"
    wf.write_text('{"steps": [{"action": "navigate", "description": "open {{screen_size}}", "url": "http://x/"}]}')
    seen = []

    @asynccontextmanager
    async def shared(cfg, settings):
        yield None

    async def build(prepared, sessions):
        return prepared

    async def execute(prepared, *, data_row):
        size = os.environ[VIEWPORT_VAR]
        seen.append((size, prepared.steps[0].description))
        status = "failed" if size == "390x844@mobile" else "passed"
        return [StepResult(step=StepConfig(action="navigate"), status=status)], 0.1, None

    web = replace(pipeline.get_domain("web"), shared=shared)
    monkeypatch.setattr(pipeline, "get_domain", lambda name: web)
    monkeypatch.setattr(pipeline, "preflight_domains", lambda *a: {})
    monkeypatch.setattr(pipeline, "build_session_set", lambda prepared, shared=None: MagicMock())
    monkeypatch.setattr(pipeline, "close_run", AsyncMock())
    monkeypatch.setattr(pipeline, "build_pipeline", build)
    monkeypatch.setattr(pipeline, "_execute_pipeline", execute)
    return wf, seen


def test_a_failing_size_does_not_stop_the_others_and_fails_the_command(web_flow, tmp_path, capsys):
    import json
    from stepper.bootstrap import pipeline
    wf, seen = web_flow
    out = tmp_path / "ci.json"
    args = build_parser().parse_args(["run", str(wf), "--viewports", "phone,tablet,desktop",
                                      "--ci", "--ci-output", str(out)])
    assert cli.cmd_run(args, pipeline) == 1
    assert seen == [("390x844@mobile", "open phone"), ("768x1024@mobile", "open tablet"),
                    ("1440x900", "open desktop")]
    err = capsys.readouterr().err
    assert "phone 390x844@mobile" in err and "FAIL  1 of 1 steps failed" in err
    summary = json.loads(out.read_text(encoding="utf-8"))
    assert summary["total_steps"] == 3
    assert [(v["name"], v["failed"]) for v in summary["viewports"]] == [
        ("phone", 1), ("tablet", 0), ("desktop", 0)]
    assert len({v["report_dir"] for v in summary["viewports"]}) == 3
    assert viewport_from_env() is None


def test_runs_started_apart_share_the_group_they_are_given(web_flow, monkeypatch):
    from stepper.bootstrap import pipeline
    wf, _ = web_flow
    marks, real = [], pipeline.prepare_run

    def prepare(cfg, **kwargs):
        marks.append(real(cfg, **kwargs))
        return marks[-1]

    monkeypatch.setattr(pipeline, "prepare_run", prepare)
    monkeypatch.setenv("STEPPER_SIZE_GROUP", "g1")
    for size in ("tablet", "desktop"):
        assert cli.cmd_run(build_parser().parse_args(["run", str(wf), "--viewports", size]), pipeline) == 0
    assert [p.test_reporter.size_run for p in marks] == [
        {"group": "g1", "size": size, "row": 1} for size in ("tablet", "desktop")]


def test_every_data_row_runs_at_every_size(web_flow, tmp_path):
    from stepper.bootstrap import pipeline
    wf, seen = web_flow
    rows = tmp_path / "rows.json"
    rows.write_text('[{"q": 1}, {"q": 2}]')
    args = build_parser().parse_args(["run", str(wf), "--viewports", "tablet,desktop", "--data", str(rows)])
    assert cli.cmd_run(args, pipeline) == 0
    assert [size for size, _ in seen] == ["768x1024@mobile"] * 2 + ["1440x900"] * 2


async def test_a_flow_with_no_browser_or_an_electron_app_is_refused(web_flow, tmp_path, monkeypatch):
    from stepper.bootstrap import pipeline
    from stepper.engine.domain import DomainNotReadyError
    wf, seen = web_flow
    plain = tmp_path / "plain.json"
    plain.write_text('{"steps": [{"action": "noop_set", "description": "d", "extra": {"key": "k", "value": 1}}]}')
    with pytest.raises(DomainNotReadyError, match="opens a browser"):
        await pipeline.run_viewports(pipeline.RunConfig(workflow_path=str(plain)), parse_viewports("phone"))
    monkeypatch.setenv("STEPPER_ELECTRON_CDP_PORT", "9222")
    with pytest.raises(DomainNotReadyError, match="Electron"):
        await pipeline.run_viewports(pipeline.RunConfig(workflow_path=str(wf)), parse_viewports("phone"))
    assert seen == []
