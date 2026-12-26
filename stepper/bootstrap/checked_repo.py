"""
bootstrap/checked_repo.py — which repo and commit a run checked.

Stepper opens an app at its address, so nothing in a report says which version
of the code was behind it. When the project names the repo it checks
(`[check] repo` in stepper.toml), each run writes down that folder's commit. It
is the commit in the folder when the run started; whether the app was started
from it is up to whoever started the app.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess  # nosec B404 - runs git with an argv list, no shell
from pathlib import Path

from stepper.bootstrap.project import check_repo

logger = logging.getLogger(__name__)

_TIMEOUT_S = 10


def _git(folder: Path, *args: str) -> str | None:
    """What a read-only git command prints, or None when it cannot say."""
    try:
        done = subprocess.run(  # nosec B603 B607 - fixed argv; git is found on PATH like any tool
            ["git", "-C", str(folder), *args], capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=_TIMEOUT_S,
            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _name(address: str) -> str:
    return re.split(r"[/:\\]", re.sub(r"\.git$", "", address.rstrip("/\\")))[-1]


def _public_address(address: str | None) -> str | None:
    """A remote's address without a login; None for a folder, which is this computer's business."""
    if not address:
        return None
    if re.match(r"^(https?|ssh)://", address):
        return re.sub(r"^(\w+://)[^/@]*@", r"\1", address)
    return address if re.match(r"^[\w.-]+@[\w.-]+:", address) else None


def checked_repo() -> dict | None:
    """{"name", "url", "commit", "branch", "uncommitted"} for metadata.json; None if not set."""
    repo = check_repo()
    if repo is None:
        return None
    if isinstance(repo, str):
        return {"name": _name(repo), "url": _public_address(repo),
                "commit": None, "branch": None, "uncommitted": None}
    url = _public_address(_git(repo, "remote", "get-url", "origin"))
    commit = _git(repo, "rev-parse", "--verify", "HEAD")
    if commit is None:
        logger.warning("The report will not name a commit: git finds none in %s", repo)
    changes = _git(repo, "status", "--porcelain") if commit else None
    return {"name": _name(url) if url else repo.name, "url": url, "commit": commit,
            "branch": _git(repo, "symbolic-ref", "--short", "-q", "HEAD") if commit else None,
            "uncommitted": None if changes is None else bool(changes)}


def describe(repo: dict | None) -> str:
    """One line for a person: my-app a1b2c3d (main), with uncommitted changes."""
    if not repo or not isinstance(repo.get("name"), str):
        return ""
    line = repo["name"]
    if isinstance(repo.get("commit"), str):
        line += f" {repo['commit'][:7]}"
    if isinstance(repo.get("branch"), str):
        line += f" ({repo['branch']})"
    return line + (", with uncommitted changes" if repo.get("uncommitted") else "")
