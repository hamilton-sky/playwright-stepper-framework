"""
domains/db/actions.py — The db domain's three actions.

Like domains/noop/, these subclass `ActionStrategy` rather than `GlueAction`:
`GlueAction` exists to enforce resolver and behaviour injection into POMs, and
this domain has no POMs because it has no selectors. `page` here is the
sqlite3.Connection SqliteSession handed over, and `resolver` is the
NullResolver every domain gets when it asks for nothing better.

Three actions, split the way the engine's own are (see
.claude/rules/design-patterns.md): one that acts, one that records into the
context, one that checks.

    db_execute       runs a statement       — changes state, commits
    db_query         reads one value        — stores it under a context key
    db_assert_count  counts rows            — reports a fact, passes or fails

**SQL values are bound, never interpolated.** `extra.params` is passed to
sqlite3 as parameters; a workflow cannot build a query by pasting a context
value into the SQL string, and nothing here does it on the workflow's behalf.
That is a correctness rule before it is a safety one — a stored value of
`O'Brien` interpolated into a string breaks the query, while bound it is simply
a value — but it is both, and the framework should not hand anyone the sharp
version.

`{{name}}` inside a param reads a value an earlier step stored — see
domains/db/params.py, which also explains why an unresolved one fails the step
rather than passing through.
"""

from __future__ import annotations

import logging

from stepper.engine.interfaces import (
    ActionStrategy, ExecutionContext, StepConfig, StepResult,
)
from stepper.engine.glue.base_page_module import PageModule
from stepper.domains.db.params import resolve_params
from stepper.engine.params import Param

logger = logging.getLogger(__name__)


def statements_in(sql: str) -> int:
    """
    How many statements `sql` holds, read the way sqlite3 splits them: a `;`
    inside a quoted string, a quoted name or a comment does not end one, and a
    trailing `;` does not start another. sqlite3 refuses more than one per
    execute ("You can only execute one statement at a time"), so `validate`
    says so before a run reaches it.
    """
    count, i, n, body = 0, 0, len(sql), False
    while i < n:
        c = sql[i]
        if c in "'\"`[":
            close = "]" if c == "[" else c
            j = sql.find(close, i + 1)
            while j != -1 and close != "]" and sql[j + 1:j + 2] == close:
                j = sql.find(close, j + 2)            # a doubled quote is an escaped one
            i, body = (n if j == -1 else j + 1), True
        elif sql.startswith("--", i):
            j = sql.find("\n", i)
            i = n if j == -1 else j + 1
        elif sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            i = n if j == -1 else j + 2
        elif c == ";":
            count, body, i = count + body, False, i + 1
        else:
            body = body or not c.isspace()
            i += 1
    return count + body


def _one_statement(sql) -> str | None:
    n = statements_in(sql) if isinstance(sql, str) else 1
    return None if n == 1 else f"holds {n} statements; sqlite3 runs one per step"


def _counts(sql) -> str | None:
    if isinstance(sql, str) and "count(" not in sql.lower().replace(" ", ""):
        return ("has no COUNT(...): db_assert_count compares the first column of the "
                "first row, so SELECT * compares whatever that column holds")
    return None


def _sql_param(**kw) -> Param:
    return Param("sql", "sql", required=True, doc="One SQL statement, with ? for each value.",
                 rule=_one_statement, rule_doc="be exactly one statement — split the rest "
                                               "into steps of their own", **kw)


def _params_param() -> Param:
    return Param("params", "sql_params", default=[],
                 doc="Values bound to the ? placeholders. A {{name}} reads the context; "
                     "an unresolved one fails the step.")


def _sql(step: StepConfig) -> str:
    return str(step.extra.get("sql", "")).strip()


class DbActions(PageModule):
    """The whole of the db domain's action surface."""

    action_prefix = "db"
    domain = "db"

    class DbExecuteAction(ActionStrategy):
        """Run a statement that changes the database, and commit it.

        CREATE TABLE, INSERT, UPDATE, DELETE — one statement per step, each
        value a ? bound from extra.params.
        """

        action_name = "db_execute"
        params = (
            _sql_param(),
            _params_param(),
        )
        example = {"action": "db_execute", "description": "Add a book",
                   "extra": {"sql": "INSERT INTO books(title) VALUES (?)", "params": ["Dune"]}}
        read_only   = False

        async def _execute(self, page, step: StepConfig, resolver,
                           context: ExecutionContext,
                           behaviour=None) -> StepResult:
            sql = _sql(step)
            if not sql:
                return StepResult(step=step, status="failed",
                                  error="db_execute: extra.sql is required")
            params, bad = resolve_params(step.extra.get("params", []), context)
            if bad:
                return StepResult(step=step, status="failed",
                                  error=f"db_execute: {bad}")
            try:
                cursor = page.execute(sql, params)
                page.commit()
            except Exception as exc:
                return StepResult(step=step, status="failed",
                                  error=f"db_execute: {type(exc).__name__}: {exc}")

            logger.info(f"db_execute: {cursor.rowcount} row(s) affected")
            return StepResult(step=step, status="passed",
                              output={"rowcount": cursor.rowcount})

    class DbQueryAction(ActionStrategy):
        """Read the first column of the first row into the execution context."""

        action_name = "db_query"
        params = (
            _sql_param(),
            _params_param(),
            Param("store_as", "context_key", required=True,
                  doc="Where the first column of the first row is stored."),
        )
        example = {"action": "db_query", "description": "Read the books",
                   "extra": {"sql": "SELECT title FROM books", "store_as": "books"}}
        read_only   = True           # safe inside ParallelAction

        async def _execute(self, page, step: StepConfig, resolver,
                           context: ExecutionContext,
                           behaviour=None) -> StepResult:
            sql = _sql(step)
            key = step.extra.get("store_as", "")
            if not sql or not key:
                return StepResult(
                    step=step, status="failed",
                    error="db_query: extra.sql and extra.store_as are required")
            params, bad = resolve_params(step.extra.get("params", []), context)
            if bad:
                return StepResult(step=step, status="failed",
                                  error=f"db_query: {bad}")
            try:
                row = page.execute(sql, params).fetchone()
            except Exception as exc:
                return StepResult(step=step, status="failed",
                                  error=f"db_query: {type(exc).__name__}: {exc}")

            if row is None:
                return StepResult(step=step, status="failed",
                                  error=f"db_query: no rows for {sql!r}")

            value = row[0]
            # set_count keeps integers where the numeric `when` predicates can
            # read them; anything else is stored as-is.
            if isinstance(value, int) and not isinstance(value, bool):
                context.set_count(key, value)
            else:
                context.store(key, value)
            logger.info(f"db_query: {key}={value!r}")
            return StepResult(step=step, status="passed", output={key: value})

    class DbAssertCountAction(ActionStrategy):
        """Count rows and compare against extra.expected."""

        action_name = "db_assert_count"
        params = (
            Param("sql", "sql", required=True,
                  doc="One SQL statement whose first column is the count, with ? for "
                      "each value: SELECT COUNT(*) FROM ...",
                  rule=_counts, rule_severity="warning",
                  rule_doc="use SELECT COUNT(*) ... — the first column is what is compared"),
            _params_param(),
            Param("expected", "int", required=True,
                  doc="The number the query's first column must hold."),
        )
        example = {"action": "db_assert_count", "description": "One book stored",
                   "extra": {"sql": "SELECT COUNT(*) FROM books", "expected": 1}}
        read_only   = True

        async def _execute(self, page, step: StepConfig, resolver,
                           context: ExecutionContext,
                           behaviour=None) -> StepResult:
            sql = _sql(step)
            if not sql or "expected" not in step.extra:
                return StepResult(
                    step=step, status="failed",
                    error="db_assert_count: extra.sql and extra.expected are required")
            params, bad = resolve_params(step.extra.get("params", []), context)
            if bad:
                return StepResult(step=step, status="failed",
                                  error=f"db_assert_count: {bad}")
            try:
                row = page.execute(sql, params).fetchone()
            except Exception as exc:
                return StepResult(step=step, status="failed",
                                  error=f"db_assert_count: {type(exc).__name__}: {exc}")

            actual   = 0 if row is None else int(row[0])
            expected = int(step.extra["expected"])
            if actual != expected:
                msg = f"db_assert_count FAILED: expected {expected}, got {actual}"
                logger.error(msg)
                return StepResult(step=step, status="failed", error=msg,
                                  output={"expected": expected, "actual": actual})

            logger.info(f"✓ db_assert_count: {actual} == {expected}")
            return StepResult(step=step, status="passed",
                              output={"expected": expected, "actual": actual})

    @classmethod
    def register(cls, registry) -> None:
        cls.register_actions(registry, cls.DbExecuteAction(),
                             cls.DbQueryAction(), cls.DbAssertCountAction())


#: Deprecated name, for one release: this was `stepper.sites.db.pages.db_page.DbPage`.
DbPage = DbActions
