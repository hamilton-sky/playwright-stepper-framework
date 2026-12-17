"""
Which values in a flow look like secrets, and the masked copy of a flow.

A run saves the flow it ran to reports/<run>/flow.json, after `--vars` and
`{{variables}}` were filled in. A password a flow reads from a variable is then
a literal in that file, so the snapshot is masked before it is written. The UI
uses the same rule to mask the flow files it shows.

A value is a secret when it is a string and
  - its key names one (password, token, api_key, cookie, ...), at any depth; or
  - the value is a fill input, or its description or element hints that
    `input_value` belongs to a password field.
A value that is only a `{{variable}}` reference is never masked: it is a name.

The mask hides a value from a shared screen and a screenshot. It is not access
control: anyone who can open the UI can open the flow file.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import json
import logging
import re

from poms.shared.diagnostics import FORM_VALUE_MASK as MASK
from stepper.engine.runner.interpolation import REFERENCE

_STATUSES = ("passed", "failed", "skipped", "warned", "healed", "broken")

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
        return parent.get("action") == "fill" or bool(_PASSWORD_HINT.search(hint))
    return key == "value" and parent is not None and parent.get("action") == "fill"


def masked(value):
    """A copy of `value` with every secret replaced by MASK. The input is not changed."""
    if isinstance(value, dict):
        return {k: MASK if is_secret(k, v, value) else masked(v) for k, v in value.items()}
    if isinstance(value, list):
        return [masked(v) for v in value]
    return value


_active_values: ContextVar[set[str] | None] = ContextVar("form_values", default=None)


def current_values() -> set[str] | None:
    return _active_values.get()


@contextmanager
def form_scope(values: set[str]):
    token = _active_values.set(values)
    try:
        yield
    finally:
        _active_values.reset(token)


def register_form_value(value) -> None:
    values = current_values()
    if values is not None and isinstance(value, str) and value:
        values.add(value)


def register_form_fields(data) -> None:
    """Find concrete secret fields, including input values in nested steps."""
    if isinstance(data, dict):
        for key, value in data.items():
            if is_secret(key, value, data):
                register_form_value(value)
            else:
                register_form_fields(value)
    elif isinstance(data, list):
        for value in data:
            register_form_fields(value)


_form_context_keys: ContextVar[frozenset[str]] = ContextVar(
    "form_context_keys", default=frozenset(),
)


def _form_references(data):
    if isinstance(data, dict):
        for key, value in data.items():
            if isinstance(value, str):
                # is_secret normally excludes bare references from masking.
                # Classify the field with a concrete placeholder instead.
                if "{{" in value and is_secret(key, "value", data):
                    yield from REFERENCE.findall(value)
            else:
                yield from _form_references(value)
    elif isinstance(data, list):
        for value in data:
            yield from _form_references(value)


@contextmanager
def form_context_scope(snapshots, context):
    """Track context names consumed by this plan and its nested forms."""
    keys = _form_context_keys.get().union(_form_references(snapshots))
    token = _form_context_keys.set(keys)
    try:
        for key in keys:
            if key in context:
                register_context_value(key, context.get(key))
        yield
    finally:
        _form_context_keys.reset(token)


def register_context_value(key: str, value) -> None:
    if key in _form_context_keys.get():
        _register_data(value)


def _register_data(value) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            register_form_value(key)
            _register_data(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _register_data(item)
    else:
        register_form_value(value)


def context_value_for_log(key: str, value):
    """Render only the value argument of a context producer's diagnostic."""
    if key in _form_context_keys.get() and current_values() is not None:
        return MASK
    return value


def redact_text(text: str, *, data: bool = False, description: bool = False) -> str:
    """Mask explicit value slots in diagnostics and value occurrences in data."""
    values = current_values()
    if not values:
        return text

    forms = set()
    contextual = set()
    for value in values:
        escaped = {
            value, repr(value)[1:-1], json.dumps(value)[1:-1],
            json.dumps(value, ensure_ascii=False)[1:-1],
        }
        if data or (description and len(value) >= 8) or text in escaped:
            forms.update(escaped)
        else:
            contextual.update(escaped)

    def pattern(strings: set[str]) -> str:
        return "|".join(re.escape(value) for value in sorted(strings, key=len, reverse=True))

    patterns = [pattern(forms)] if forms else []
    if contextual:
        value = pattern(contextual)
        # These slots cover legacy rendered diagnostics. Code that owns a
        # value argument masks it before formatting, regardless of wording.
        patterns.extend((
            rf"""(?<=fill\(")(?:{value})(?=")""",
            rf"""(?<=fill\(')(?:{value})(?=')""",
            rf"""(?<=attempted ")(?:{value})(?=")""",
            rf"""(?<=attempted ')(?:{value})(?=')""",
            rf"""(?<=attempted )(?:{value})(?=$|[\s,;])""",
            rf"""(?<=with ")(?:{value})(?=")""",
            rf"""(?<=with ')(?:{value})(?=')""",
            rf"""(?<=value=")(?:{value})(?=")""",
            rf"""(?<=value=')(?:{value})(?=')""",
            rf"""(?<=value=)(?:{value})(?=$|[\s,;])""",
        ))
    return re.sub("|".join(patterns), MASK, text) if patterns else text


# These predicates carry field contents. The rest of the selector identifies the target.
_VALUE_PREDICATE = re.compile(
    r'''(\[\s*@?(?:value|data-[\w-]+)\s*[~|^$*]?=\s*)("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s\]]+)''',
    re.IGNORECASE,
)


def redact_element(element):
    """Copy a locator for display, masking form data in value comparisons."""
    display = masked(element)
    if isinstance(display, dict):
        for key, value in display.items():
            if key in ("css", "xpath", "selector") and isinstance(value, str):
                display[key] = _VALUE_PREDICATE.sub(
                    lambda match: match[1] + redact_text(match[2], data=True),
                    value,
                )
            elif isinstance(value, dict):
                display[key] = redact_element(value)
    return display


def redact_output(value, *, data: bool = False):
    """Sanitize a copy while keeping report schema keys and status labels."""
    if isinstance(value, dict):
        output = {}
        for key, item in value.items():
            label = redact_text(key, data=True) if data and isinstance(key, str) else key
            if label != key:
                suffix = 2
                base = label
                while label in value or label in output:
                    label = f"{base} ({suffix})"
                    suffix += 1
            if not data and (
                key in ("action", "domain", "source", "method")
                or (key == "status" and item in _STATUSES)
            ):
                output[label] = item
            elif not data and key in ("element", "healed_element"):
                output[label] = redact_element(item)
            elif not data and key in ("description", "name") and isinstance(item, str):
                output[label] = (
                    item if item == value.get("action") else redact_text(item, description=True)
                )
            else:
                output[label] = redact_output(
                    item, data=data or key in ("output", "extra", "run_options", "input_value"),
                )
        return output
    if isinstance(value, (list, tuple)):
        return [redact_output(item, data=data) for item in value]
    if isinstance(value, str):
        return redact_text(value, data=data)
    return value


class RedactingFormatter(logging.Formatter):
    def __init__(self, formatter: logging.Formatter | None = None):
        super().__init__()
        self._formatter = formatter or logging.Formatter()

    def format(self, record: logging.LogRecord) -> str:
        return redact_text(self._formatter.format(record))
