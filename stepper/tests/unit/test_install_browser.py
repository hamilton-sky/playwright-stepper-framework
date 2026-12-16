"""`stepper install-browser`, `stepper --version`, and the browser installer behind them."""
import importlib.metadata
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from stepper import cli
from stepper.bootstrap import browser


def _pipeline():
    return SimpleNamespace(load_env=lambda: None, _stepper_root=Path("."))


@pytest.fixture(autouse=True)
def no_override(monkeypatch):
    monkeypatch.delenv("BROWSER_EXECUTABLE_PATH", raising=False)


def _replace_command(monkeypatch, code: str):
    monkeypatch.setattr(browser, "install_command", lambda: [sys.executable, "-c", code])


def test_install_command_is_this_python_m_playwright_install_chromium():
    assert browser.install_command() == [
        sys.executable, "-m", "playwright", "install", "chromium"]


@pytest.mark.parametrize("exit_code", [0, 3])
def test_install_browser_returns_the_childs_exit_code(monkeypatch, exit_code):
    _replace_command(monkeypatch, f"import sys; sys.exit({exit_code})")
    assert browser.install_browser() == exit_code


def test_install_browser_passes_each_line_to_on_line(monkeypatch):
    _replace_command(
        monkeypatch,
        "import sys; print('one'); print('two', file=sys.stderr); print('three')")
    lines: list[str] = []
    assert browser.install_browser(on_line=lines.append) == 0
    assert sorted(lines) == ["one", "three", "two"]
    assert all("\n" not in line for line in lines)


def test_install_browser_hands_the_child_to_on_start(monkeypatch):
    _replace_command(monkeypatch, "pass")
    started = []
    browser.install_browser(on_line=lambda line: None, on_start=started.append)
    assert len(started) == 1
    assert hasattr(started[0], "pid") and hasattr(started[0], "wait")


def test_install_browser_streams_to_the_terminal_without_on_line(monkeypatch, capfd):
    _replace_command(monkeypatch, "print('straight-through')")
    assert browser.install_browser() == 0
    assert "straight-through" in capfd.readouterr().out


def test_an_existing_override_starts_nothing_and_returns_zero(monkeypatch, tmp_path, capsys):
    marker = tmp_path / "ran"
    _replace_command(monkeypatch, f"open({str(marker)!r}, 'w').close()")
    binary = tmp_path / "chrome"
    binary.write_text("")
    monkeypatch.setenv("BROWSER_EXECUTABLE_PATH", f"  {binary}  ")
    lines: list[str] = []

    assert browser.install_browser(on_line=lines.append) == 0
    assert not marker.exists()
    said = capsys.readouterr().out + "".join(lines)
    assert "BROWSER_EXECUTABLE_PATH" in said and str(binary) in said


def test_a_missing_override_warns_once_and_installs(monkeypatch, tmp_path, capsys):
    marker = tmp_path / "ran"
    _replace_command(monkeypatch, f"open({str(marker)!r}, 'w').close()")
    monkeypatch.setenv("BROWSER_EXECUTABLE_PATH", str(tmp_path / "no-such-chrome"))

    assert browser.install_browser() == 0
    assert marker.exists()
    out = capsys.readouterr()
    warned = [l for l in (out.out + out.err).splitlines() if "BROWSER_EXECUTABLE_PATH" in l]
    assert len(warned) == 1


def test_install_browser_command_returns_the_exit_code(monkeypatch):
    _replace_command(monkeypatch, "import sys; sys.exit(5)")
    assert cli.run_cli(_pipeline(), argv=["install-browser"]) == 5


def test_install_browser_is_a_known_quiet_command():
    assert "install-browser" in cli._COMMANDS
    assert cli.build_parser().parse_args(["install-browser"]).quiet is True


def test_version_prints_stepper_and_a_version(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.run_cli(_pipeline(), argv=["--version"])
    assert exc.value.code == 0
    out = capsys.readouterr().out.strip()
    assert out.startswith("stepper ") and len(out) > len("stepper ")


def test_version_reads_the_installed_distribution(monkeypatch, capsys):
    seen = []

    def fake(name):
        seen.append(name)
        return "9.8.7"
    monkeypatch.setattr(importlib.metadata, "version", fake)
    with pytest.raises(SystemExit):
        cli.run_cli(_pipeline(), argv=["--version"])
    assert capsys.readouterr().out.strip() == "stepper 9.8.7"
    assert seen == ["playwright-stepper-framework"]


def test_version_when_not_installed_says_unknown(monkeypatch, capsys):
    def missing(name):
        raise importlib.metadata.PackageNotFoundError(name)
    monkeypatch.setattr(importlib.metadata, "version", missing)
    with pytest.raises(SystemExit) as exc:
        cli.run_cli(_pipeline(), argv=["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == "stepper unknown (not installed)"
