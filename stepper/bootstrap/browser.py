"""
Install the browser Stepper's web flows drive, with the python running Stepper.

Under pipx the `playwright` command is not on PATH, but `python -m playwright`
is always reachable from `sys.executable`. Standard library only: the CLI, `init`
and the UI all call this module.
"""
from __future__ import annotations

import os
import subprocess  # nosec B404 - runs `python -m playwright install`, argv list, no shell
import sys
from pathlib import Path
from typing import Callable


def install_command() -> list[str]:
    """The argv that installs chromium. Callers look it up through the module at call time."""
    return [sys.executable, "-m", "playwright", "install", "chromium"]


def install_browser(*, on_line: Callable[[str], None] | None = None,
                    on_start: Callable[[subprocess.Popen], None] | None = None) -> int:
    """
    Install chromium and return the installer's exit code.

    `on_line=None` lets the child write straight to this process's stdout and
    stderr. A callable receives each output line (stderr merged into stdout)
    without its newline. `on_start` receives the `Popen` right after it starts.
    When BROWSER_EXECUTABLE_PATH names an existing file there is nothing to
    install: say so and return 0 without starting anything.
    """
    say = on_line or print
    override = os.environ.get("BROWSER_EXECUTABLE_PATH", "").strip()
    if override:
        if Path(override).exists():
            say(f"BROWSER_EXECUTABLE_PATH is set to {override}; nothing needs installing.")
            return 0
        say(f"warning: BROWSER_EXECUTABLE_PATH is set to {override}, which does not "
            f"exist; installing the browser anyway.")

    argv = install_command()
    if on_line is None:
        sys.stdout.flush()
        child = subprocess.Popen(argv)  # nosec B603 - argv list, no shell; our own python
        if on_start is not None:
            on_start(child)
        return child.wait()

    child = subprocess.Popen(  # nosec B603 - argv list, no shell; our own python
        argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace")
    if on_start is not None:
        on_start(child)
    for line in child.stdout:
        on_line(line.rstrip("\r\n"))
    return child.wait()
