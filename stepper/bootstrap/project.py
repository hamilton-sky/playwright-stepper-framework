"""
bootstrap/project.py — where a user's own data lives: the project folder.

Stepper ships the engine, the built-in sites, their example workflows and the
local fixture sites. Everything a user makes or is given by a run is theirs and
lives in a project folder instead, never inside the installed package:

    my-tests/
      stepper.toml          marks the folder (stepper init writes it)
      .env                  logins and base URLs: SAUCEDEMO_USERNAME=..., TI_BASE_URL=...
      sites/<name>/         their own app: register.py, pages/, poms/, workflows/
      sites/<builtin>/workflows/   their flows for a shipped site (saucedemo, ti, ...)
      domains/<name>/workflows/    their flows for a domain (db, http, ...)
      reports/<run_id>/     every run: summary, steps, screenshots, run.log
      artifacts/<site>/     saved logins, heal cache, drift log, baselines

The folder is STEPPER_HOME when set, else the nearest folder at or above the
working directory holding stepper.toml.

Two optional settings in stepper.toml keep the repo a project checks apart from
its results; everything else stays in the project folder:

    [check]
    repo = ".."                  the repo being checked: a folder or a git URL
    [results]
    location = "../results"      where reports/ goes: a folder or a git URL

With neither, a source checkout keeps today's layout (reports under stepper/,
artifacts beside each site), so the repository and its CI behave as before.
An installed package with no project has nowhere to write: `run` and
`save_flow` ask for one (`stepper init`), and read-only commands still work.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import types
from pathlib import Path

#: The installed (or checked-out) `stepper` package directory.
PACKAGE_ROOT = Path(__file__).resolve().parent.parent

#: The file that marks a project folder.
MARKER = "stepper.toml"

#: The import name a project's own sites load under: stepper_project.sites.<name>.
PROJECT_PACKAGE = "stepper_project"

ENV_VAR = "STEPPER_HOME"

#: Each setting of stepper.toml, and the environment variable that wins over it.
SETTINGS = {("check", "repo"): "STEPPER_CHECK_REPO",
            ("results", "location"): "STEPPER_RESULTS"}


class NoProject(RuntimeError):
    """An installed Stepper was asked to write with no project folder to write to."""

    def __init__(self) -> None:
        super().__init__(
            "No Stepper project folder. Run `stepper init <folder>` to make one "
            f"(your logins, flows, reports and screenshots live there), then run "
            f"from inside it or set {ENV_VAR}=<folder>.")


class BadProjectSetting(NoProject):
    """stepper.toml, or a variable that overrides it, says something Stepper cannot use."""

    def __init__(self, message: str) -> None:
        RuntimeError.__init__(self, message)


def is_source_checkout() -> bool:
    """True when running from the repository (or an editable install of it)."""
    return (PACKAGE_ROOT.parent / "pyproject.toml").is_file()


def find_project(start: Path | None = None) -> Path | None:
    """The project folder in effect, or None."""
    home = os.environ.get(ENV_VAR, "").strip()
    if home:
        return Path(home).expanduser().resolve()
    here = (start or Path.cwd()).resolve()
    for folder in (here, *here.parents):
        if (folder / MARKER).is_file():
            return folder
    return None


def require_project() -> Path | None:
    """
    The project folder, None for a source checkout without one (legacy layout),
    or NoProject for an installed package without one.
    """
    project = find_project()
    if project is None and not is_source_checkout():
        raise NoProject()
    return project


def uses_package_root(stepper_root: Path | None) -> bool:
    """Whether a caller's stepper_root is the real package (tests pass a tmp one)."""
    return stepper_root is None or Path(stepper_root).resolve() == PACKAGE_ROOT


# ── the checked repo and the results ──────────────────────────────────────────

_URL = re.compile(r"^(?P<scheme>[A-Za-z][A-Za-z0-9+.-]+)://(?P<rest>.*)$", re.S)
_SCP = re.compile(r"^[\w.-]+@[\w.-]+:(?!//)\S+$")          # git@github.com:me/results.git
_GIT_SCHEMES = ("https", "http", "ssh", "file")


def is_git_url(value: str) -> bool:
    return bool(_URL.match(value) or _SCP.match(value))


def _checked_url(value: str, name: str) -> str:
    """A git address Stepper can push to and may write down, or BadProjectSetting."""
    url = _URL.match(value)
    if url is None:
        return value
    scheme, host = url["scheme"].lower(), re.split(r"[/?#]", url["rest"], maxsplit=1)[0]
    if scheme not in _GIT_SCHEMES or re.search(r"[\s\x00-\x1f]", value):
        raise BadProjectSetting(f"{name} is not a git address Stepper can use; start it with "
                                "https://, ssh://, file:// or git@")
    if "@" in host and (scheme != "ssh" or ":" in host.rpartition("@")[0]):
        # Never repeat the value: what is before the @ can be a token.
        raise BadProjectSetting(f"{name} holds a login. Remove what is before the @: git asks for "
                                "it, or uses the one your computer has saved")
    return value


def _tables(project: Path) -> dict:
    """stepper.toml's [check] and [results], checked for keys nobody reads."""
    path = project / MARKER
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as exc:
        raise BadProjectSetting(f"{path} cannot be read: {exc}") from exc
    known = {section: key for section, key in SETTINGS}
    if not re.search(rf"^\s*\[?\s*[\"']?({'|'.join(known)})\b", text, re.M):
        return {}
    try:
        import tomllib
    except ModuleNotFoundError as exc:          # Python 3.10
        raise BadProjectSetting(
            f"{path} has settings that need Python 3.11 or newer to read. Use the environment "
            f"variables {' and '.join(SETTINGS.values())} instead") from exc
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise BadProjectSetting(f"{path} is not valid TOML: {exc}") from exc
    found = {}
    for section, key in known.items():
        table = data.get(section, {})
        if not isinstance(table, dict) or set(table) - {key}:
            raise BadProjectSetting(f"{path}: [{section}] takes one setting, {key} = \"...\"")
        if key in table:
            if not isinstance(table[key], str) or not table[key].strip():
                raise BadProjectSetting(f"{path}: [{section}] {key} must be a folder or a git URL")
            found[section] = table[key].strip()
    return found


def _setting(section: str) -> str | Path | None:
    """One setting: a git URL as text, a folder as an absolute Path, or None when not set."""
    env = next(var for (table, _), var in SETTINGS.items() if table == section)
    value, name, base = os.environ.get(env, "").strip(), env, None
    if not value:
        base = find_project()
        value = _tables(base).get(section, "") if base is not None else ""
        name = f"[{section}] in {MARKER}"
    if not value:
        return None
    if is_git_url(value):
        return _checked_url(value, name)
    folder = Path(value).expanduser()
    if not folder.is_absolute():
        if base is None:
            raise BadProjectSetting(f"{env} must be a full path or a git URL, not {value!r}: a "
                                    "relative path would mean another folder for each command")
        folder = base / folder
    return folder.resolve()


def results_location() -> str | Path | None:
    """Where results go instead of the project folder: a git URL, a folder, or None."""
    return _setting("results")


def check_repo() -> str | Path | None:
    """The repo this project checks: a git URL, a folder, or None when nobody said."""
    return _setting("check")


def _local_results(url: str) -> Path:
    """The folder that holds a results repo's runs on this computer until they are published."""
    stem = re.sub(r"\.git$", "", url.rstrip("/"))
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", re.split(r"[/:]", stem)[-1]).strip(".-") or "results"
    key = hashlib.sha256(url.encode("utf-8")).hexdigest()[:8]
    return Path.home() / ".stepper" / "results" / f"{name}-{key}"


def require_settings(stepper_root: Path | None = None) -> None:
    """
    Refuse, before a run starts, a results or checked folder that is not there: a
    mistyped path would otherwise become a new folder nobody looks in.
    """
    if not uses_package_root(stepper_root):
        return
    for section, value in (("results", results_location()), ("check", check_repo())):
        if isinstance(value, Path) and not value.is_dir():
            raise BadProjectSetting(f"the {'results' if section == 'results' else 'checked'} "
                                    f"folder {value} does not exist. Make it, or correct "
                                    f"[{section}] in {MARKER}")


# ── where data goes ───────────────────────────────────────────────────────────

def reports_dir(stepper_root: Path | None = None) -> Path:
    """reports/ — every run's folder: in the results location when one is set, else the project."""
    if uses_package_root(stepper_root):
        location = results_location()
        if location is not None:
            return (location if isinstance(location, Path) else _local_results(location)) / "reports"
        project = require_project()
        if project is not None:
            return project / "reports"
    return Path(stepper_root or PACKAGE_ROOT) / "reports"


def artifacts_dir(component: str, component_path: Path) -> Path:
    """One site's artifacts: saved login, heal cache, drift log."""
    project = require_project()
    if project is not None:
        return project / "artifacts" / component
    return component_path / "artifacts"


def data_root() -> Path:
    """
    What relative output paths resolve against (measure_performance's
    output_path, visual_compare's baselines): the project, else the package.
    """
    project = require_project()
    return project if project is not None else PACKAGE_ROOT


def flows_dir(root_kind: str, component: str) -> Path:
    """Where save_flow writes a new flow for this component."""
    project = require_project()
    if project is not None:
        return project / root_kind / component / "workflows"
    return PACKAGE_ROOT / root_kind / component / "workflows"


# ── the project's own code ────────────────────────────────────────────────────

def mount(project: Path | None = None) -> Path | None:
    """
    Make the project's folders importable as `stepper_project.<root>.<name>`,
    so a project site's register.py and its relative imports work like a
    shipped site's. Idempotent; returns the project mounted, if any.
    """
    project = project or find_project()
    if project is None:
        return None
    existing = sys.modules.get(PROJECT_PACKAGE)
    if existing is not None and list(getattr(existing, "__path__", [])) == [str(project)]:
        return project
    for name in [m for m in sys.modules if m == PROJECT_PACKAGE
                 or m.startswith(PROJECT_PACKAGE + ".")]:
        del sys.modules[name]
    package = types.ModuleType(PROJECT_PACKAGE)
    package.__path__ = [str(project)]
    package.__file__ = None
    sys.modules[PROJECT_PACKAGE] = package
    return project


# ── stepper init ──────────────────────────────────────────────────────────────

_TOML = """# A Stepper project. Your logins, flows, reports and screenshots live here,
# not inside the installed package. Run stepper from this folder, or set
# STEPPER_HOME to it.
version = 1

# Keep the results out of the repo you check. Each takes a folder (read from this
# file's folder) or a git URL. `stepper publish <run id>` sends runs to a git URL.
#
# [check]
# repo = ".."
#
# [results]
# location = "../../my-results"
"""

_ENV = """# Logins and addresses Stepper's sites read. Fill in what you use; this file
# stays on your machine (it is in .gitignore).
#
# SauceDemo
# SAUCEDEMO_BASE_URL=https://www.saucedemo.com
# SAUCEDEMO_USERNAME=
# SAUCEDEMO_PASSWORD=
#
# OpenLibrary
# OL_USERNAME=
# OL_PASSWORD=
#
# the-internet
# TI_BASE_URL=https://the-internet.herokuapp.com
# TI_USER=
# TI_PASS=
#
# phpTravels
# PHPTRAVELS_BASE_URL=
# PHPTRAVELS_EMAIL=
# PHPTRAVELS_PASSWORD=
#
# An app's HTTP API (the http domain)
# STEPPER_HTTP_BASE_URL=
#
# A browser Playwright did not download itself
# BROWSER_EXECUTABLE_PATH=
#
# AI providers (healer, AI pick, planner) — all optional
# ANTHROPIC_API_KEY=
"""

_GITIGNORE = """.env
reports/
artifacts/
"""

_README = """# Stepper project

| folder | holds |
|---|---|
| `.env` | your logins and base URLs (see the comments in it) |
| `examples/` | `hello.html`, the page the example flow `hello_stepper` drives |
| `domains/web/workflows/` | your flows for the browser, starting with `hello_stepper.json` |
| `sites/<site>/workflows/` | your flows for a shipped site, e.g. `sites/saucedemo/workflows/` |
| `domains/<domain>/workflows/` | your flows for a domain, e.g. `domains/http/workflows/` |
| `sites/<your_app>/` | your own app: `register.py`, `pages/`, `poms/`, `workflows/` |
| `reports/<run_id>/` | every run: summary, steps, screenshots, `logs/run.log` |
| `artifacts/<site>/` | saved logins, heal cache, drift log |

    stepper install-browser      # once per machine; web flows need the browser
    stepper run hello_stepper    # the example: types a name, presses a button, checks it
    stepper list                 # shipped flows and yours
    stepper ui                   # the same in a local web page
    stepper runs                 # what ran
    stepper mcp                  # the agent tools, working in this folder

`hello_stepper.json` holds this folder's path in its `page_url`, so a moved folder needs
it edited (or delete `examples/hello.html` and `hello_stepper.json`, then run
`stepper init` again).

An MCP client: `{"command": "stepper", "args": ["mcp"], "cwd": "<this folder>"}`,
or set `STEPPER_HOME` to this folder in the server's env.
"""


def init_project(folder: Path) -> tuple[Path, list[str]]:
    """Create (or complete) a project folder. Never overwrites a file."""
    folder = Path(folder).expanduser().resolve()
    made: list[str] = []
    for sub in ("sites", "domains", "reports", "artifacts"):
        path = folder / sub
        if not path.exists() and not path.is_symlink():
            path.mkdir(parents=True)
            made.append(f"{sub}/")
    for name, text in ((MARKER, _TOML), (".env", _ENV), (".gitignore", _GITIGNORE),
                       ("README.md", _README)):
        path = folder / name
        if not path.exists() and not path.is_symlink():
            path.write_text(text, encoding="utf-8")
            made.append(name)
    from stepper.bootstrap import starter
    page = folder / "examples" / "hello.html"
    for path, text in (
            (page, starter.HELLO_HTML),
            (folder / "domains" / "web" / "workflows" / "hello_stepper.json",
             json.dumps(starter.hello_flow(page.as_uri()), indent=2) + "\n")):
        if path.exists() or path.is_symlink():
            continue
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
        except (FileExistsError, NotADirectoryError):
            continue        # a file where a folder belongs is the user's: leave it, skip the example
        path.write_text(text, encoding="utf-8")
        made.append(path.relative_to(folder).as_posix())
    return folder, made
