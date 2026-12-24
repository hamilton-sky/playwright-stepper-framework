"""
What the flow editor's page needs from a flow file: its text with secrets hidden,
the real values to put back, and a check of the text as it is typed.

A secret is shown as a numbered mask, `"•••••••• 1"`, so a step can move while
it is edited and still get its own value back. static/flow_editor.js puts the
values back before it checks or saves, and only under the key each came from.
save_flow refuses a flow that still holds a mask.
"""
from __future__ import annotations

import json
import re

from stepper.engine.reporter.redact import MASK, is_secret

_STEP = re.compile(r"^steps\[(\d+)\]")


def hide_secrets(flow) -> tuple[object, dict[str, dict]]:
    """A copy of `flow` with numbered masks, and {mask: {"key", "value"}} to undo them."""
    masks: dict[str, dict] = {}

    def walk(value):
        if isinstance(value, dict):
            out = {}
            for k, v in value.items():
                if is_secret(k, v, value):
                    token = f"{MASK} {len(masks) + 1}"
                    masks[token] = {"key": k, "value": v}
                    out[k] = token
                else:
                    out[k] = walk(v)
            return out
        if isinstance(value, list):
            return [walk(v) for v in value]
        return value

    return walk(flow), masks


def draft_text(flow) -> str:
    """The flow laid out the way save_flow writes it."""
    return json.dumps(flow, indent=2, ensure_ascii=False)


def check_text(text: str) -> dict:
    """
    {"ok", "line", "problems": [{"text", "step", "severity"}]} for the editor's text.
    `line` is where the JSON breaks, 1-based; `step` is the 0-based step at fault.
    """
    from stepper import agent_api

    try:
        flow = json.loads(text)
    except json.JSONDecodeError as exc:
        return {"ok": False, "line": exc.lineno, "problems": [
            {"text": exc.msg, "step": None, "severity": "error"}]}
    if not isinstance(flow, dict) or not isinstance(flow.get("steps"), list):
        return {"ok": False, "line": None, "problems": [
            {"text": 'a flow is an object with a "steps" list', "step": None, "severity": "error"}]}
    got = agent_api.validate_flow(flow)
    problems = []
    for issue in [*got["errors"], *got["warnings"]]:
        at = _STEP.match(issue.get("path") or "")
        problems.append({"text": issue["message"], "step": int(at[1]) if at else None,
                         "severity": issue["severity"]})
    return {"ok": got["ok"], "line": None, "problems": problems}


def free_name(name: str, taken) -> str:
    """A name for a copy of `name` that no flow has yet, within the 64 characters allowed."""
    base = f"{name[:55]}_copy"
    n, new = 2, base
    while new in taken:
        new = f"{base}_{n}"
        n += 1
    return new
