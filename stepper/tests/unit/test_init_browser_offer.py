"""`stepper init` offers the browser install, and its help and next steps name hello_stepper.

No test here downloads a browser: each replaces `browser.install_command`.
"""
import sys
from types import SimpleNamespace

import pytest

from stepper import cli
from stepper.bootstrap import browser, project


def _pipeline():
    return SimpleNamespace(load_env=lambda: None, _stepper_root=project.PACKAGE_ROOT)


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.delenv("BROWSER_EXECUTABLE_PATH", raising=False)
    monkeypatch.delenv(project.ENV_VAR, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


@pytest.fixture
def install(monkeypatch, tmp_path):
    """Replace the installer with a command that leaves a marker; returns a setter."""
    marker = tmp_path / "install-ran"

    def use(code=0):
        script = f"import pathlib,sys; pathlib.Path({str(marker)!r}).write_text('x'); sys.exit({code})"
        monkeypatch.setattr(browser, "install_command", lambda: [sys.executable, "-c", script])
        return marker
    return use


@pytest.fixture
def terminal(monkeypatch):
    def go(answers):
        asked = []
        queue = list(answers)
        monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
        monkeypatch.setattr(sys.stdout, "isatty", lambda: True, raising=False)
        monkeypatch.setattr("builtins.input",
                            lambda prompt="": (asked.append(prompt), queue.pop(0))[1])
        return asked
    return go


@pytest.fixture
def no_terminal(monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False, raising=False)

    def no_input(prompt=""):
        raise AssertionError("asked a question off a terminal")
    monkeypatch.setattr("builtins.input", no_input)


def _init(capsys, folder, *flags):
    code = cli.run_cli(_pipeline(), argv=["init", str(folder), *flags])
    out, err = capsys.readouterr()
    return code, out, err


def test_browser_flag_installs(install, no_terminal, capsys, tmp_path):
    marker = install()
    code, out, _ = _init(capsys, tmp_path / "p", "--browser")
    assert code == 0 and marker.exists()
    assert "stepper install-browser" not in out


def test_no_browser_flag_skips_and_names_install_browser(install, terminal, capsys, tmp_path):
    marker = install()
    asked = terminal([])
    code, out, _ = _init(capsys, tmp_path / "p", "--no-browser")
    assert code == 0 and not marker.exists() and asked == []
    assert "stepper install-browser" in out


def test_no_flag_off_a_terminal_installs_nothing(install, no_terminal, capsys, tmp_path):
    marker = install()
    code, out, _ = _init(capsys, tmp_path / "p")
    assert code == 0 and not marker.exists()
    assert "stepper install-browser" in out


@pytest.mark.parametrize("answer,installs", [("", True), ("y", True), ("YES", True),
                                             ("n", False), ("no", False)])
def test_init_at_a_terminal_asks(install, terminal, capsys, tmp_path, answer, installs):
    marker = install()
    asked = terminal([answer])
    code, out, _ = _init(capsys, tmp_path / "p")
    assert code == 0 and asked == ["Install the browser now? [Y/n] "]
    assert marker.exists() is installs
    assert ("stepper install-browser" in out) is (not installs)


@pytest.mark.parametrize("answer,installs", [("", True), ("n", False)])
def test_first_run_prompt_asks_the_same_question(install, terminal, monkeypatch, capsys,
                                                 tmp_path, answer, installs):
    marker = install()
    here = tmp_path / "first"
    here.mkdir()
    monkeypatch.chdir(here)
    monkeypatch.setattr(project, "is_source_checkout", lambda: False)
    asked = terminal(["", answer])
    # _ensure_project sets STEPPER_HOME itself; have monkeypatch own the variable
    # so teardown removes it instead of restoring the project folder it made.
    monkeypatch.setenv(project.ENV_VAR, "")
    assert cli._ensure_project(project) is True
    assert asked[-1] == "Install the browser now? [Y/n] " and len(asked) == 2
    assert marker.exists() is installs


def test_first_run_off_a_terminal_does_not_ask_or_install(install, no_terminal, monkeypatch,
                                                          tmp_path):
    marker = install()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(project, "is_source_checkout", lambda: False)
    assert cli._ensure_project(project) is False
    assert not marker.exists()


def test_a_failing_install_returns_zero_and_says_to_retry(install, no_terminal, capsys, tmp_path):
    marker = install(code=3)
    code, out, err = _init(capsys, tmp_path / "p", "--browser")
    assert code == 0 and marker.exists()
    text = out + err
    assert "install failed" in text.lower() and "stepper install-browser" in text


def test_both_flags_are_a_usage_error(capsys, tmp_path):
    with pytest.raises(SystemExit) as exc:
        cli.run_cli(_pipeline(), argv=["init", str(tmp_path / "p"), "--browser", "--no-browser"])
    assert exc.value.code == 2


def test_next_lines_name_the_example_and_no_playwright_command(install, no_terminal, capsys,
                                                               tmp_path):
    install()
    _, out, _ = _init(capsys, tmp_path / "p", "--no-browser")
    assert "stepper run hello_stepper" in out and "stepper ui" in out and ".env" in out
    assert "sd_happy_path" not in out and "playwright install" not in out


@pytest.mark.parametrize("argv", [["--help"], ["run", "--help"], ["validate", "--help"]])
def test_help_does_not_name_sd_happy_path(capsys, argv):
    with pytest.raises(SystemExit) as exc:
        cli.run_cli(_pipeline(), argv=argv)
    assert exc.value.code == 0
    assert "sd_happy_path" not in capsys.readouterr().out
