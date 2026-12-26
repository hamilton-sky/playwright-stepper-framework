"""
domains/http/actions.py — The http domain's four actions.

Like domains/db/, these subclass `ActionStrategy` rather than `GlueAction`: an
API has no selectors, so there is no POM to inject a resolver into. `page` here
is the HttpClient HttpSession handed over.

    http_request        sends one request     — acts; any status is an answer
    http_assert_status  checks the status     — reports a fact
    http_assert_json    checks the JSON body  — reports a fact
    http_store          copies a body value   — records into the context

**A `json` body is sent as the request body**, serialised with `json.dumps`
and `Content-Type: application/json`. Nothing from it is pasted into the URL.

**An unresolved `{{name}}` in `path` or `json` fails the step**, for the reason
domains/db/params.py gives: a literal token sent to an app and then checked
against the same literal makes the check agree with itself.

**The checks fail on the absent fact** (see .claude/rules/glue-layer.md): no
response yet, a body that is not JSON, a path that is not in the body, and a
step that names no check at all are all `failed`, never a vacuous pass.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass

from stepper.engine.interfaces import (
    ActionStrategy, ExecutionContext, StepConfig, StepResult,
)
from stepper.engine.glue.base_page_module import PageModule
from stepper.engine.runner.interpolation import resolve_strict
from stepper.domains.http.json_path import as_int, lookup, same
from stepper.domains.http.session import NOT_JSON, HttpRequestError
from stepper.engine.params import Param
from stepper.engine.reporter.redact import context_value_for_log


logger = logging.getLogger(__name__)

METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"})


# ── Helpers ───────────────────────────────────────────────────────────────────

def _path_rule(path) -> str | None:
    """What _execute refuses in a path, said before the run. {{name}} is checked there."""
    if not isinstance(path, str):
        return None
    if not path.startswith("/"):
        return f"must start with '/' (it is appended to the base URL); got {path!r}"
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in path):
        return f"must not contain whitespace or control characters; got {path!r}"
    return None


def _failed(step: StepConfig, error: str, output: dict | None = None) -> StepResult:
    logger.error(error)
    return StepResult(step=step, status="failed", error=error, output=output or {})


def _resolve(value, context: ExecutionContext, where: str) -> tuple[object, str]:
    """`value` with every `{{name}}` read from the context, or an error naming what is missing."""
    return resolve_strict(value, context, where=where)


def _remember(context: ExecutionContext, key: str, value) -> None:
    # Integers go where the numeric `when` predicates read them, as db_query does.
    if isinstance(value, int) and not isinstance(value, bool):
        context.set_count(key, value)
    else:
        context.store(key, value)


def _where(path: str) -> str:
    return "the body" if path == "" else repr(path)


def _excerpt(text: str, limit: int = 200) -> str:
    return text if len(text) <= limit else text[:limit] + "..."


def _is_private(client) -> bool:
    """Whether an error may not repeat what the app answered (protected mode)."""
    return getattr(client, "private", False)


def _body_note(client, before: str) -> str:
    """The start of the last answer's body for an error text, or nothing when it is private."""
    return "" if _is_private(client) else f"{before}{_excerpt(client.last.text)!r}"


def _last_json(client, action: str) -> tuple[object, str]:
    """The last response's parsed body, or an error saying why there is none."""
    last = getattr(client, "last", None)
    if last is None:
        return None, f"{action}: no request has been made yet, so there is no response to check"
    if last.body is NOT_JSON:
        return None, (f"{action}: the body of {last.method} {last.url} ({last.status}) "
                      f"is not JSON{_body_note(client, ': ')}")
    return last.body, ""


def _path(step: StepConfig, action: str) -> tuple[str, str]:
    path = step.extra.get("path")
    if not isinstance(path, str):
        return "", (f"{action}: extra.path is required, a dot path such as "
                    f"'items.0.title' (\"\" is the whole body)")
    return path, ""


# ── http_assert_json's checks ─────────────────────────────────────────────────
#
# One entry per check, so a new one is a row here rather than another branch
# in the action. `judge` returns why the value fails, or "" when it holds; it
# is called with the value only when `needs_value` (the action has already
# failed a path that is not in the body), and always for `exists`.

@dataclass(frozen=True)
class _Check:
    accepts: Callable[[object], bool]           # is extra.<check> well-formed
    expects: str                                # ... and if not, what it must be
    judge: Callable[[bool, object, object], str]
    needs_value: bool = True


def _judge_equals(found, value, want) -> str:
    return "" if same(value, want) else f"is {value!r}, expected {want!r}"


def _judge_contains(found, value, want) -> str:
    if not isinstance(value, str):
        return f"is {value!r}, not a string, so it cannot contain {want!r}"
    return "" if want in value else f"is {value!r}, which does not contain {want!r}"


def _judge_length(found, value, want) -> str:
    if not isinstance(value, (list, dict, str)):
        return f"is {value!r}, which has no length"
    return "" if len(value) == want else f"has length {len(value)}, expected {want}"


def _judge_exists(found, value, want) -> str:
    if found == want:
        return ""
    state = f"is there ({value!r})" if found else "is not in the body"
    return f"{state}, expected exists={want}"


CHECKS: dict[str, _Check] = {
    "equals":   _Check(lambda w: True, "any JSON value", _judge_equals),
    "contains": _Check(lambda w: isinstance(w, str), "text", _judge_contains),
    "length":   _Check(lambda w: isinstance(w, int) and not isinstance(w, bool),
                       "an integer", _judge_length),
    "exists":   _Check(lambda w: isinstance(w, bool), "true or false", _judge_exists,
                       needs_value=False),
}


def _headers(step: StepConfig, context: ExecutionContext) -> tuple[dict[str, str], str]:
    """
    extra.headers, resolved, or an error. Names and values must be text; a
    value may hold a `{{name}}` (a token an earlier step stored), and neither
    may carry a line break, which would let a value forge another header.
    """
    raw = step.extra.get("headers")
    if raw is None:
        return {}, ""
    if not isinstance(raw, dict) or not all(
            isinstance(k, str) and k and isinstance(v, str) for k, v in raw.items()):
        return {}, f"extra.headers must map header names to text values; got {raw!r}"
    resolved, bad = _resolve(raw, context, "extra.headers")
    if bad:
        return {}, bad
    headers = {k: str(v) for k, v in resolved.items()}
    for k, v in headers.items():
        if any(c in k for c in "\r\n:") or any(c in v for c in "\r\n"):
            return {}, f"extra.headers: {k!r} has a line break (or a ':' in its name)"
    return headers, ""


class HttpActions(PageModule):
    """The whole of the http domain's action surface."""

    action_prefix = "http"
    domain = "http"

    class HttpRequestAction(ActionStrategy):
        """
        Send one request to the app and keep its response for the checks.

        extra: method, path (starts with "/"), json (optional body), headers
        (optional: name → value, added to the defaults), store_as (optional:
        stores the parsed JSON body). Any status passes; the assertions judge it.
        """

        action_name = "http_request"
        params = (
            Param("method", "text", required=True,
                  enum=("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"),
                  ignore_case=True, doc="The HTTP method."),
            Param("path", "text", required=True, doc="Starts with /; joined to STEPPER_HTTP_BASE_URL.",
                  rule=_path_rule, rule_doc="start with / and hold no whitespace, "
                                            "e.g. /todos/1?done=true"),
            Param("json", "json", doc="The request body, sent as JSON."),
            Param("headers", "object", doc="Extra request headers; values may hold {{name}}."),
            Param("store_as", "context_key", doc="Also store the parsed body under this name."),
        )
        example = {"action": "http_request", "description": "Create a todo",
                   "extra": {"method": "POST", "path": "/todos", "json": {"title": "milk"}}}
        read_only   = False

        async def _execute(self, page, step: StepConfig, resolver,
                           context: ExecutionContext,
                           behaviour=None) -> StepResult:
            name = self.action_name
            page.last = None        # a failed step must not leave the previous answer to check

            # The client judged its settings and base URL once, when it was built.
            if page.settings_error:
                return _failed(step, f"{name}: {page.settings_error}")

            method = step.extra.get("method")
            if not isinstance(method, str) or method.strip().upper() not in METHODS:
                return _failed(step, f"{name}: extra.method must be one of "
                                     f"{', '.join(sorted(METHODS))}; got {method!r}")
            method = method.strip().upper()

            raw_path = step.extra.get("path")
            if not isinstance(raw_path, str):
                return _failed(step, f"{name}: extra.path must be a string "
                                     f"starting with '/'; got {raw_path!r}")
            path, bad = _resolve(raw_path, context, "extra.path")
            if bad:
                return _failed(step, f"{name}: {bad}")
            path = str(path)
            if not path.startswith("/"):
                return _failed(step, f"{name}: extra.path must start with '/' "
                                     f"(it is appended to the base URL); got {path!r}")
            if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in path):
                return _failed(step, f"{name}: extra.path must not contain whitespace "
                                     f"or control characters; got {path!r}")

            body = None
            if "json" in step.extra:
                value, bad = _resolve(step.extra["json"], context, "extra.json")
                if bad:
                    return _failed(step, f"{name}: {bad}")
                try:
                    body = json.dumps(value, allow_nan=False).encode("utf-8")
                except (TypeError, ValueError) as exc:
                    return _failed(step, f"{name}: extra.json is not JSON: {exc}")

            headers, bad = _headers(step, context)
            if bad:
                return _failed(step, f"{name}: {bad}")

            store_as = step.extra.get("store_as")
            if store_as is not None and (not isinstance(store_as, str) or not store_as):
                return _failed(step, f"{name}: extra.store_as must be a non-empty name")

            try:
                response = page.send(method, path, body, headers=headers)
            except HttpRequestError as exc:
                return _failed(step, f"{name}: {exc}")

            output = {"status": response.status, "url": response.url}
            if store_as:
                if not response.is_json:
                    return _failed(step, (
                        f"{name}: store_as={store_as!r} needs a JSON body, but "
                        f"{method} {response.url} ({response.status}) answered "
                        f"{_excerpt(response.text)!r}"), output)
                _remember(context, store_as, response.body)
                output[store_as] = response.body
            return StepResult(step=step, status="passed", output=output)

    class HttpAssertStatusAction(ActionStrategy):
        """Check that the last response has the expected status code."""

        action_name = "http_assert_status"
        params = (
            Param("expected", "int", required=True, doc="The status code expected."),
        )
        example = {"action": "http_assert_status", "description": "Created",
                   "extra": {"expected": 201}}
        read_only   = True

        async def _execute(self, page, step: StepConfig, resolver,
                           context: ExecutionContext,
                           behaviour=None) -> StepResult:
            name = self.action_name
            expected = as_int(step.extra.get("expected"))
            if expected is None:
                return _failed(step, f"{name}: extra.expected must be an integer status; "
                                     f"got {step.extra.get('expected')!r}")
            last = getattr(page, "last", None)
            if last is None:
                return _failed(step, f"{name}: no request has been made yet, "
                                     f"so there is no status to check")
            output = {"expected": expected, "actual": last.status}
            if last.status != expected:
                return _failed(step, (
                    f"{name} FAILED: {last.method} {last.url} answered {last.status}, "
                    f"expected {expected}{_body_note(page, '; body ')}"), output)
            logger.info(f"✓ {name}: {last.status}")
            return StepResult(step=step, status="passed", output=output)

    class HttpAssertJsonAction(ActionStrategy):
        """
        Check one value in the last response's JSON body.

        extra: path (dot path, "" for the whole body) and exactly one of equals,
        contains (text), length (int) or exists (bool).
        """

        action_name = "http_assert_json"
        params = (
            Param("path", "dot_path", required=True, doc="Where in the body; \"\" is the whole body."),
            Param("equals", "json", one_of="check", doc="The value must equal this."),
            Param("contains", "text", one_of="check", doc="The text must contain this."),
            Param("length", "int", one_of="check", doc="The list or text has this length."),
            Param("exists", "bool", one_of="check", doc="The path is (true) or is not (false) there."),
        )
        example = {"action": "http_assert_json", "description": "The title came back",
                   "extra": {"path": "title", "equals": "milk"}}
        read_only   = True

        async def _execute(self, page, step: StepConfig, resolver,
                           context: ExecutionContext,
                           behaviour=None) -> StepResult:
            name = self.action_name
            path, bad = _path(step, name)
            if bad:
                return _failed(step, bad)
            given = [c for c in CHECKS if c in step.extra]
            if len(given) != 1:
                return _failed(step, f"{name}: give exactly one of {', '.join(CHECKS)}; "
                                     f"got {given or 'none'}")
            check = given[0]
            rule = CHECKS[check]
            want = step.extra[check]
            if not rule.accepts(want):
                return _failed(step, f"{name}: extra.{check} must be {rule.expects}; "
                                     f"got {want!r}")

            body, bad = _last_json(page, name)
            if bad:
                return _failed(step, bad)
            found, value = lookup(body, path)
            output = {"path": path, check: want}

            if rule.needs_value and not found:
                return _failed(step, f"{name} FAILED: {_where(path)} is not in the body"
                                     f"{_body_note(page, ' ')}", output)
            problem = rule.judge(found, value, want)
            if problem and _is_private(page):
                problem = f"does not pass the check {check} {want!r}"
            if problem:
                return _failed(step, f"{name} FAILED: {_where(path)} {problem}", output)

            logger.info(f"✓ {name}: {_where(path)} {check} {want!r}")
            return StepResult(step=step, status="passed", output=output)

    class HttpStoreAction(ActionStrategy):
        """Copy one value from the last response's JSON body into the context."""

        action_name = "http_store"
        params = (
            Param("path", "dot_path", required=True, doc="Where in the last body."),
            Param("store_as", "context_key", required=True, doc="Where the value is stored."),
        )
        example = {"action": "http_store", "description": "Keep the new id",
                   "extra": {"path": "id", "store_as": "todo_id"}}
        read_only   = True

        async def _execute(self, page, step: StepConfig, resolver,
                           context: ExecutionContext,
                           behaviour=None) -> StepResult:
            name = self.action_name
            path, bad = _path(step, name)
            if bad:
                return _failed(step, bad)
            key = step.extra.get("store_as")
            if not isinstance(key, str) or not key:
                return _failed(step, f"{name}: extra.store_as must be a non-empty name")

            body, bad = _last_json(page, name)
            if bad:
                return _failed(step, bad)
            found, value = lookup(body, path)
            if not found:
                return _failed(step, f"{name}: {_where(path)} is not in the body "
                                     f"{_excerpt(page.last.text)!r}, so nothing was stored")
            _remember(context, key, value)
            logger.info("%s: %s=%r", name, key, context_value_for_log(key, value))
            return StepResult(step=step, status="passed", output={key: value})

    @classmethod
    def register(cls, registry) -> None:
        cls.register_actions(registry, cls.HttpRequestAction(), cls.HttpAssertStatusAction(),
                             cls.HttpAssertJsonAction(), cls.HttpStoreAction())
