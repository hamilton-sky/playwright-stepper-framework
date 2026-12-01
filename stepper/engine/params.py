"""
engine/params.py — what an action's `extra` may hold, declared once on the action.

Every action used to read `step.extra` ad hoc inside `_execute`, and the only
record of which keys it understood was a docstring. Nothing checked a workflow
against that, so a misspelled key (`zip_code` for `zip`, `product` for
`products`) shipped the default value and the step reported whatever the
default produced. The declarations here are the single source the validator,
the catalog, the JSON Schema, the planner prompt and the book are all
generated from — and `test_action_params_declared.py` keeps them in step with
the keys `_execute` actually reads.

    class SDCheckoutAction(GlueAction):
        action_name = "sd_checkout"
        params = (
            Param("first_name", "text", doc="Shipping first name"),
            Param("zip", "text", aliases=("postal_code",), doc="Postal code"),
        )

Stdlib only: the db, http and noop domains promise no third-party imports, and
this module is imported by every action class.

A value that still holds a `{{name}}` reference is accepted for any type. It is
substituted at run time from the context, so its type is not known until then.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable


class _Missing:
    def __repr__(self) -> str:   # shows up in generated docs
        return "—"


#: The default of a Param with none. Distinct from None, which is a real default.
MISSING: Any = _Missing()


@dataclass(frozen=True)
class DataType:
    """One named datatype a param may hold: what it is, how to check it, its JSON Schema."""
    name: str
    doc: str
    schema: dict
    accepts: Callable[[Any], bool]


def _is_text(v) -> bool:
    return isinstance(v, str)


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_int_like(v) -> bool:
    if _is_int(v):
        return True
    if isinstance(v, str):
        try:
            int(v.strip())
            return True
        except ValueError:
            return False
    return False


def _is_text_list(v) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def _is_steps(v) -> bool:
    return isinstance(v, list) and all(isinstance(x, dict) for x in v)


#: Every datatype a param may declare. The catalog lists them in the book's
#: `types` chapter, so an agent sees the same names the validator reports.
TYPES: dict[str, DataType] = {t.name: t for t in (
    DataType("text", "A string.", {"type": "string"}, _is_text),
    DataType("int", "A whole number. A numeric string such as \"3\" is accepted.",
             {"anyOf": [{"type": "integer"}, {"type": "string", "pattern": r"^\s*-?\d+\s*$"}]},
             _is_int_like),
    DataType("number", "Any number.", {"type": "number"}, _is_number),
    DataType("bool", "true or false.", {"type": "boolean"},
             lambda v: isinstance(v, bool)),
    DataType("text_list", "A list of strings.",
             {"type": "array", "items": {"type": "string"}}, _is_text_list),
    DataType("text_or_list", "A string, or a list of strings.",
             {"anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]},
             lambda v: _is_text(v) or _is_text_list(v)),
    DataType("url", "An absolute URL or a path the site resolves.", {"type": "string"}, _is_text),
    DataType("path", "A file path, relative to the repository unless absolute.",
             {"type": "string"}, _is_text),
    DataType("context_key", "The name a value is stored under in the run's context. "
             "Later steps read it back as {{name}}.",
             {"type": "string", "minLength": 1}, lambda v: _is_text(v) and bool(v.strip())),
    DataType("dot_path", "A path into a JSON body, such as items.0.id. \"\" is the whole body.",
             {"type": "string"}, _is_text),
    DataType("selector", "A CSS selector. Engine actions only: a site action never takes one.",
             {"type": "string"}, _is_text),
    DataType("selector_list", "One CSS selector or a list of them. Engine actions only.",
             {"anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]},
             lambda v: _is_text(v) or _is_text_list(v)),
    DataType("sql", "One SQL statement. Values go in params, never into the text.",
             {"type": "string", "minLength": 1}, lambda v: _is_text(v) and bool(v.strip())),
    DataType("sql_params", "Values bound to the statement's ? placeholders, in order.",
             {"type": "array"}, lambda v: isinstance(v, list)),
    DataType("object", "A JSON object.", {"type": "object"}, lambda v: isinstance(v, dict)),
    DataType("text_or_object", "A string, or a JSON object.",
             {"anyOf": [{"type": "string"}, {"type": "object"}]},
             lambda v: _is_text(v) or isinstance(v, dict)),
    DataType("list", "A JSON array.", {"type": "array"}, lambda v: isinstance(v, list)),
    DataType("json", "Any JSON value.", {}, lambda v: True),
    DataType("steps", "A list of steps, each shaped like a top-level step.",
             {"type": "array", "items": {"type": "object"}}, _is_steps),
)}


@dataclass(frozen=True)
class Param:
    """
    One key an action reads from `step.extra`.

    `aliases` are other spellings `_execute` also accepts — declared rather than
    renamed, so a shipped workflow keeps working. `one_of` names a group: at
    least one param of each group must be given (assert_count needs `expected`
    or `expected_from_context`).

    `ignore_case` makes the enum match regardless of case — for an action that
    upper- or lower-cases the value itself (http_request's method). `rule` is a
    value check the type cannot express: it takes the value and returns why it
    is wrong, or None. `rule_doc` says the rule in words for the book, and
    `rule_severity` "warning" reports a likely mistake without failing the flow
    (db_assert_count's sql without a COUNT). A rule never sees a value that
    still holds a {{name}} reference.
    """
    name: str
    type: str
    required: bool = False
    default: Any = MISSING
    doc: str = ""
    enum: tuple = ()
    aliases: tuple[str, ...] = ()
    one_of: str = ""
    example: Any = MISSING
    ignore_case: bool = False
    rule: Callable[[Any], str | None] | None = field(default=None, compare=False, repr=False)
    rule_doc: str = ""
    rule_severity: str = "error"

    def __post_init__(self) -> None:
        if self.type not in TYPES:
            raise ValueError(f"Param {self.name!r}: unknown type {self.type!r}; "
                             f"one of {', '.join(sorted(TYPES))}")
        if self.rule_severity not in ("error", "warning"):
            raise ValueError(f"Param {self.name!r}: rule_severity must be error or warning")
        if self.rule is not None and not self.rule_doc:
            raise ValueError(f"Param {self.name!r}: a rule needs a rule_doc for the book")

    @property
    def names(self) -> tuple[str, ...]:
        return (self.name, *self.aliases)

    def check(self, value) -> str | None:
        """Why `value` does not fit this param, or None when it does."""
        if _holds_reference(value):
            return None
        if not TYPES[self.type].accepts(value):
            return f"must be {self.type} ({TYPES[self.type].doc.rstrip('.')}); got {_short(value)}"
        if self.enum and not self.in_enum(value):
            return f"must be one of {', '.join(map(as_json, self.enum))}; got {_short(value)}"
        return None

    def in_enum(self, value) -> bool:
        if value in self.enum and type(value) in {type(e) for e in self.enum}:
            return True
        if self.ignore_case and isinstance(value, str):
            return value.strip().upper() in {str(e).upper() for e in self.enum}
        return False

    def check_rule(self, value) -> str | None:
        """Why `value` breaks this param's rule, or None. Only for a value check() accepted."""
        if self.rule is None or _holds_reference(value):
            return None
        return self.rule(value)

    def json_schema(self) -> dict:
        schema = dict(TYPES[self.type].schema)
        if self.enum and not self.ignore_case:
            schema = {"enum": list(self.enum)}
        elif self.enum:
            # JSON Schema has no case-insensitive enum; list both spellings.
            schema = {"enum": list(dict.fromkeys(
                [*self.enum, *(str(e).lower() for e in self.enum)]))}
        if self.doc:
            schema["description"] = self.doc
        if self.default is not MISSING:
            schema["default"] = self.default
        return {"anyOf": [schema, {"type": "string", "pattern": r"\{\{.+\}\}"}]}

    def to_dict(self) -> dict:
        out: dict = {"name": self.name, "type": self.type, "required": self.required}
        if self.default is not MISSING:
            out["default"] = self.default
        if self.doc:
            out["doc"] = self.doc
        if self.enum:
            out["enum"] = list(self.enum)
        if self.aliases:
            out["aliases"] = list(self.aliases)
        if self.one_of:
            out["one_of"] = self.one_of
        if self.example is not MISSING:
            out["example"] = self.example
        if self.ignore_case:
            out["ignore_case"] = True
        if self.rule_doc:
            out["rule"] = self.rule_doc
            if self.rule_severity != "error":
                out["rule_severity"] = self.rule_severity
        return out


def _holds_reference(value) -> bool:
    if isinstance(value, str):
        return "{{" in value and "}}" in value
    return False


def as_json(value) -> str:
    """A value as it is written in a workflow: true, not True; "GET", not 'GET'."""
    import json
    try:
        return json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return repr(value)


def _short(value, limit: int = 60) -> str:
    text = as_json(value)
    return text if len(text) <= limit else text[:limit - 1] + "…"


#: Top-level step fields every action understands. They are StepRunner's or the
#: step's own, never an action's `extra`.
STEP_FIELDS: dict[str, str] = {
    "action":              "The block to run: a registered action name.",
    "description":         "What the step does, in words. Required: logs, reports, the "
                           "resolver's fallbacks and the healer all read it.",
    "url":                 "A URL, for the actions that navigate or check one.",
    "element":             "An element cfg {role, name, label, placeholder, text, id, css, xpath}. "
                           "Engine actions only — a site action never takes one.",
    "input_value":         "The text to type, for fill.",
    "value":               "Old spelling of input_value.",
    "wait_for":            "A selector or URL fragment to wait for, for wait.",
    "extra":               "The action's own parameters. See its params.",
    "when":                "A condition; the step is skipped when it is false.",
    "retry":               "Times to retry a failed step. Default 0.",
    "retry_delay_ms":      "Delay between retries. Default 1000.",
    "continue_on_failure": "Keep going after this step fails. Default false.",
    "skip_screenshot":     "Do not take the automatic screenshot.",
    "heal":                "false opts this step out of self-healing.",
    "heal_assert":         "What a successful heal must leave true, e.g. {url_contains}.",
    "domain":              "Optional. The domain the action acts on, written by the flow "
                           "tools for readability; validate fails if it is not the action's own.",
}

#: Keys that name a selector. A site action that receives one is breaking the
#: three-layer contract: selectors live in POM Locators, never in a flow.
SELECTOR_KEYS: frozenset[str] = frozenset({
    "css", "xpath", "selector", "selectors", "locator",
})


def params_of(action) -> tuple[Param, ...] | None:
    """The params an action declares, or None if it has not declared any yet."""
    return getattr(action, "params", None)


def find_param(params: tuple[Param, ...], key: str) -> Param | None:
    for p in params:
        if key in p.names:
            return p
    return None
