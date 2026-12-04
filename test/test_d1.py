import sqlite3
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest

from priorauth.d1 import D1Db
from priorauth.sqlstore import SqlCaseStore
from priorauth.state import Event, IllegalTransition, State

MIGRATION = Path(__file__).parent.parent / "migrations" / "0001_init.sql"


class FakeStatement:
    """Mimics a D1 prepared statement, using the result shapes seen on real D1."""

    def __init__(self, db: "FakeD1", sql: str, params: tuple[Any, ...] = ()) -> None:
        self.db, self.sql, self.params = db, sql, params

    def bind(self, *params: Any) -> "FakeStatement":
        return FakeStatement(self.db, self.sql, params)

    async def first(self) -> dict[str, Any] | None:
        row = self.db.conn.execute(self.sql, self.params).fetchone()
        await self.db.after_read(self.sql)
        return row

    async def all(self) -> dict[str, Any]:
        rows = self.db.conn.execute(self.sql, self.params).fetchall()
        return {"success": True, "meta": {"changes": 0}, "results": rows}

    async def run(self) -> dict[str, Any]:
        with self.db.conn:
            changes = self.db.conn.execute(self.sql, self.params).rowcount
        return {"success": True, "meta": {"changes": changes}, "results": []}


class FakeD1:
    def __init__(self) -> None:
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = lambda cur, row: {
            col[0]: value for col, value in zip(cur.description, row, strict=True)
        }
        self.conn.executescript(MIGRATION.read_text())
        self.hook: Callable[[], Awaitable[object]] | None = None

    def prepare(self, sql: str) -> FakeStatement:
        return FakeStatement(self, sql)

    async def batch(self, statements: list[FakeStatement]) -> list[dict[str, Any]]:
        with self.conn:  # one transaction
            return [
                {
                    "success": True,
                    "meta": {"changes": self.conn.execute(s.sql, s.params).rowcount},
                    "results": [],
                }
                for s in statements
            ]

    async def after_read(self, sql: str) -> None:
        if self.hook is not None and "FROM cases" in sql:
            hook, self.hook = self.hook, None
            await hook()


def make() -> tuple[FakeD1, SqlCaseStore]:
    d1 = FakeD1()
    return d1, SqlCaseStore(D1Db(d1))


async def to_awaiting(store: SqlCaseStore) -> None:
    await store.create("c1")
    for event in [
        Event.INTAKE_COMPLETED,
        Event.CODING_COMPLETED,
        Event.POLICY_COMPLETED,
        Event.APPROVAL_REQUESTED,
    ]:
        await store.apply("c1", event, actor="system")


async def test_a_missing_row_comes_back_as_none() -> None:
    _, store = make()
    assert await store.get("nope") is None


async def test_create_apply_and_history_through_the_d1_adapter() -> None:
    _, store = make()
    await store.create("c1")
    await store.apply("c1", Event.INTAKE_COMPLETED, actor="system", data={"intake": {"n": None}})
    case = await store.get("c1")
    assert case is not None and case.state == State.INTAKE_DONE
    assert case.data == {"intake": {"n": None}}
    [event] = await store.history("c1")
    assert event.detail is None and event.actor == "system"  # None survives as NULL


async def test_an_illegal_move_leaves_no_trace() -> None:
    _, store = make()
    await store.create("c1")
    with pytest.raises(IllegalTransition):
        await store.apply("c1", Event.REVIEWER_APPROVED, actor="dr_smith")
    assert await store.history("c1") == []


async def test_two_reviewers_at_once_only_one_decision_wins_on_d1_shapes() -> None:
    d1, store = make()
    await to_awaiting(store)

    async def rival() -> None:
        await store.apply("c1", Event.REVIEWER_APPROVED, actor="dr_jones")

    d1.hook = rival
    with pytest.raises(IllegalTransition):
        await store.apply("c1", Event.REVIEWER_APPROVED, actor="dr_smith")
    approvals = [e for e in await store.history("c1") if e.event == Event.REVIEWER_APPROVED]
    assert [a.actor for a in approvals] == ["dr_jones"]