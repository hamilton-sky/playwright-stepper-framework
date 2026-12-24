"""One browser install at a time, run from the UI and followed through its output tail."""
from __future__ import annotations

import re
import threading
from collections import deque

TAIL_LINES = 30
STOP_GRACE_S = 5

# What `playwright install` prints when its output is not a terminal: a heading per
# download, then one bar line for every 10%.
_DOWNLOAD = re.compile(r"^Downloading (.+?)(?: v?\d[\d.]*)? \(playwright\b")
_PROGRESS = re.compile(r"^\|.*\|\s*(\d{1,3})% of (.+)$")


class BrowserInstall:
    """
    Runs `stepper.bootstrap.browser.install_browser` in a thread. Holds at most one.

    `start` takes no input: the command is Stepper's own (`install_command()`), looked
    up through the module at call time, so what the UI runs is what `stepper
    install-browser` runs.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state = "idle"
        self._tail: deque[str] = deque(maxlen=TAIL_LINES)
        self._download: dict | None = None
        self._exit_code: int | None = None
        self._child = None
        self._thread: threading.Thread | None = None
        self._stopping = False

    def start(self) -> bool:
        """Begin an install; False, starting nothing, when one is already running."""
        with self._lock:
            if self._state == "running":
                return False
            self._state = "running"
            self._tail.clear()
            self._download = None
            self._exit_code = None
            self._child = None
            self._stopping = False
            self._thread = threading.Thread(target=self._run, name="browser-install",
                                            daemon=True)
            self._thread.start()
            return True

    def status(self) -> dict:
        """`download` is the file being fetched: its name, percent and size, or None."""
        with self._lock:
            return {"state": self._state, "tail": list(self._tail),
                    "download": dict(self._download) if self._download else None,
                    "exit_code": self._exit_code}

    def dismiss(self) -> None:
        """Forget a finished install, so the page stops reporting it. A running one is left alone."""
        with self._lock:
            if self._state != "running":
                self._state = "idle"
                self._tail.clear()
                self._download = None
                self._exit_code = None

    def stop(self) -> None:
        """End a running install (used at shutdown)."""
        with self._lock:
            self._stopping = True
            child, thread = self._child, self._thread
        if child is not None and child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=STOP_GRACE_S)
            except Exception:       # a child that ignores SIGTERM is killed
                child.kill()
        if thread is not None and thread.is_alive():
            thread.join(timeout=STOP_GRACE_S)

    def _on_line(self, line: str) -> None:
        """Keep a line. A progress line replaces the one before it, as a terminal would show it."""
        progress, heading = _PROGRESS.match(line), _DOWNLOAD.match(line)
        with self._lock:
            if progress:
                self._download = {"name": (self._download or {}).get("name", ""),
                                  "percent": min(int(progress[1]), 100), "size": progress[2]}
                if self._tail and _PROGRESS.match(self._tail[-1]):
                    self._tail.pop()
            elif heading:
                self._download = {"name": heading[1], "percent": 0, "size": ""}
            self._tail.append(line)

    def _on_start(self, child) -> None:
        with self._lock:
            self._child = child
            stopping = self._stopping
        if stopping:
            child.terminate()

    def _run(self) -> None:
        from stepper.bootstrap import browser

        try:
            code = browser.install_browser(on_line=self._on_line, on_start=self._on_start)
        except Exception as exc:    # the thread must end in a state the page can show
            self._on_line(f"could not run the install: {exc}")
            code = 1
        with self._lock:
            self._exit_code = code
            self._state = "passed" if code == 0 else "failed"
