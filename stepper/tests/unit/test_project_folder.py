"""
The project folder: where a user's logins, flows, reports, screenshots and own
sites live, so an installed Stepper never writes into its own package.

Before it, an installed copy wrote every run's report, every screenshot, saved
logins and new flows into site-packages, and the only way to add an app was to
edit the installed package.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from stepper import agent_api
from stepper.bootstrap import discovery, project


@pytest.fixture
def home(tmp_path, monkeypatch):
    folder, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv(project.ENV_VAR, str(folder))
    yield folder
    for name in [m for m in sys.modules if m.startswith(project.PROJECT_PACKAGE)]:
        del sys.modules[name]


@pytest.fixture
def no_home(monkeypatch, tmp_path):
    monkeypatch.delenv(project.ENV_VAR, raising=False)
    monkeypatch.chdir(tmp_path)


def _site(home: Path, name: str = "myapp") -> Path:
    site = home / "sites" / name
    (site / "pages").mkdir(parents=True)
    (site / "workflows").mkdir()
    (site / "__init__.py").write_text("")
    (site / "pages" / "__init__.py").write_text("")
    (site / "config.py").write_text("def load_settings():\n    return None\n")
    (site / "pages" / "hello.py").write_text('''
from stepper.engine.glue.base_page_module import PageModule
from stepper.engine.interfaces import ActionStrategy, StepResult


class HelloPage(PageModule):
    action_prefix = "%s"

    class Hello(ActionStrategy):
        """Say hello without a page."""
        action_name = "%s_hello"
        params = ()

        async def _execute(self, page, step, resolver, context, behaviour=None):
            return StepResult(step=step, status="passed")

    @classmethod
    def register(cls, registry) -> None:
        cls.register_actions(registry, cls.Hello())
''' % (name, name))
    (site / "register.py").write_text(
        "def register(registry, screenshots_dir=None):\n"
        "    from .pages.hello import HelloPage\n"
        "    HelloPage.register(registry)\n")
    return site


# ── finding it ────────────────────────────────────────────────────────────────

def test_stepper_home_names_the_project(home):
    assert project.find_project() == home


def test_the_marker_is_found_from_a_folder_inside_it(tmp_path, monkeypatch):
    monkeypatch.delenv(project.ENV_VAR, raising=False)
    folder, _ = project.init_project(tmp_path / "p")
    (folder / "sites" / "deep").mkdir()
    monkeypatch.chdir(folder / "sites" / "deep")
    assert project.find_project() == folder


def test_init_makes_the_folder_and_never_overwrites(tmp_path):
    folder, made = project.init_project(tmp_path / "p")
    assert {"stepper.toml", ".env", ".gitignore", "README.md", "reports/"} <= set(made)
    (folder / ".env").write_text("MINE=1\n")
    _, again = project.init_project(folder)
    assert again == [] and (folder / ".env").read_text() == "MINE=1\n"
    assert ".env" in (folder / ".gitignore").read_text()


# ── where data goes ───────────────────────────────────────────────────────────

def test_with_a_project_reports_and_artifacts_go_there(home):
    assert project.reports_dir() == home / "reports"
    assert project.artifacts_dir("saucedemo", Path("/nowhere")) == home / "artifacts" / "saucedemo"
    assert project.data_root() == home


def test_a_checkout_without_a_project_keeps_todays_layout(no_home):
    assert project.reports_dir() == project.PACKAGE_ROOT / "reports"
    site = project.PACKAGE_ROOT / "sites" / "saucedemo"
    assert project.artifacts_dir("saucedemo", site) == site / "artifacts"


def test_an_installed_copy_without_a_project_refuses_to_write(no_home, monkeypatch):
    monkeypatch.setattr(project, "is_source_checkout", lambda: False)
    with pytest.raises(project.NoProject, match="stepper init"):
        project.reports_dir()
    assert "stepper init" in agent_api.list_runs()["error"]
    assert "stepper init" in agent_api.save_flow(
        {"steps": [{"action": "noop_set", "description": "x", "extra": {"key": "k"}}]},
        "x_flow")["error"]


def test_a_tests_own_root_is_left_alone(home, tmp_path):
    assert project.reports_dir(tmp_path) == tmp_path / "reports"


def test_the_run_settings_place_saved_logins_in_the_project(home):
    from stepper.bootstrap.pipeline import RunConfig
    cfg = RunConfig(workflow_path=str(project.PACKAGE_ROOT / "sites/saucedemo/workflows/x.json"))
    assert cfg.artifact_path("storage_state.json") == \
        home / "artifacts" / "saucedemo" / "storage_state.json"


def test_the_default_database_is_in_the_project(home):
    from stepper.domains.db.config import load_settings
    assert Path(load_settings().db_path) == home / "artifacts" / "stepper.db"


def test_the_projects_env_is_loaded(home, monkeypatch):
    monkeypatch.delenv("STEPPER_TEST_FROM_PROJECT", raising=False)
    (home / ".env").write_text("STEPPER_TEST_FROM_PROJECT=yes\n")
    from stepper.bootstrap.settings import load_env
    load_env()
    import os
    assert os.environ["STEPPER_TEST_FROM_PROJECT"] == "yes"
    monkeypatch.delenv("STEPPER_TEST_FROM_PROJECT")


# ── the user's own code and flows ─────────────────────────────────────────────

def test_a_project_site_is_a_component_that_registers(home):
    _site(home)
    comp = next(c for c in discovery.components(project.PACKAGE_ROOT) if c.name == "myapp")
    assert comp.in_project and comp.has_register
    assert comp.package == "stepper_project.sites.myapp"

    from stepper.engine.actions.factory import ActionRegistry
    from stepper.bootstrap.infra import register_all_sites
    registry = ActionRegistry()
    register_all_sites(registry, project.PACKAGE_ROOT)
    assert "myapp_hello" in registry.names()


def test_a_project_site_finds_its_own_config(home):
    _site(home)
    from stepper.bootstrap.settings import site_config_module
    assert site_config_module("myapp") == "stepper_project.sites.myapp.config"


def test_a_shipped_name_in_the_project_adds_flows_never_code(home):
    _site(home, "noop")
    overlays = [c for c in discovery.components(project.PACKAGE_ROOT)
                if c.name == "noop" and c.in_project]
    assert overlays and not overlays[0].has_register


def test_a_flow_in_the_project_belongs_to_its_component(home):
    path = home / "sites" / "saucedemo" / "workflows" / "mine.json"
    assert discovery.site_of(str(path)) == "saucedemo"


def test_save_flow_writes_into_the_project_not_the_package(home):
    got = agent_api.save_flow({"steps": [{"action": "noop_set", "description": "x",
                                          "extra": {"key": "k", "value": 1}}]}, "my_noop_flow")
    assert got["saved"], got
    assert Path(got["path"]) == home / "domains" / "noop" / "workflows" / "my_noop_flow.json"
    assert "my_noop_flow" in {f["name"] for f in agent_api.list_flows(check_ready=False)["flows"]}


def test_run_flow_runs_in_the_project_and_reports_there(home):
    agent_api.save_flow({"steps": [{"action": "noop_set", "description": "x",
                                    "extra": {"key": "k", "value": 1}}]}, "my_noop_run")
    got = agent_api.run_flow("my_noop_run", timeout_s=120)
    assert got["ran"] and got["status"] == "passed", got
    assert Path(got["report_dir"]).parent == home / "reports"


def test_init_tells_the_user_to_install_the_browser(tmp_path, capsys, monkeypatch):
    from types import SimpleNamespace
    from stepper.bootstrap import browser
    from stepper.cli import run_cli
    monkeypatch.setattr(browser, "install_command",
                        lambda: [sys.executable, "-c", "raise SystemExit(0)"])
    pipeline = SimpleNamespace(load_env=lambda: None, _stepper_root=project.PACKAGE_ROOT)
    assert run_cli(pipeline, argv=["init", str(tmp_path / "p"), "--no-browser"]) == 0
    out = capsys.readouterr().out
    assert "stepper install-browser" in out
    assert "stepper run hello_stepper" in out
    assert "playwright install" not in out
    assert ".env" in out
