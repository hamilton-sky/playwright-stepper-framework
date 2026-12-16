import json
import os
import re
import sys
from pathlib import Path

import pytest

from conftest import CHROMIUM, stepper_subprocess

FLOW = "domains/web/workflows/hello_stepper.json"
PAGE = "examples/hello.html"


def make(cli, tmp_path, name="proj"):
    folder = tmp_path / name
    code, out, err = cli("init", str(folder), "--no-browser")
    assert code == 0, (out, err)
    return folder, out


def browser_env():
    path = os.environ.get("BROWSER_EXECUTABLE_PATH") or CHROMIUM
    if not Path(path).exists():
        pytest.skip("no browser binary on this host")
    return {"BROWSER_EXECUTABLE_PATH": path}


# `stepper init <folder>` creates <folder>/domains/web/workflows/hello_stepper.json and
# <folder>/examples/hello.html, and lists both among what it made.
def test_init_creates_the_example_flow_and_page_and_lists_them(cli, tmp_path):
    folder, out = make(cli, tmp_path)
    assert (folder / FLOW).is_file()
    assert (folder / PAGE).is_file()
    assert FLOW in out and PAGE in out


# The flow's variables.page_url is the absolute file:// URL of <folder>/examples/hello.html.
def test_page_url_is_the_file_uri_of_the_example_page(cli, tmp_path):
    folder, _ = make(cli, tmp_path)
    flow = json.loads((folder / FLOW).read_text(encoding="utf-8"))
    assert flow["variables"]["page_url"] == (folder / PAGE).resolve().as_uri()


# A path with spaces or non-ASCII characters: page_url is percent-encoded (Path.as_uri()).
def test_page_url_is_percent_encoded_for_odd_paths(cli, tmp_path):
    folder, _ = make(cli, tmp_path, name="my tests é")
    flow = json.loads((folder / FLOW).read_text(encoding="utf-8"))
    url = flow["variables"]["page_url"]
    assert url == (folder / PAGE).resolve().as_uri()
    assert " " not in url and "%20" in url


# Run from inside the folder (or with STEPPER_HOME=<folder>), `stepper list` shows
# hello_stepper in a `web` group.
def test_list_shows_hello_stepper_in_a_web_group(cli, tmp_path, monkeypatch):
    folder, _ = make(cli, tmp_path)
    monkeypatch.setenv("STEPPER_HOME", str(folder))
    code, out, _ = cli("list")
    assert code == 0
    assert "hello_stepper" in out
    assert re.search(r"(?m)^\W*web\b", out), out
    assert out.index("web") < out.index("hello_stepper")


# `stepper run hello_stepper` exits 0 and every step passes: opens the page, fills the name
# field, clicks the button, asserts the greeting, saves hello.png in screenshots/.
def test_run_hello_stepper_passes_every_step_and_saves_hello_png(cli, tmp_path):
    folder, _ = make(cli, tmp_path)
    assert (folder / FLOW).is_file()
    env = browser_env()
    p = stepper_subprocess(["run", "hello_stepper"], cwd=folder, env_extra=env)
    assert p.returncode == 0, p.stdout[-2000:] + p.stderr[-2000:]
    assert "5/5 passed" in p.stdout
    shots = list((folder / "reports").glob("*/screenshots/hello.png"))
    assert len(shots) == 1


# `stepper validate` reports the flow valid.
def test_validate_reports_the_flow_valid(cli, tmp_path, monkeypatch, capfd):
    from stepper.bootstrap import pipeline
    from stepper.cli import run_cli
    folder, _ = make(cli, tmp_path)
    monkeypatch.setenv("STEPPER_HOME", str(folder))
    capfd.readouterr()
    code = run_cli(pipeline, argv=["validate", "hello_stepper"])
    out, _ = capfd.readouterr()
    assert (folder / FLOW).is_file()
    assert code == 0, out
    assert "hello_stepper" in out


# Init never overwrites a file: a second init makes nothing, and edited files are left alone.
def test_second_init_makes_nothing_and_keeps_edits(cli, tmp_path):
    folder, _ = make(cli, tmp_path)
    flow, page = folder / FLOW, folder / PAGE
    assert flow.is_file() and page.is_file()
    flow.write_text('{"edited": 1}', encoding="utf-8")
    page.write_text("<p>mine</p>", encoding="utf-8")
    code, out, _ = cli("init", str(folder), "--no-browser")
    assert code == 0
    assert "+ " not in out
    assert flow.read_text(encoding="utf-8") == '{"edited": 1}'
    assert page.read_text(encoding="utf-8") == "<p>mine</p>"


# Edge: `stepper init` on an existing project adds files that are missing (the example on a
# 0.1.2 project) and overwrites nothing.
def test_init_on_an_old_project_adds_the_missing_example(cli, tmp_path):
    folder, _ = make(cli, tmp_path)
    assert (folder / FLOW).is_file()
    (folder / FLOW).unlink()
    (folder / PAGE).unlink()
    env_file = folder / ".env"
    env_file.write_text("MINE=1\n", encoding="utf-8")
    code, out, _ = cli("init", str(folder), "--no-browser")
    assert code == 0
    assert (folder / FLOW).is_file() and (folder / PAGE).is_file()
    assert env_file.read_text(encoding="utf-8") == "MINE=1\n"


# The project README that init writes, and init's "Next" lines, name only commands that work
# from the wheel; neither names sd_happy_path or `playwright install`.
def test_readme_and_next_lines_name_only_wheel_commands(cli, tmp_path):
    folder, out = make(cli, tmp_path)
    readme = (folder / "README.md").read_text(encoding="utf-8")
    for text in (readme, out):
        assert "sd_happy_path" not in text
        assert "playwright install" not in text
    assert "stepper run hello_stepper" in readme and "stepper run hello_stepper" in out
    assert "stepper ui" in readme and "stepper ui" in out
    assert "stepper list" in readme
    assert "stepper install-browser" in out


# Edge: a moved project keeps the old page_url; the project README says to edit page_url
# (or delete the two files and re-run `stepper init`).
def test_readme_says_how_to_fix_a_moved_project(cli, tmp_path):
    folder, _ = make(cli, tmp_path)
    readme = (folder / "README.md").read_text(encoding="utf-8")
    assert "page_url" in readme
    assert "stepper init" in readme


# The first `stepper run` with no project (the "Make one here?" prompt) makes the same project,
# example flow included.
def test_the_first_run_prompt_makes_the_same_project(clean_env, monkeypatch, capsys, marker_install):
    marker = marker_install(code=0)
    from stepper import cli as stepper_cli
    from stepper.bootstrap import project
    here = clean_env / "first"
    here.mkdir()
    monkeypatch.chdir(here)
    monkeypatch.setattr("stepper.bootstrap.project.is_source_checkout", lambda: False)

    class Tty:
        def __init__(self, real):
            self._real = real

        def isatty(self):
            return True

        def __getattr__(self, name):
            return getattr(self._real, name)

    monkeypatch.setattr(sys, "stdin", Tty(sys.stdin))
    monkeypatch.setattr(sys, "stdout", Tty(sys.stdout))
    monkeypatch.setattr("builtins.input", lambda *a: "")
    assert stepper_cli._ensure_project(project) is True
    monkeypatch.delenv("STEPPER_HOME", raising=False)
    assert marker.exists()
    assert (here / FLOW).is_file()
    assert (here / PAGE).is_file()
