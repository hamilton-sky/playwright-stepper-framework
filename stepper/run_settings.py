"""
Run settings: how a flow runs (browser shown or hidden, viewport, healing,
video, slow-mo, screenshot policy, variables), kept in the user's
run_settings.json.

Three layers, the later one wins, key by key:

    built-in defaults  →  "global"  →  "flows"[<name>]  →  this run

A flow's block is sparse: it holds only what it changes. `variables` merge
key by key rather than replacing each other.

`resolve()` gives the merged options — the keyword arguments
agent_api.start_run / run_flow take — and, for each key, the layer it came
from. The parent process merges; the child `stepper run` gets plain CLI flags
and never reads this file, so a run's argv is the whole truth about it.

Who reads the file: the UI (all three layers) and schedules (global and flow,
always hidden). `stepper run` and the MCP tools do not; they take explicit
options, so a CI job or an agent's loop is reproducible.

`edit` is the only writer: a lock, validation of the whole document, and an
atomic replace. A file that cannot be read or is invalid raises
RunSettingsError — never a silent fallback to the defaults, because a run that
is shown or mobile when the user asked for something else is worse than a
clear refusal.
"""

from __future__ import annotations

import json
import os
import re
import secrets
from pathlib import Path

from stepper.engine.reporter import run_lock

VERSION = 1
FILE_NAME = "run_settings.json"
LOCK_WAIT_S = 10
MAX_HEAL = 3            # StepRunner caps heal attempts at 3
MAX_SLOW_MO_MS = 5000
MAX_VARIABLES = 50
MAX_VALUE_CHARS = 2000
SCREENSHOTS = ("every", "failures")
LAYERS = ("default", "global", "flow", "run")

#: Built-in defaults: exactly what a run did before this file existed.
#: viewport "" is the session's own default (1280x800); slow_mo_ms None keeps
#: the site's own slow-mo setting.
DEFAULTS: dict = {
    "show": False,
    "viewport": "",
    "heal": 0,
    "heal_cache": True,
    "video": False,
    "slow_mo_ms": None,
    "screenshots": "every",
    "variables": {},
}
KEYS = tuple(DEFAULTS)

_FLOW = re.compile(r"^[a-z][a-z0-9_]{1,63}$")      # agent_api._NAME
_VAR = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


class RunSettingsError(ValueError):
    """run_settings.json (or a value for it) cannot be used; nothing was changed."""


# ── where ────────────────────────────────────────────────────────────────────

def settings_root(stepper_root: Path | None = None) -> Path:
    """
    The folder holding run_settings.json: the project folder (else the
    package) for the real package, or a caller's own `stepper_root` — the
    same rule agent_api uses for reports and schedules.
    """
    from stepper.bootstrap.project import data_root, uses_package_root
    if stepper_root is None or uses_package_root(stepper_root):
        return data_root()
    return Path(stepper_root)


def settings_path(stepper_root: Path | None = None) -> Path:
    return settings_root(stepper_root) / FILE_NAME


# ── validation ───────────────────────────────────────────────────────────────

def _is_int_in_range(value, maximum: int) -> bool:
    return not isinstance(value, bool) and isinstance(value, int) and 0 <= value <= maximum


def check_value(key: str, value) -> str | None:
    """Why `value` is wrong for `key`, or None. The one rule for every caller."""
    if key in ("show", "heal_cache", "video"):
        return None if isinstance(value, bool) else f"{key} must be true or false"
    if key == "viewport":
        if value in ("", None):
            return None
        if not isinstance(value, str):
            return "viewport must be text such as 1280x800 or 390x844@mobile"
        from stepper.domains.web.viewport import VIEWPORT_VAR, parse_viewport
        try:
            parse_viewport(value)
        except ValueError as exc:
            return str(exc).replace(f"{VIEWPORT_VAR}=", "viewport ")
        return None
    if key == "heal":
        if not _is_int_in_range(value, MAX_HEAL):
            return f"heal must be a whole number from 0 to {MAX_HEAL}"
        return None
    if key == "slow_mo_ms":
        if value is None:
            return None
        if not _is_int_in_range(value, MAX_SLOW_MO_MS):
            return f"slow_mo_ms must be a whole number from 0 to {MAX_SLOW_MO_MS}, or empty"
        return None
    if key == "screenshots":
        return None if value in SCREENSHOTS else \
            f"screenshots must be one of {', '.join(SCREENSHOTS)}"
    if key == "variables":
        if not isinstance(value, dict):
            return "variables must be an object of name: value"
        if len(value) > MAX_VARIABLES:
            return f"variables may hold at most {MAX_VARIABLES} names"
        for name, item in value.items():
            if not isinstance(name, str) or not _VAR.fullmatch(name):
                return (f"variable name {name!r} is not valid; use letters, digits and _, "
                        f"starting with a letter or _")
            if isinstance(item, bool) or isinstance(item, (int, float)):
                continue
            if not isinstance(item, str):
                return f"variable {name} must be text, a number or true/false"
            if len(item) > MAX_VALUE_CHARS:
                return f"variable {name} is longer than {MAX_VALUE_CHARS} characters"
        return None
    return f"{key!r} is not a run setting; use one of {', '.join(KEYS)}"


def check_block(block, where: str, *, complete: bool = False) -> str | None:
    """Why a global or flow block is wrong, or None."""
    if not isinstance(block, dict):
        return f"{where} must be an object"
    for key, value in block.items():
        problem = check_value(key, value)
        if problem:
            return f"{where}: {problem}"
    if complete:
        missing = [k for k in KEYS if k not in block]
        if missing:
            return f"{where}: missing {', '.join(missing)}"
    return None


def check_document(doc) -> str | None:
    if not isinstance(doc, dict):
        return "the file must hold a JSON object"
    unknown = set(doc) - {"version", "global", "flows"}
    if unknown:
        return f"unknown top-level key {sorted(unknown)[0]!r}; use version, global and flows"
    if doc.get("version", VERSION) != VERSION:
        return f"version {doc.get('version')!r} is not supported; this Stepper reads {VERSION}"
    problem = check_block(doc.get("global", {}), "global")
    if problem:
        return problem
    flows = doc.get("flows", {})
    if not isinstance(flows, dict):
        return "flows must be an object of flow name: settings"
    for name, block in flows.items():
        if not isinstance(name, str) or not _FLOW.fullmatch(name):
            return f"flows: {name!r} is not a flow name"
        problem = check_block(block, f"flows.{name}")
        if problem:
            return problem
    return None


# ── read ─────────────────────────────────────────────────────────────────────

def _empty() -> dict:
    return {"version": VERSION, "global": {}, "flows": {}}


def load(stepper_root: Path | None = None) -> dict:
    """
    The document, normalised to {"version", "global", "flows"}; the empty
    document when there is no file. Raises RunSettingsError, never drops.
    """
    from stepper.bootstrap.project import NoProject
    try:
        path = settings_path(stepper_root)
    except NoProject:
        return _empty()     # nowhere to keep settings: the built-in defaults apply
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return _empty()
    except (OSError, UnicodeDecodeError) as exc:
        raise RunSettingsError(f"{path} cannot be read: {exc}") from exc
    try:
        doc = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise RunSettingsError(f"{path} is not valid JSON: {exc}") from exc
    problem = check_document(doc)
    if problem:
        raise RunSettingsError(f"{path}: {problem}")
    return {"version": VERSION, "global": dict(doc.get("global", {})),
            "flows": {k: dict(v) for k, v in doc.get("flows", {}).items()}}


def global_settings(doc: dict) -> dict:
    """Built-in defaults with the global block over them."""
    merged = {**DEFAULTS, **doc.get("global", {})}
    merged["variables"] = {**DEFAULTS["variables"], **doc.get("global", {}).get("variables", {})}
    return merged


def resolve(name: str, per_run: dict | None = None, *, doc: dict | None = None,
            stepper_root: Path | None = None) -> tuple[dict, dict]:
    """
    (options, sources) for running `name`. `options` holds every key of
    DEFAULTS; `sources[key]` is the layer it came from — "default",
    "global", "flow" or "run" — and `sources["variables"]` maps each variable
    name to its layer. `per_run` is validated like any block.
    """
    if doc is None:
        doc = load(stepper_root)
    if per_run:
        problem = check_block(per_run, "this run")
        if problem:
            raise RunSettingsError(problem)
    layers = (("global", doc.get("global", {})),
              ("flow", doc.get("flows", {}).get(name, {})),
              ("run", per_run or {}))
    options = {k: v for k, v in DEFAULTS.items() if k != "variables"}
    sources: dict = {k: "default" for k in options}
    variables: dict = {}
    var_sources: dict = {}
    for layer, block in layers:
        for key, value in block.items():
            if key == "variables":
                for var, item in value.items():
                    variables[var] = item
                    var_sources[var] = layer
            else:
                options[key] = value
                sources[key] = layer
    options["variables"] = variables
    sources["variables"] = var_sources
    return options, sources


def run_kwargs(options: dict) -> dict:
    """The keyword arguments agent_api.start_run / run_flow take, from resolve()."""
    return {
        "show": bool(options["show"]),
        "viewport": options["viewport"] or None,
        "heal": options["heal"],
        "heal_cache": options["heal_cache"],
        "video": options["video"],
        "slow_mo_ms": options["slow_mo_ms"],
        "screenshots": options["screenshots"],
        "variables": dict(options["variables"]) or None,
    }


# ── write ────────────────────────────────────────────────────────────────────

def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{secrets.token_hex(3)}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def edit(change, *, stepper_root: Path | None = None, reset: bool = False) -> dict:
    """
    Load, apply `change(doc) -> doc`, validate, write. The only writer.
    `reset` starts from the empty document instead of the file, so a file
    that no longer loads can still be replaced.
    """
    from stepper.bootstrap.project import NoProject
    try:
        root = settings_root(stepper_root)
    except NoProject as exc:
        raise RunSettingsError(str(exc)) from exc
    if not root.is_dir():
        raise RunSettingsError(f"folder {root} does not exist; nothing was written")
    lock = root / "run_settings.lock"
    try:
        handle = run_lock.hold_waiting(lock, LOCK_WAIT_S)
    except TimeoutError as exc:
        raise RunSettingsError(f"another Stepper process is changing {FILE_NAME} "
                               f"({lock} is held); try again in a moment") from exc
    except OSError as exc:
        raise RunSettingsError(f"cannot lock {lock}: {exc}") from exc
    try:
        path = root / FILE_NAME
        doc = change(_empty() if reset else load(root))
        problem = check_document(doc)
        if problem:
            raise RunSettingsError(problem)
        doc = {"version": VERSION, "global": doc.get("global", {}),
               "flows": {k: v for k, v in sorted(doc.get("flows", {}).items()) if v}}
        _write_atomic(path, json.dumps(doc, indent=2) + "\n")
        return doc
    finally:
        run_lock.release(handle)


def save_global(block: dict, *, stepper_root: Path | None = None) -> dict:
    """Replace the global block. Keys equal to the built-in default are dropped."""
    problem = check_block(block, "global")
    if problem:
        raise RunSettingsError(problem)
    sparse = {k: v for k, v in block.items() if v != DEFAULTS[k]}

    def change(doc):
        doc["global"] = sparse
        return doc
    return edit(change, stepper_root=stepper_root)


def save_flow(name: str, block: dict, *, stepper_root: Path | None = None) -> dict:
    """
    Replace one flow's override block with the keys whose value differs
    from what the flow would get without it (global over defaults); an
    empty result removes the override.
    """
    if not isinstance(name, str) or not _FLOW.fullmatch(name):
        raise RunSettingsError(f"{name!r} is not a flow name")
    problem = check_block(block, f"flows.{name}")
    if problem:
        raise RunSettingsError(problem)

    def change(doc):
        base = global_settings(doc)
        sparse = {}
        for key, value in block.items():
            if key == "variables":
                extra = {k: v for k, v in value.items() if base["variables"].get(k, object()) != v}
                if extra:
                    sparse["variables"] = extra
            elif value != base[key]:
                sparse[key] = value
        doc["flows"][name] = sparse
        return doc
    return edit(change, stepper_root=stepper_root)


def clear_flow(name: str, *, stepper_root: Path | None = None) -> dict:
    """Drop one flow's override; nothing to drop is not an error."""
    def change(doc):
        doc["flows"].pop(name, None)
        return doc
    return edit(change, stepper_root=stepper_root)


def reset(*, stepper_root: Path | None = None) -> dict:
    """Write the empty document: every flow back to the built-in defaults."""
    return edit(lambda doc: doc, stepper_root=stepper_root, reset=True)
