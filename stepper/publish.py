"""
publish.py — send chosen runs to the results repo.

A run never touches the network. When `[results] location` is a git URL, runs
are saved in a folder on this computer, and only this command sends them: a
screenshot can show private data, so a person picks what leaves the computer.

Each publish makes its own clone without downloading any file, adds the run
folders under reports/, commits and pushes. Nothing it does can touch another
checkout, and a push that lost a race starts again from the new state.
"""
from __future__ import annotations

import os
import shutil
import subprocess  # nosec B404 - runs git with an argv list, no shell
import sys
import tempfile
from pathlib import Path

from stepper import agent_api
from stepper.engine.reporter import run_lock

#: Files of a run that only mean something on this computer, or repeat the others.
_LOCAL_ONLY = ("run.lock", "launch.json", "report.zip")

#: How often a push that someone else overtook is tried again.
_TRIES = 4


class PublishError(RuntimeError):
    """Nothing was published, and why."""


class _Overtaken(PublishError):
    """Someone else pushed between our clone and our push."""


def _git(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items()
           if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    if not (sys.stdin and sys.stdin.isatty()):
        env["GIT_TERMINAL_PROMPT"] = "0"        # fail instead of waiting for a login nobody types
    try:
        return subprocess.run(  # nosec B603 B607 - fixed argv; git is found on PATH like any tool
            ["git", *args], cwd=cwd, env={**env, "LC_ALL": "C"}, capture_output=True,
            text=True, encoding="utf-8", errors="replace")
    except OSError as exc:
        raise PublishError(f"git could not be started: {exc}") from exc


def _must(what: str, done: subprocess.CompletedProcess) -> str:
    if done.returncode != 0:
        said = done.stderr.strip() or done.stdout.strip() or f"exit code {done.returncode}"
        raise PublishError(f"{what}: {said}")
    return done.stdout.strip()


def destination() -> str:
    """The git URL runs are published to."""
    from stepper.bootstrap.project import results_location

    where = results_location()
    if isinstance(where, str):
        return where
    if where is None:
        raise PublishError("this project has no results repo. Set [results] location in "
                           "stepper.toml to a git URL")
    raise PublishError(f"the results are saved in the folder {where}, so there is nothing to "
                       "send. Publishing needs [results] location to be a git URL")


def pick(run_ids: list[str], *, stepper_root: Path | None = None) -> list[Path]:
    """The folders of these runs, with the other sizes of a `--viewports` run."""
    from stepper.run_compare import _side

    root = stepper_root or agent_api._STEPPER_ROOT
    runs: dict[str, Path] = {}
    for run_id in run_ids:
        found, error = _side(run_id, root)
        if error:
            raise PublishError(error)
        for run in found:
            if run.is_symlink():
                raise PublishError(f"run '{run.name}' is reached through a symbolic link")
            if run_lock.is_held(run / "run.lock"):
                raise PublishError(f"run '{run.name}' is still running")
            runs[run.name] = run
    return list(runs.values())


def _sent(folder: str, names: list[str]) -> set[str]:
    """What copytree leaves out: files for this computer only, and links out of the run."""
    return {n for n in names if n in _LOCAL_ONLY or (Path(folder) / n).is_symlink()}


def size(runs: list[Path]) -> int:
    """How many bytes publishing these runs sends."""
    total = 0
    for run in runs:
        for folder, dirs, files in os.walk(run):
            skipped = _sent(folder, dirs + files)
            dirs[:] = [d for d in dirs if d not in skipped]
            total += sum((Path(folder) / f).stat().st_size for f in files if f not in skipped)
    return total


def _send(runs: list[Path], url: str, clone: Path) -> str | None:
    """One try. The new commit, or None when the repo already has these runs as they are."""
    _must(f"could not open {url}",
          _git("clone", "--quiet", "--depth", "1", "--filter=blob:none", "--no-checkout",
               "--", url, str(clone)))
    if _git("rev-parse", "--verify", "-q", "HEAD", cwd=clone).returncode == 0:
        # The index as the last commit has it, with no file downloaded or written.
        _must("could not read the results repo", _git("read-tree", "HEAD", cwd=clone))
    paths = []
    for run in runs:
        target = clone / "reports" / run.name
        shutil.copytree(run, target, ignore=_sent)
        paths.append(f"reports/{run.name}")
    # -f: a results repo made by `stepper init` ignores reports/.
    _must("could not add the runs", _git("add", "-A", "-f", "--", *paths, cwd=clone))
    changes = _must("could not compare the runs with the results repo",
                    _git("diff", "--cached", "--name-status", "--no-renames", cwd=clone))
    if not changes:
        return None
    # Two computers can give two runs the same id. Never write over a published report.
    other = [line.split("\t", 1)[1] for line in changes.splitlines() if line[0] != "A"]
    if other:
        raise PublishError(f"the results repo already has {other[0].split('/')[1]} with other "
                           "contents, so nothing was sent. Remove it there to replace it")
    title = (f"Add run {runs[0].name}" if len(runs) == 1 else f"Add {len(runs)} runs")
    body = "" if len(runs) == 1 else "\n\n" + "\n".join(run.name for run in runs)
    _must("could not commit the runs", _git("commit", "--quiet", "-m", title + body, cwd=clone))
    pushed = _git("push", "--quiet", "origin", "HEAD", cwd=clone)
    if pushed.returncode != 0 and any(
            word in pushed.stderr for word in ("[rejected]", "failed to update ref", "cannot lock ref")):
        raise _Overtaken(f"could not push to {url}: {pushed.stderr.strip()}")
    _must(f"could not push to {url}", pushed)
    return _must("could not read the new commit", _git("rev-parse", "HEAD", cwd=clone))


def publish(runs: list[Path], url: str) -> str | None:
    """Send these runs. The new commit, or None when the repo already has them."""
    for attempt in range(1, _TRIES + 1):
        with tempfile.TemporaryDirectory(prefix="stepper-publish-",
                                         ignore_cleanup_errors=True) as scratch:
            try:
                return _send(runs, url, Path(scratch) / "results")
            except _Overtaken:
                if attempt == _TRIES:
                    raise
            except (OSError, shutil.Error) as exc:
                raise PublishError(f"the runs could not be copied: {exc}") from exc
    raise AssertionError("unreachable")
