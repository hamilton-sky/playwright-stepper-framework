from contextlib import closing
import sqlite3

import pytest

from stepper.domains.db.conditions import db_conditions
from stepper.engine.interfaces import ExecutionContext


@pytest.fixture
def connection():
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        db.execute("CREATE TEMP TABLE marker (value INTEGER)")
        db.execute("INSERT INTO marker VALUES (1)")
        yield db


@pytest.mark.parametrize("query_only", [0, 1])
async def test_guard_reads_existing_session_and_preserves_its_settings(connection, query_only):
    if query_only:
        connection.execute("PRAGMA query_only = ON")
    context = ExecutionContext()
    context.set_count("expected", 2)
    conditions = db_conditions()

    assert await conditions.evaluate(
        {"db_row_exists": "SELECT 1 FROM marker"}, context, connection,
    )
    assert await conditions.evaluate({"db_row_exists": {
        "sql": ("WITH RECURSIVE counts(n) AS ("
                "SELECT value FROM marker UNION ALL SELECT n + 1 FROM counts WHERE n < 2"
                ") SELECT n FROM counts WHERE n = :expected"),
        "params": {"expected": "{{expected}}"},
    }}, context, connection)
    assert not await conditions.evaluate({"db_row_exists": {
        "sql": "SELECT 1 FROM marker WHERE value = ?",
        "params": [2],
    }}, context, connection)
    assert connection.execute("PRAGMA query_only").fetchone()[0] == query_only
    assert connection.in_transaction
    if not query_only:
        connection.execute("UPDATE marker SET value = 2")


@pytest.mark.parametrize("statement", [
    "UPDATE marker SET value = 2",
    "WITH candidate AS (SELECT 2) UPDATE marker SET value = (SELECT * FROM candidate)",
])
async def test_guard_refuses_changes_and_leaves_connection_usable(connection, statement):
    guard = {"db_row_exists": statement}

    with pytest.raises(sqlite3.OperationalError, match="readonly database"):
        await db_conditions().evaluate({"not": guard}, ExecutionContext(), connection)

    assert connection.in_transaction
    assert connection.execute("SELECT value FROM marker").fetchone()["value"] == 1
    assert connection.execute("PRAGMA query_only").fetchone()[0] == 0
    connection.execute("UPDATE marker SET value = 2")
