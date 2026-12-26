"""
Run settings in the UI: reading the settings form, and the view each field
shows — its value and the layer it came from. No routes here; app.py has them.

One form, two modes:

- "run" (the Run settings dialog): every field starts on "inherit" (""),
  which keeps the flow's own value. Only a field the user changes becomes a
  This-run value. That is also what makes one dialog work for several flows.
- "global" (the Settings page): every field holds a value.
"""
from __future__ import annotations

import json

from stepper import run_settings as rs

#: (value, label). "default" is the session's own size, stored as "".
VIEWPORTS = (
    ("default", "Desktop 1280×800"),
    ("1440x900", "Large desktop 1440×900"),
    ("768x1024@mobile", "Tablet 768×1024"),
    ("390x844@mobile", "Phone 390×844"),
)
#: The Run settings dialog's extra viewport choice: one run per size, `SIZES`.
#: Only for a run, never saved: run_settings.json holds one viewport.
EVERY_SIZE = "every-size"
SIZES = ("phone", "tablet", "desktop")
LAYER_LABELS = {"default": "Built-in", "global": "Global", "flow": "This flow",
                "run": "This run", "mixed": "Per flow"}


class FormError(ValueError):
    """The settings form holds a value that cannot be used."""


def describe(key: str, value) -> str:
    """A value as the UI says it."""
    if key == "show":
        return "Shown" if value else "Hidden"
    if key == "viewport":
        for v, label in VIEWPORTS:
            if (v == "default" and not value) or v == value:
                return label
        return str(value)
    if key == "heal":
        return "Off" if not value else f"{value} attempt{'s' if value > 1 else ''}"
    if key in ("heal_cache", "video"):
        return "On" if value else "Off"
    if key == "slow_mo_ms":
        return "Site default" if value is None else f"{value} ms"
    if key == "screenshots":
        return "Every step" if value == "every" else "Failures only"
    if key == "variables":
        return ", ".join(f"{k}={v}" for k, v in value.items()) or "None"
    return str(value)


def every_size(fields: list[tuple[str, str]]) -> bool:
    """Whether the dialog asks for a run at each of `SIZES`. A custom size wins, as in `parse`."""
    form = dict(reversed(fields))
    return form.get("viewport") == EVERY_SIZE and not form.get("viewport_custom", "").strip()


def check_opens_browser(names: list[str], root) -> None:
    """Refuse the three sizes for a flow that opens no browser, before anything is queued."""
    from stepper import agent_api

    root = root or agent_api._STEPPER_ROOT
    for name in names:
        path, err = agent_api._find_flow(name, root)
        if not err and "web" not in agent_api._domains(agent_api._load(path) or {}):
            raise FormError(f"Viewport: {name} opens no browser, so it has no screen sizes")


def parse(fields: list[tuple[str, str]], mode: str) -> dict:
    """
    A settings block from posted form fields. In "run" mode a field left on
    "" is not in the block. Raises FormError naming the field.
    """
    form = {}
    for key, value in fields:
        form.setdefault(key, value.strip())
    inherit = mode == "run"
    block: dict = {}

    def flag(key, label):
        value = form.get(key, "")
        if value == "" and inherit:
            return
        if value not in ("0", "1"):
            raise FormError(f"{label}: choose one of the options")
        block[key] = value == "1"

    flag("show", "Browser")
    flag("heal_cache", "Heal cache")
    flag("video", "Record video")

    viewport = form.get("viewport_custom") or form.get("viewport", "")
    if (viewport or not inherit) and not (inherit and viewport == EVERY_SIZE):
        block["viewport"] = "" if viewport == "default" else viewport

    heal = form.get("heal", "")
    if heal or not inherit:
        try:
            block["heal"] = int(heal)
        except ValueError:
            raise FormError(f"Healing: choose 0 to {rs.MAX_HEAL}") from None

    slow = form.get("slow_mo_ms", "")
    if slow:
        try:
            block["slow_mo_ms"] = int(slow)
        except ValueError:
            raise FormError("Slow motion: a whole number of milliseconds") from None
    elif not inherit:
        block["slow_mo_ms"] = None

    shots = form.get("screenshots", "")
    if shots or not inherit:
        block["screenshots"] = shots

    text = form.get("variables", "")
    if text:
        try:
            variables = json.loads(text)
        except ValueError as exc:
            raise FormError(f"Variables: not valid JSON ({exc.msg})") from None
        if not isinstance(variables, dict):
            raise FormError('Variables: a JSON object such as {"query": "Dune"}')
        block["variables"] = variables
    elif not inherit:
        block["variables"] = {}

    for key, value in block.items():
        problem = rs.check_value(key, value)
        if problem:
            raise FormError(problem)
    return block


def run_fields(names: list[str], doc: dict) -> dict:
    """
    For the Run settings dialog: per key, what the selected flows would get
    if nothing is changed — {"value", "text", "source"}, where source is a
    layer, or "mixed" when the flows differ (text then lists them).
    """
    resolved = {n: rs.resolve(n, doc=doc) for n in names}
    out = {}
    for key in rs.KEYS:
        if key == "variables":
            continue
        values = {n: resolved[n][0][key] for n in names}
        sources = {n: resolved[n][1][key] for n in names}
        first = names[0]
        if all(v == values[first] for v in values.values()):
            out[key] = {"value": values[first], "text": describe(key, values[first]),
                        "source": sources[first] if len(set(sources.values())) == 1 else "mixed"}
        else:
            out[key] = {"value": None, "source": "mixed",
                        "text": " · ".join(f"{n}: {describe(key, v)}" for n, v in values.items())}
    variables = []
    for n in names:
        opts, srcs = resolved[n]
        for k, v in opts["variables"].items():
            variables.append({"flow": n, "name": k, "value": v,
                              "source": srcs["variables"].get(k, "default")})
    out["variables"] = variables
    return out


def global_fields(doc: dict) -> dict:
    """For the Settings page: the global value of each key and whether it is the built-in one."""
    merged = rs.global_settings(doc)
    g = doc.get("global", {})
    return {key: {"value": merged[key], "text": describe(key, merged[key]),
                  "source": "global" if key in g else "default",
                  "builtin": describe(key, rs.DEFAULTS[key])}
            for key in rs.KEYS}


def overrides(doc: dict) -> dict[str, list[dict]]:
    """Per flow with its own settings: [{"key", "text"}], for chips."""
    names = {"show": "Browser", "viewport": "Viewport", "heal": "Healing",
             "heal_cache": "Heal cache", "video": "Video", "slow_mo_ms": "Slow motion",
             "screenshots": "Screenshots", "variables": "Variables"}
    return {flow: [{"key": names[k], "text": describe(k, v)} for k, v in block.items()]
            for flow, block in sorted(doc.get("flows", {}).items()) if block}


def options_line(options: dict | None) -> str:
    """metadata.json's run_options as one line for the Run page."""
    if not options:
        return ""
    parts = ["browser shown"] if options.get("show") else []
    if options.get("viewport"):
        parts.append(str(options["viewport"]))
    if options.get("heal"):
        parts.append(f"heal {options['heal']}" + ("" if options.get("heal_cache", True)
                                                  else ", no cache"))
    if options.get("video"):
        parts.append("video")
    if options.get("slow_mo_ms"):
        parts.append(f"slow-mo {options['slow_mo_ms']} ms")
    if options.get("screenshots") == "failures":
        parts.append("screenshots on failures only")
    return " · ".join(parts) or ""
