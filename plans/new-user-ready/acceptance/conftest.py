"""Shared harness for the new-user-ready acceptance tests.

No test here downloads a browser: whatever reaches the installer replaces
`stepper.bootstrap.browser.install_command` first.
"""
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[3]
CHROMIUM = "/opt/pw-browsers/chromium"


def run_cli_in_process(argv):
    from stepper.bootstrap import project
    from stepper.cli import run_cli
    pipeline = SimpleNamespace(load_env=lambda: None, _stepper_root=project.PACKAGE_ROOT)
    return run_cli(pipeline, argv=list(argv))


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    """No project, no browser override, an empty HOME."""
    for var in ("STEPPER_HOME", "BROWSER_EXECUTABLE_PATH"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return tmp_path


@pytest.fixture
def cli(clean_env, capfd):
    """Run the CLI in this process; returns (exit code, stdout, stderr)."""
    def go(*argv):
        capfd.readouterr()
        code = run_cli_in_process(argv)
        out, err = capfd.readouterr()
        return code, out, err
    return go


@pytest.fixture
def marker_install(monkeypatch, tmp_path):
    """Replace the installer with a harmless command that leaves a marker file."""
    marker = tmp_path / "install-ran"

    def use(code=0, text="fake-install-output"):
        script = (f"import pathlib,sys; pathlib.Path({str(marker)!r}).write_text('x'); "
                  f"print({text!r}); sys.exit({code})")
        monkeypatch.setattr("stepper.bootstrap.browser.install_command",
                            lambda: [sys.executable, "-c", script])
        return marker
    return use


def stepper_subprocess(args, cwd, env_extra=None, timeout=240):
    env = {k: v for k, v in os.environ.items() if k not in ("STEPPER_HOME",)}
    env["PYTHONPATH"] = str(REPO)
    env.update(env_extra or {})
    return subprocess.run([sys.executable, "-m", "stepper", *args], cwd=str(cwd), env=env,
                          capture_output=True, text=True, timeout=timeout)
