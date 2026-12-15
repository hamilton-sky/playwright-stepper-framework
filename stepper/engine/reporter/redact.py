"""
Which values in a flow look like secrets, and the masked copy of a flow.

A run saves the flow it ran to reports/<run>/flow.json, after `--vars` and
`{{variables}}` were filled in. A password a flow reads from a variable is then
a literal in that file, so the snapshot is masked before it is written. The UI
uses the same rule to mask the flow files it shows.

A value is a secret when it is a string and
  - its key names one (password, token, api_key, cookie, ...), at any depth; or
  - its key is `input_value` and the step's description or element mentions a
    password: `{"action": "fill", "input_value": "secret_sauce"}` on the
    password field has no secret-looking key of its own.
A value that is only a `{{variable}}` reference is never masked: it is a name.

The mask hides a value from a shared screen and a screenshot. It is not access
control: anyone who can open the UI can open the flow file.
"""
from __future__ import annotations

import json
import re

MASK = "••••••••"

_SECRET_KEY = re.compile(
    r"(^|_|-)(pass(word)?|passwd|pwd|secret|token|api[-_]?key|auth(orization)?|cookie|"
    r"session|credentials?|private[-_]?key)($|_|-)", re.IGNORECASE)
_PASSWORD_HINT = re.compile(r"pass(word)?|passwd|pwd", re.IGNORECASE)
_ONLY_VAR = re.compile(r"^\s*\{\{\s*[\w.]+\s*\}\}\s*$")


def is_secret(key, value, parent: dict | None = None) -> bool:
    """Whether `parent[key] = value` should be shown masked."""
    if not isinstance(value, str) or _ONLY_VAR.match(value):
        return False
    if _SECRET_KEY.search(str(key)):
        return True
    if key == "input_value" and isinstance(parent, dict):
        hint = f"{parent.get('description') or ''} {json.dumps(parent.get('element') or {})}"
        return bool(_PASSWORD_HINT.search(hint))
    return False


def masked(value):
    """A copy of `value` with every secret replaced by MASK. The input is not changed."""
    if isinstance(value, dict):
        return {k: MASK if is_secret(k, v, value) else masked(v) for k, v in value.items()}
    if isinstance(value, list):
        return [masked(v) for v in value]
    return value
