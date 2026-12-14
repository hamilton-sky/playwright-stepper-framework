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
                                          parse_viewport, viewport_from_env)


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
