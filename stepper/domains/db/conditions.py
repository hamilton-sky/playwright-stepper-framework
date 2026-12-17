"""
domains/db/conditions.py — the db domain's `when` vocabulary.

    { "db_row_exists": { "sql": "SELECT 1 FROM sightings WHERE name = ?",
                         "params": ["Dune"] } }

M3 made conditions domain-tagged and routed: `ConditionRegistry` stores the
domain beside each evaluator and `evaluate()` looks the matching session up in
the run's SessionSet. Until M6 the only tagged conditions were the browser's,
so nothing ever exercised a *second* domain's — which is how the composition
bug this condition found survived M3, M4 and M5. See docs/mixed-domain-plan.md.

Query and parameter errors propagate to dispatch, including through negation.
"""

from __future__ import annotations

import logging
from contextlib import closing

from stepper.engine.runner.when_eval import (
    ConditionRegistry, check_condition_text, core_conditions,
)
from stepper.domains.db.params import resolve_params

logger = logging.getLogger(__name__)

def _check_query(spec, allow_references: bool) -> str | None:
    sql = spec.get("sql") if isinstance(spec, dict) else spec
    if check_condition_text(sql, allow_references):
        return "needs a non-empty SQL string"
    return None


async def db_row_exists(session, spec, context) -> bool:
    """
    True when a read-only query returns at least one row.

    `params` go through the same context resolution the actions use, so a
    clause can be guarded on a value an earlier step scraped.
    """
    if isinstance(spec, str):
        spec = {"sql": spec}
    sql = spec["sql"].strip()
    params, bad = resolve_params(spec.get("params", []), context)
    if bad:
        raise ValueError(bad)
    # Keep pending writes and temporary tables visible on the active session.
    query_only = session.execute("PRAGMA query_only").fetchone()[0]
    session.execute("PRAGMA query_only = ON")
    try:
        with closing(session.execute(sql, params)) as cursor:
            result = cursor.fetchone() is not None
    finally:
        session.execute("PRAGMA query_only = ON" if query_only else "PRAGMA query_only = OFF")
    logger.debug("when.db_row_exists → %s", result)
    return result


def db_conditions() -> ConditionRegistry:
    """Core plus the one that needs a connection."""
    return core_conditions().register("db_row_exists", db_row_exists, domain="db", check=_check_query)
