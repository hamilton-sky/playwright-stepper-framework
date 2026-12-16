import sys
from pathlib import Path

import pytest


class Tty:
    def __init__(self, real):
        self._real = real

    def isatty(self):
        return True

    def __getattr__(self, name):
        return getattr(self._real, name)


@pytest.fixture
def terminal(monkeypatch):
    def go(answer=""):
        asked = []
        monkeypatch.setattr(sys, "stdin", Tty(sys.stdin))
        monkeypatch.setattr(sys, "stdout", Tty(sys.stdout))

        def fake_input(prompt=""):
            asked.append(prompt)
            return answer
        monkeypatch.setattr("builtins.input", fake_input)
        return asked
    return go


# "install-browser" is in stepper.cli._COMMANDS.
def test_install_browser_is_a_known_command():
    from stepper import cli
    assert "install-browser" in cli._COMMANDS


# `stepper install-browser` runs `<the python running stepper> -m playwright install chromium`.
def test_install_command_is_this_python_m_playwright_install_chromium():
    from stepper.bootstrap import browser
    assert browser.install_command() == [sys.executable, "-m", "playwright", "install", "chromium"]


# ... streams its output to the terminal, and exits with its exit code.
def test_install_browser_streams_output_and_exits_with_its_code(cli, marker_install):
    marker = marker_install(code=3, text="streamed-line")
    code, out, _ = cli("install-browser")
    assert code == 3
    assert "streamed-line" in out
    assert marker.exists()


def test_install_browser_exits_zero_when_the_install_succeeds(cli, marker_install):
    marker_install(code=0)
    code, _, _ = cli("install-browser")
    assert code == 0


# With BROWSER_EXECUTABLE_PATH set to a file that exists, it runs nothing, prints that nothing
# needs installing (naming the variable), and exits 0.
def test_install_browser_with_an_existing_override_runs_nothing(cli, marker_install, monkeypatch):
    marker = marker_install(code=9)
    monkeypatch.setenv("BROWSER_EXECUTABLE_PATH", sys.executable)
    code, out, err = cli("install-browser")
    assert code == 0
    assert not marker.exists()
    assert "BROWSER_EXECUTABLE_PATH" in out + err


# Edge: BROWSER_EXECUTABLE_PATH set to a missing file: a one-line warning that it does not
# exist, then the normal install.
def test_install_browser_with_a_missing_override_warns_then_installs(
        cli, marker_install, monkeypatch, tmp_path):
    marker = marker_install(code=0)
    monkeypatch.setenv("BROWSER_EXECUTABLE_PATH", str(tmp_path / "no-such-chrome"))
    code, out, err = cli("install-browser")
    assert code == 0
    assert marker.exists()
    warn = [l for l in (out + err).splitlines() if "BROWSER_EXECUTABLE_PATH" in l]
    assert len(warn) == 1


# `stepper init --browser` installs the browser after making the project.
def test_init_browser_installs_after_making_the_project(cli, marker_install, tmp_path):
    marker = marker_install(code=0)
    code, out, _ = cli("init", str(tmp_path / "p"), "--browser")
    assert code == 0
    assert (tmp_path / "p" / "stepper.toml").exists()
    assert marker.exists()


# `stepper init --no-browser` does not, and prints `stepper install-browser` as the next step.
def test_init_no_browser_skips_and_names_install_browser(cli, marker_install, tmp_path):
    marker = marker_install(code=0)
    code, out, _ = cli("init", str(tmp_path / "p"), "--no-browser")
    assert code == 0
    assert not marker.exists()
    assert "stepper install-browser" in out


# The two flags cannot be given together (usage error, exit 2).
def test_init_with_both_browser_flags_is_a_usage_error(cli, tmp_path):
    from stepper.cli import build_parser
    parser = build_parser()
    with pytest.raises(SystemExit) as exc:
        parser.parse_args(["init", str(tmp_path / "p"), "--browser", "--no-browser"])
    assert exc.value.code == 2
    # and the same flags are accepted singly
    assert parser.parse_args(["init", "--browser"]).browser is True


# With neither flag, at a terminal, init asks `Install the browser now? [Y/n]`; Enter installs.
def test_init_at_a_terminal_asks_and_enter_installs(cli, marker_install, terminal, tmp_path):
    marker = marker_install(code=0)
    asked = terminal("")
    code, _, _ = cli("init", str(tmp_path / "p"))
    assert code == 0
    assert any("Install the browser now? [Y/n]" in a for a in asked)
    assert marker.exists()


def test_init_at_a_terminal_y_installs(cli, marker_install, terminal, tmp_path):
    marker = marker_install(code=0)
    asked = terminal("y")
    cli("init", str(tmp_path / "p"))
    assert any("Install the browser now? [Y/n]" in a for a in asked)
    assert marker.exists()


# `n` skips.
def test_init_at_a_terminal_n_skips(cli, marker_install, terminal, tmp_path):
    marker = marker_install(code=0)
    asked = terminal("n")
    code, out, _ = cli("init", str(tmp_path / "p"))
    assert code == 0
    assert any("Install the browser now? [Y/n]" in a for a in asked)
    assert not marker.exists()
    assert "stepper install-browser" in out


# Not at a terminal, init installs nothing and prints `stepper install-browser` as next step.
def test_init_off_a_terminal_installs_nothing_and_does_not_ask(
        cli, marker_install, monkeypatch, tmp_path):
    marker = marker_install(code=0)

    def no_input(*a):
        raise AssertionError("init asked a question off a terminal")
    monkeypatch.setattr("builtins.input", no_input)
    code, out, _ = cli("init", str(tmp_path / "p"))
    assert code == 0
    assert not marker.exists()
    assert "stepper install-browser" in out


# Init's exit code is 0 when the project was made, even when the browser install failed; it
# then prints that the install failed and to run `stepper install-browser` again.
def test_init_exits_zero_when_the_install_fails_and_says_to_retry(cli, marker_install, tmp_path):
    marker_install(code=7)
    code, out, err = cli("init", str(tmp_path / "p"), "--browser")
    text = (out + err).lower()
    assert code == 0
    assert (tmp_path / "p" / "stepper.toml").exists()
    assert "fail" in text
    assert "stepper install-browser" in text


# When a web flow cannot run because the browser is missing, the refusal message says to run
# `stepper install-browser`, and no longer says `playwright install`.
def test_the_missing_browser_refusal_points_at_install_browser(clean_env, monkeypatch):
    from stepper.domains.web import launch
    empty = clean_env / "no-browsers"
    empty.mkdir()
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(empty))
    reasons = launch.browser_preflight()
    assert reasons, "expected the missing-browser refusal"
    text = " ".join(reasons)
    assert "stepper install-browser" in text
    assert "playwright install" not in text
