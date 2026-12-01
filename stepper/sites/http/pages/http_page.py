"""
sites/http/pages/http_page.py — The http domain's four actions.

Like sites/db/, these subclass `ActionStrategy` rather than `GlueAction`: an
API has no selectors, so there is no POM to inject a resolver into. `page` here
is the HttpClient HttpSession handed over.

    http_request        sends one request     — acts; any status is an answer
    http_assert_status  checks the status     — reports a fact
    http_assert_json    checks the JSON body  — reports a fact
    http_store          copies a body value   — records into the context

**A `json` body is sent as the request body**, serialised with `json.dumps`
and `Content-Type: application/json`. Nothing from it is pasted into the URL.

**An unresolved `{{name}}` in `path` or `json` fails the step**, for the reason
sites/db/params.py gives: a literal token sent to an app and then checked
against the same literal makes the check agree with itself.

**The checks fail on the absent fact** (see .claude/rules/glue-layer.md): no
response yet, a body that is not JSON, a path that is not in the body, and a
step that names no check at all are all `failed`, never a vacuous pass.
"""

from __future__ import annotations

import json
import logging

from stepper.engine.interfaces import (
    ActionStrategy, ExecutionContext, StepConfig, StepResult,
)
from stepper.engine.pages.base_page_module import PageModule
from stepper.engine.runner.interpolation import context_lookup, names_in, resolve
from stepper.sites.http.session import NOT_JSON, HttpRequestError, base_url_problem

logger = logging.getLogger(__name__)

METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"})
CHECKS = ("equals", "contains", "length", "exists")


# ── Helpers ───────────────────────────────────────────────────────────────────

def _failed(step: StepConfig, error: str, output: dict | None = None) -> StepResult:
    logger.error(error)
    return StepResult(step=step, status="failed", error=error, output=output or {})


def _resolve(value, context: ExecutionContext, where: str) -> tuple[object, str]:
    """`value` with every `{{name}}` read from the context, or an error naming what is missing."""
    resolved, missing = resolve(value, context_lookup(context))
    if missing:
        known = names_in(context)
        return resolved, (
            f"unresolved reference(s) {missing} in {where}. "
            f"The context holds: {known or '(nothing yet)'}. "
            f"A {{{{name}}}} reads a value an earlier step stored.")
    return resolved, ""


def _remember(context: ExecutionContext, key: str, value) -> None:
    # Integers go where the numeric `when` predicates read them, as db_query does.
    if isinstance(value, int) and not isinstance(value, bool):
        context.set_count(key, value)
    else:
        context.store(key, value)


def _digits(text: str) -> bool:
    """ASCII digits only. `str.isdigit()` also accepts '²', which `int()` then refuses."""
    return text.isascii() and text.isdigit()


def _int(value) -> int | None:
    """An integer from an int or a string of digits; None for anything else, bool included."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and _digits(value.strip()):
        return int(value.strip())
    return None


def _lookup(body, path: str) -> tuple[bool, object]:
    """Walk a dot path (`items.0.title`; "" is the whole body). Returns (found, value)."""
    if path == "":
        return True, body
    node = body
    for part in path.split("."):
        if isinstance(node, dict):
            if part not in node:
                return False, None
            node = node[part]
        elif isinstance(node, list):
            if not _digits(part) or int(part) >= len(node):
                return False, None
            node = node[int(part)]
        else:
            return False, None
    return True, node


def _same(a, b) -> bool:
    """JSON equality: true is not 1, and 1 equals 1.0, at every depth."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return type(a) is type(b) and a == b


def _where(path: str) -> str:
    return "the body" if path == "" else repr(path)


def _excerpt(text: str, limit: int = 200) -> str:
    return text if len(text) <= limit else text[:limit] + "..."


def _last_json(client, action: str) -> tuple[object, str]:
    """The last response's parsed body, or an error saying why there is none."""
    last = getattr(client, "last", None)
    if last is None:
        return None, f"{action}: no request has been made yet, so there is no response to check"
    if last.body is NOT_JSON:
        return None, (f"{action}: the body of {last.method} {last.url} ({last.status}) "
                      f"is not JSON: {_excerpt(last.text)!r}")
    return last.body, ""


def _path(step: StepConfig, action: str) -> tuple[str, str]:
    path = step.extra.get("path")
    if not isinstance(path, str):
        return "", (f"{action}: extra.path is required, a dot path such as "
                    f"'items.0.title' (\"\" is the whole body)")
    return path, ""


class HttpPage(PageModule):
    """The whole of the http domain's action surface."""

    site   = "http"
    domain = "http"

    class HttpRequestAction(ActionStrategy):
        """
        Send one request to the app and keep its response for the checks.

        extra: method, path (starts with "/"), json (optional body), store_as
        (optional: stores the parsed JSON body). Any status passes; the
        assertions judge it.
        """

        action_name = "http_request"
        read_only   = False

        async def _execute(self, page, step: StepConfig, resolver,
                           context: ExecutionContext,
                           behaviour=None) -> StepResult:
            name = self.action_name
            page.last = None        # a failed step must not leave the previous answer to check

            if page.settings_error:
                return _failed(step, f"{name}: {page.settings_error}")
            problem = base_url_problem(page.base_url)
            if problem:
                return _failed(step, f"{name}: {problem}")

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

            store_as = step.extra.get("store_as")
            if store_as is not None and (not isinstance(store_as, str) or not store_as):
                return _failed(step, f"{name}: extra.store_as must be a non-empty name")

            try:
                response = page.send(method, path, body)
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
        read_only   = True

        async def _execute(self, page, step: StepConfig, resolver,
                           context: ExecutionContext,
                           behaviour=None) -> StepResult:
            name = self.action_name
            expected = _int(step.extra.get("expected"))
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
                    f"expected {expected}; body {_excerpt(last.text)!r}"), output)
            logger.info(f"✓ {name}: {last.status}")
            return StepResult(step=step, status="passed", output=output)

    class HttpAssertJsonAction(ActionStrategy):
        """
        Check one value in the last response's JSON body.

        extra: path (dot path, "" for the whole body) and exactly one of equals,
        contains (text), length (int) or exists (bool).
        """

        action_name = "http_assert_json"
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
            want = step.extra[check]
            if check == "contains" and not isinstance(want, str):
                return _failed(step, f"{name}: extra.contains must be text; got {want!r}")
            if check == "length" and (_int(want) is None or isinstance(want, str)):
                return _failed(step, f"{name}: extra.length must be an integer; got {want!r}")
            if check == "exists" and not isinstance(want, bool):
                return _failed(step, f"{name}: extra.exists must be true or false; got {want!r}")

            body, bad = _last_json(page, name)
            if bad:
                return _failed(step, bad)
            found, value = _lookup(body, path)
            output = {"path": path, check: want}

            if check == "exists":
                if found != want:
                    state = f"is there ({value!r})" if found else "is not in the body"
                    return _failed(step, f"{name} FAILED: {_where(path)} {state}, "
                                         f"expected exists={want}", output)
            elif not found:
                return _failed(step, f"{name} FAILED: {_where(path)} is not in the body "
                                     f"{_excerpt(page.last.text)!r}", output)
            elif check == "equals":
                if not _same(value, want):
                    return _failed(step, f"{name} FAILED: {_where(path)} is {value!r}, "
                                         f"expected {want!r}", output)
            elif check == "contains":
                if not isinstance(value, str):
                    return _failed(step, f"{name} FAILED: {_where(path)} is {value!r}, "
                                         f"not a string, so it cannot contain {want!r}", output)
                if want not in value:
                    return _failed(step, f"{name} FAILED: {_where(path)} is {value!r}, "
                                         f"which does not contain {want!r}", output)
            else:  # length
                if not isinstance(value, (list, dict, str)):
                    return _failed(step, f"{name} FAILED: {_where(path)} is {value!r}, "
                                         f"which has no length", output)
                if len(value) != want:
                    return _failed(step, f"{name} FAILED: {_where(path)} has length "
                                         f"{len(value)}, expected {want}", output)

            logger.info(f"✓ {name}: {_where(path)} {check} {want!r}")
            return StepResult(step=step, status="passed", output=output)

    class HttpStoreAction(ActionStrategy):
        """Copy one value from the last response's JSON body into the context."""

        action_name = "http_store"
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
            found, value = _lookup(body, path)
            if not found:
                return _failed(step, f"{name}: {_where(path)} is not in the body "
                                     f"{_excerpt(page.last.text)!r}, so nothing was stored")
            _remember(context, key, value)
            logger.info(f"{name}: {key}={value!r}")
            return StepResult(step=step, status="passed", output={key: value})

    @classmethod
    def register(cls, registry) -> None:
        cls.register_actions(registry, cls.HttpRequestAction(), cls.HttpAssertStatusAction(),
                             cls.HttpAssertJsonAction(), cls.HttpStoreAction())
