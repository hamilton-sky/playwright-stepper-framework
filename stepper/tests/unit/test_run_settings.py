"""Run settings: the store, the merge, the run flags they turn into, the screenshot
policy, the run queue, the schedules and the UI's Settings page and Run settings
dialog. No browser: the UI is a TestClient, the queue a fake, runs never start."""
import asyncio
import json
import secrets
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from stepper import agent_api
from stepper import run_settings as rs
from stepper.bootstrap import project
from stepper.domains.web.hooks import ScreenshotHook, default_web_hooks
from stepper.engine.interfaces import StepConfig, StepResult
from stepper.ui import settings_view as sv
from stepper.ui.app import create_app
from stepper.ui.runs import RunQueue

PORT = 8765
ORIGIN = f"http://127.0.0.1:{PORT}"


@pytest.fixture
def home(tmp_path, monkeypatch):
    folder = (tmp_path / "proj").resolve()
    project.init_project(folder)
    monkeypatch.setenv("STEPPER_HOME", str(folder))
    return folder


def write(home, doc):
    (home / rs.FILE_NAME).write_text(json.dumps(doc))


# ── the store ────────────────────────────────────────────────────────────────

def test_no_file_is_the_built_in_defaults(home):
    options, sources = rs.resolve("db_smoke")
    assert options == {**rs.DEFAULTS, "variables": {}}
    assert all(v == "default" for k, v in sources.items() if k != "variables")
    assert sources["variables"] == {}
    assert not (home / rs.FILE_NAME).exists()


def test_the_later_layer_wins_key_by_key(home):
    write(home, {"global": {"viewport": "390x844@mobile", "heal": 1,
                            "variables": {"a": "g", "b": "g"}},
                 "flows": {"db_smoke": {"heal": 2, "variables": {"b": "f"}}}})
    options, sources = rs.resolve("db_smoke", {"screenshots": "failures",
                                               "variables": {"c": "r"}})
    assert options["viewport"] == "390x844@mobile" and sources["viewport"] == "global"
    assert options["heal"] == 2 and sources["heal"] == "flow"
    assert options["screenshots"] == "failures" and sources["screenshots"] == "run"
    assert options["show"] is False and sources["show"] == "default"
    assert options["variables"] == {"a": "g", "b": "f", "c": "r"}
    assert sources["variables"] == {"a": "global", "b": "flow", "c": "run"}
    # another flow sees only global
    assert rs.resolve("noop_smoke")[0]["heal"] == 1


@pytest.mark.parametrize("doc, word", [
    ({"global": {"heal": 9}}, "heal"),
    ({"global": {"show": "yes"}}, "show"),
    ({"global": {"viewport": "390x"}}, "viewport"),
    ({"global": {"screenshots": "some"}}, "screenshots"),
    ({"global": {"slow_mo_ms": 99999}}, "slow_mo_ms"),
    ({"global": {"colour": "red"}}, "colour"),
    ({"flows": {"Bad Name": {}}}, "Bad Name"),
    ({"global": {"variables": {"1x": "a"}}}, "1x"),
    ({"other": 1}, "other"),
])
def test_an_invalid_file_is_refused_naming_the_problem(home, doc, word):
    write(home, doc)
    with pytest.raises(rs.RunSettingsError) as err:
        rs.load()
    assert word in str(err.value)


@pytest.mark.parametrize("key, maximum, error, empty_error", [
    ("heal", 3, "heal must be a whole number from 0 to 3",
     "heal must be a whole number from 0 to 3"),
    ("slow_mo_ms", 5000, "slow_mo_ms must be a whole number from 0 to 5000, or empty",
     None),
])
def test_numeric_settings_keep_their_bounds_and_errors(key, maximum, error, empty_error):
    assert rs.check_value(key, 0) is None
    assert rs.check_value(key, maximum) is None
    assert rs.check_value(key, None) == empty_error
    for value in (False, True, 1.0, 1.5, "1", -1, maximum + 1):
        assert rs.check_value(key, value) == error, repr(value)


def test_bad_json_is_refused_not_ignored(home):
    (home / rs.FILE_NAME).write_text("{nope")
    with pytest.raises(rs.RunSettingsError, match="not valid JSON"):
        rs.resolve("db_smoke")


def test_save_flow_keeps_only_what_differs_from_global(home):
    rs.save_global({**rs.DEFAULTS, "heal": 1})
    options, _ = rs.resolve("db_smoke", {"heal": 1, "screenshots": "failures"})
    rs.save_flow("db_smoke", options)
    doc = json.loads((home / rs.FILE_NAME).read_text())
    assert doc["global"] == {"heal": 1}
    assert doc["flows"] == {"db_smoke": {"screenshots": "failures"}}
    # choosing the global value again empties the override, which then goes
    rs.save_flow("db_smoke", {**options, "screenshots": "every"})
    assert json.loads((home / rs.FILE_NAME).read_text())["flows"] == {}


def test_clear_and_reset(home):
    rs.save_flow("db_smoke", {"heal": 2})
    rs.clear_flow("db_smoke")
    assert rs.load()["flows"] == {}
    (home / rs.FILE_NAME).write_text("{broken")
    rs.reset()
    assert rs.load() == {"version": 1, "global": {}, "flows": {}}


def test_edits_from_two_threads_both_land(home):
    def save(name):
        rs.save_flow(name, {"heal": 2})
    threads = [threading.Thread(target=save, args=(f"flow_{i}",)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(rs.load()["flows"]) == 6


def test_a_bad_change_writes_nothing(home):
    rs.save_flow("db_smoke", {"heal": 2})
    before = (home / rs.FILE_NAME).read_text()
    with pytest.raises(rs.RunSettingsError):
        rs.save_flow("db_smoke", {"heal": 7})
    assert (home / rs.FILE_NAME).read_text() == before


def test_run_kwargs_are_what_start_run_takes(home):
    import inspect
    kwargs = rs.run_kwargs(rs.resolve("db_smoke")[0])
    accepted = inspect.signature(agent_api.start_run).parameters
    assert set(kwargs) <= set(accepted)
    assert set(kwargs) <= set(inspect.signature(agent_api.run_flow).parameters)


# ── the child's argv ─────────────────────────────────────────────────────────

def test_run_command_passes_the_new_flags(home):
    parts, err = agent_api._run_command(
        "db_smoke", agent_api._STEPPER_ROOT, variables=None, heal=0, viewport=None, show=False,
        heal_cache=True, env=None, video=True, slow_mo_ms=250, screenshots="failures")
    assert err is None
    cmd = parts[0]
    assert "--video" in cmd
    assert cmd[cmd.index("--slow-mo") + 1] == "250"
    assert cmd[cmd.index("--screenshots") + 1] == "failures"


def test_run_command_leaves_defaults_off_the_argv(home):
    parts, _ = agent_api._run_command(
        "db_smoke", agent_api._STEPPER_ROOT, variables=None, heal=0, viewport=None, show=False,
        heal_cache=True, env=None)
    assert not {"--video", "--slow-mo", "--screenshots"} & set(parts[0])


@pytest.mark.parametrize("kw", [{"slow_mo_ms": -1}, {"screenshots": "sometimes"}])
def test_run_command_refuses_bad_values(home, kw):
    _, err = agent_api._run_command(
        "db_smoke", agent_api._STEPPER_ROOT, variables=None, heal=0, viewport=None, show=False,
        heal_cache=True, env=None, **kw)
    assert err and "error" in err


def test_cli_passes_screenshots_and_slow_mo_into_the_pipeline(tmp_path):
    from stepper import cli
    from stepper.bootstrap import pipeline as real
    got = {}

    async def fake_run(**kw):
        got.update(kw)
        return []
    wf = tmp_path / "wf.json"
    wf.write_text('{"steps": []}')
    stub = SimpleNamespace(load_env=lambda: None, _stepper_root=tmp_path,
                           RunConfig=real.RunConfig, run=fake_run)
    args = cli.build_parser().parse_args(["run", str(wf), "--screenshots", "failures",
                                          "--slow-mo", "120"])
    assert cli.cmd_run(args, stub) == 0
    assert got["screenshots"] == "failures" and got["slow_mo_ms"] == 120


def test_cli_refuses_a_slow_mo_out_of_range():
    from stepper import cli
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["run", "x", "--slow-mo", "99999"])


# ── the screenshot policy ────────────────────────────────────────────────────

class _Page:
    def __init__(self):
        self.shots = []

    async def screenshot(self, path, full_page=False):
        Path(path).write_bytes(b"png")
        self.shots.append(path)


def _after(policy, status, tmp_path, step_kw=None):
    page = _Page()
    hook = ScreenshotHook(tmp_path, policy)
    step = StepConfig(action="click", description="d", **(step_kw or {}))
    result = StepResult(step=step, status=status)
    asyncio.run(hook.after(page, step, result, 0))
    return page.shots, result


@pytest.mark.parametrize("status", ["passed", "failed", "healed", "skipped"])
def test_every_step_policy_shoots_every_step(tmp_path, status):
    shots, result = _after("every", status, tmp_path)
    assert len(shots) == 1 and result.screenshot


@pytest.mark.parametrize("status, kept", [("passed", False), ("skipped", False),
                                          ("failed", True), ("healed", True)])
def test_failures_policy_keeps_failed_and_healed_only(tmp_path, status, kept):
    shots, result = _after("failures", status, tmp_path)
    assert bool(shots) is kept and bool(result.screenshot) is kept


def test_a_screenshot_the_action_took_is_kept_under_failures(tmp_path):
    page = _Page()
    step = StepConfig(action="screenshot", description="d")
    result = StepResult(step=step, status="passed", screenshot="/x/cart.png")
    asyncio.run(ScreenshotHook(tmp_path, "failures").after(page, step, result, 0))
    assert result.screenshot == "/x/cart.png" and not page.shots


def test_an_unknown_policy_is_refused(tmp_path):
    with pytest.raises(ValueError):
        ScreenshotHook(tmp_path, "sometimes")


def test_the_web_hooks_take_the_policy(tmp_path):
    hooks = default_web_hooks(tmp_path, screenshots="failures")
    assert any(isinstance(h, ScreenshotHook) and h._policy == "failures" for h in hooks)


def test_the_pipeline_passes_the_policy_only_when_it_is_not_the_default(monkeypatch):
    from stepper.bootstrap import pipeline
    calls = []

    def old_style(screenshots_dir):        # a domain registered before the option existed
        calls.append(("old", screenshots_dir))
        return []

    monkeypatch.setattr(pipeline, "get_domain", lambda name: SimpleNamespace(hooks=old_style))
    assert pipeline._domain_hooks("x", "/d", "every") == []
    assert calls == [("old", "/d")]
    with pytest.raises(TypeError):
        pipeline._domain_hooks("x", "/d", "failures")


# ── the run queue ────────────────────────────────────────────────────────────

class _Proc:
    def poll(self):
        return None


def test_the_queue_starts_each_flow_with_its_options():
    started = []

    def start(flow, stepper_root=None, **kw):
        started.append((flow, kw))
        return {"started": True, "tag": "t", "process": _Proc(), "output_path": None}

    q = RunQueue(start=start, find=lambda *a, **k: None)
    q.submit(["db_smoke", "noop_smoke"], {"db_smoke": {"heal": 2, "screenshots": "failures"}})
    q.tick()
    assert started == [("db_smoke", {"heal": 2, "screenshots": "failures"}), ("noop_smoke", {})]


# ── schedules ────────────────────────────────────────────────────────────────

def test_a_schedule_uses_the_settings_but_never_shows_the_browser(home, monkeypatch):
    from stepper.schedules import fire
    rs.save_global({**rs.DEFAULTS, "show": True, "viewport": "390x844@mobile"})
    got = {}

    def fake_run_flow(flow, **kw):
        got.update(kw)
        return {"ran": True, "run_id": "r", "status": "passed", "exit_code": 0}
    monkeypatch.setattr(agent_api, "run_flow", fake_run_flow)
    row = fire._run_one("db_smoke", agent_api._STEPPER_ROOT)
    assert row["status"] == "passed"
    assert got["show"] is False and got["viewport"] == "390x844@mobile"


def test_a_schedule_with_broken_settings_fails_naming_them(home, monkeypatch):
    from stepper.schedules import fire
    (home / rs.FILE_NAME).write_text("{broken")
    monkeypatch.setattr(agent_api, "run_flow", lambda *a, **k: pytest.fail("must not run"))
    row = fire._run_one("db_smoke", agent_api._STEPPER_ROOT)
    assert row["status"] == "failed" and "run settings" in row["error"]


# ── the UI ───────────────────────────────────────────────────────────────────

class FakeQueue:
    def __init__(self):
        self.submitted = []

    def submit(self, names, options=None, sizes=()):
        self.submitted.append((list(names), options))
        return []

    def snapshot(self):
        return []

    def live_snapshot(self):
        return []

    def active(self):
        return False

    def tick(self):
        pass

    def shutdown(self):
        pass


@pytest.fixture
def queue():
    return FakeQueue()


@pytest.fixture
def ui(home, queue):
    secret = secrets.token_urlsafe(32)
    c = TestClient(create_app(port=PORT, token=secret, queue=queue), base_url=ORIGIN,
                   follow_redirects=False)
    c.cookies.set("stepper_ui", secret)
    return c


def post(client, path, data):
    return client.post(path, data=data, headers={"Origin": ORIGIN})


@pytest.mark.parametrize("mode, fields, expected", [
    ("run", {}, {}),
    ("run", {"viewport": "", "viewport_custom": " "}, {}),
    ("run", {"viewport": "default"}, {"viewport": ""}),
    ("run", {"viewport": "1440x900", "viewport_custom": ""}, {"viewport": "1440x900"}),
    ("run", {"viewport": "1440x900", "viewport_custom": " 1024x700 "},
     {"viewport": "1024x700"}),
    ("global", {"viewport": "", "viewport_custom": ""}, {"viewport": ""}),
])
def test_viewport_form_selection(mode, fields, expected):
    if mode == "global":
        fields = {"show": "0", "heal": "0", "heal_cache": "1", "video": "0",
                  "screenshots": "every", **fields}
    parsed = sv.parse(list(fields.items()), mode)
    assert {key: value for key, value in parsed.items() if key == "viewport"} == expected


def test_plain_run_uses_global_and_flow_settings(ui, queue):
    rs.save_global({**rs.DEFAULTS, "viewport": "390x844@mobile"})
    rs.save_flow("db_smoke", {"heal": 2})
    r = post(ui, "/runs", {"flow": "db_smoke"})
    assert r.status_code == 303 and r.headers["location"] == "/live"
    names, options = queue.submitted[0]
    assert options["db_smoke"]["viewport"] == "390x844@mobile"
    assert options["db_smoke"]["heal"] == 2


def test_dialog_fields_apply_to_this_run_only(ui, queue, home):
    r = post(ui, "/runs", {"flow": ["db_smoke", "noop_smoke"], "action": "run",
                           "show": "1", "screenshots": "failures", "heal": "",
                           "variables": '{"q": "Dune"}'})
    assert r.status_code == 303
    _, options = queue.submitted[0]
    for name in ("db_smoke", "noop_smoke"):
        assert options[name]["show"] is True and options[name]["screenshots"] == "failures"
        assert options[name]["heal"] == 0 and options[name]["variables"] == {"q": "Dune"}
    assert not (home / rs.FILE_NAME).exists()


def test_save_as_flow_defaults_saves_and_does_not_run(ui, queue):
    r = post(ui, "/runs", {"flow": "db_smoke", "action": "save", "screenshots": "failures"})
    assert r.status_code == 303 and "saved=1" in r.headers["location"]
    assert queue.submitted == []
    assert rs.load()["flows"] == {"db_smoke": {"screenshots": "failures"}}


def test_save_for_several_flows_is_refused(ui, queue):
    r = post(ui, "/runs", {"flow": ["db_smoke", "noop_smoke"], "action": "save"})
    assert r.status_code == 400


@pytest.mark.parametrize("field, value, word", [
    ("viewport_custom", "390x", "viewport"), ("variables", "{nope", "Variables"),
    ("heal", "7", "heal"), ("slow_mo_ms", "fast", "Slow motion")])
def test_bad_dialog_values_reshow_the_form_with_the_reason(ui, queue, field, value, word):
    r = post(ui, "/runs", {"flow": "db_smoke", field: value})
    assert r.status_code == 400 and word in r.text and 'id="rs-form"' in r.text
    assert queue.submitted == []


def test_broken_settings_refuse_runs_with_a_409(ui, queue, home):
    (home / rs.FILE_NAME).write_text("{broken")
    r = post(ui, "/runs", {"flow": "db_smoke"})
    assert r.status_code == 409 and "Settings" in r.text
    assert queue.submitted == []
    assert "not valid JSON" in ui.get("/flows").text
    assert "Reset to defaults" in ui.get("/settings").text


def test_run_settings_page_shows_values_and_their_sources(ui):
    rs.save_global({**rs.DEFAULTS, "viewport": "390x844@mobile"})
    rs.save_flow("db_smoke", {"heal": 2})
    text = ui.get("/run-settings?flow=db_smoke").text
    assert 'id="rs-form"' in text and 'action="/runs"' in text
    assert "Keep: Phone 390×844" in text and "Keep: 2 attempts" in text
    assert "badge--global" in text and "badge--flow" in text
    assert "Save as this flow&#39;s defaults" in text or "Save as this flow's defaults" in text


def test_run_settings_for_flows_that_differ_says_per_flow(ui):
    rs.save_flow("db_smoke", {"heal": 2})
    text = ui.get("/run-settings?flow=db_smoke&flow=noop_smoke").text
    assert "Per flow" in text and "Run 2 flows" in text
    assert "Save as this flow" not in text


def test_run_settings_refuses_a_bad_flow_name(ui):
    assert ui.get("/run-settings?flow=../etc").status_code == 400
    assert ui.get("/run-settings").status_code == 400


def test_settings_page_saves_global_defaults(ui, home):
    r = post(ui, "/settings", {"show": "0", "viewport": "default",
                               "viewport_custom": "1024x700", "heal": "1", "heal_cache": "1",
                               "screenshots": "failures", "video": "0", "slow_mo_ms": "",
                               "variables": ""})
    assert r.status_code == 303
    assert rs.load()["global"] == {"viewport": "1024x700", "heal": 1, "screenshots": "failures"}
    text = ui.get("/settings?saved=1").text
    assert "Global defaults saved." in text and "1024x700" in text


def test_settings_page_lists_overrides_and_clears_one(ui):
    rs.save_flow("db_smoke", {"heal": 2})
    text = ui.get("/settings").text
    assert 'id="ovr-db_smoke"' in text and "Healing: 2 attempts" in text
    assert "2 setting" not in text
    assert "1 setting" in ui.get("/flows").text
    r = post(ui, "/settings/flows/db_smoke/delete", {})
    assert r.status_code == 303 and rs.load()["flows"] == {}


def test_settings_posts_need_the_origin(ui):
    r = ui.post("/settings", data={"heal": "1"})
    assert r.status_code == 403


def test_the_dialog_script_is_a_file_and_the_nav_links_settings(ui):
    text = ui.get("/flows").text
    assert '<script src="/static/run_settings.js"' in text
    assert 'href="/settings"' in text and 'id="rs-dialog"' in text
    assert ui.get("/static/run_settings.js").status_code == 200


def test_options_line_reads_run_options():
    assert sv.options_line({"show": True, "viewport": "390x844@mobile", "heal": 2,
                            "heal_cache": False, "screenshots": "failures"}) == \
        "browser shown · 390x844@mobile · heal 2, no cache · screenshots on failures only"
    assert sv.options_line({"show": False, "screenshots": "every"}) == ""
    assert sv.options_line(None) == ""


def test_deleting_a_flow_drops_its_settings(home):
    folder = home / "domains" / "noop" / "workflows"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "my_flow.json").write_text(json.dumps(
        {"name": "my_flow", "steps": [{"action": "noop_echo", "description": "x",
                                       "extra": {"text": "hi"}}]}))
    rs.save_flow("my_flow", {"heal": 2})
    got = agent_api.delete_flow("my_flow")
    assert got.get("deleted"), got
    assert "my_flow" not in rs.load()["flows"]


def test_slow_mo_flag_overrides_the_site_setting():
    from stepper.domains.web.session import _slow_mo
    site = SimpleNamespace(slow_mo=300)
    assert _slow_mo(SimpleNamespace(slow_mo_ms=None), site) == 300
    assert _slow_mo(SimpleNamespace(slow_mo_ms=0), site) == 0
    assert _slow_mo(SimpleNamespace(slow_mo_ms=50), site) == 50


# ── phone, tablet and desktop in one click ───────────────────────────────────

def test_the_three_sizes_are_offered_for_a_run_and_not_as_a_saved_setting(ui):
    assert 'value="every-size"' in ui.get("/run-settings?flow=db_smoke").text
    assert 'value="every-size"' not in ui.get("/settings").text


def test_the_three_sizes_queue_each_size(home):
    from stepper.ui.runs import RunQueue

    real = RunQueue()
    secret = secrets.token_urlsafe(32)
    c = TestClient(create_app(port=PORT, token=secret, queue=real), base_url=ORIGIN, follow_redirects=False)
    c.cookies.set("stepper_ui", secret)
    assert post(c, "/runs", {"flow": "sd_smoke_test", "viewport": "every-size"}).status_code == 303
    assert [(j["flow"], j["size"]) for j in real.snapshot()] == [
        ("sd_smoke_test", s) for s in ("phone", "tablet", "desktop")]
    text = c.get("/live").text
    assert "sd_smoke_test &middot; phone" in text and "Remove sd_smoke_test &middot; tablet" in text


@pytest.mark.parametrize("fields, words", [
    ({"flow": "sd_smoke_test", "action": "save"}, "Choose one size to save"),
    ({"flow": ["sd_smoke_test", "db_smoke"]}, "db_smoke opens no browser")])
def test_the_three_sizes_are_refused_where_they_mean_nothing(ui, queue, home, fields, words):
    r = post(ui, "/runs", {**fields, "viewport": "every-size"})
    assert r.status_code == 400 and words in r.text
    assert queue.submitted == [] and not (home / rs.FILE_NAME).exists()


def test_a_custom_size_wins_over_the_three_sizes():
    fields = [("viewport", "every-size"), ("viewport_custom", "1024x768")]
    assert not sv.every_size(fields) and sv.parse(fields, "run") == {"viewport": "1024x768"}
