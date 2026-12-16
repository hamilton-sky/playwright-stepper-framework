"""
An OS lock on a file, freed by the OS when its holder's process ends.

A run holds `run.lock` in its folder while it works, so "is anyone running
here?" can be answered exactly, whichever way the run was started. Standard
library only: `fcntl.flock` on POSIX, `msvcrt.locking` on Windows.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import IO

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt


def _try_lock(fh: IO[bytes]) -> None:
    """Take an exclusive lock without waiting; OSError when someone holds it."""
    if fcntl is not None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    else:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)


def _unlock(fh: IO[bytes]) -> None:
    if fcntl is not None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    else:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)


def hold(path) -> IO[bytes]:
    """Open (creating) `path` and lock it. Raises OSError when it is held."""
    fh = open(path, "a+b")
    try:
        _try_lock(fh)
    except BaseException:
        fh.close()
        raise
    return fh


def release(handle) -> None:
    """Unlock and close. Safe with None and when called twice."""
    if handle is None or handle.closed:
        return
    try:
        _unlock(handle)
    except OSError:
        pass  # closing the file frees the lock all the same
    finally:
        handle.close()


def is_held(path) -> bool:
    """True when another holder has `path` locked. Never creates the file."""
    path = Path(path)
    if path.is_symlink():
        return True  # refuse, never follow
    if not path.exists():
        return False
    try:
        fh = open(path, "r+b")
    except FileNotFoundError:
        return False
    except OSError:
        return True  # cannot even open it: do not claim it is free
    try:
        _try_lock(fh)
    except OSError:
        return True
    else:
        _unlock(fh)
        return False
    finally:
        fh.close()


def hold_waiting(path, timeout_s: float, poll_s: float = 0.05) -> IO[bytes]:
    """`hold`, retried with short sleeps; TimeoutError after `timeout_s`."""
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            return hold(path)
        except OSError:
            if time.monotonic() >= deadline:
                raise TimeoutError(f"could not lock {os.fspath(path)} in {timeout_s}s")
            time.sleep(poll_s)
