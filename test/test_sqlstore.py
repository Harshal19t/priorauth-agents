import sqlite3
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path

import pytest

from priorauth.heuristics import OfflineLlm
from priorauth.schemas import Referral
from priorauth.sqlstore import Db, Params, Row, SqlCaseStore
from priorauth.state import Event, IllegalTransition, State
from priorauth.store import CaseAlreadyExists, CaseNotFound, CaseStore
from priorauth.workflow import record_decision, run_until_approval

MIGRATION = Path(__file__).parent.parent / "migrations" / "0001_init.sql"


class SqliteDb:
    """Test stand-in for D1: the same SQL on an in-memory SQLite database."""

    def __init__(self) -> None:
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = lambda cur, row: {
            col[0]: value for col, value in zip(cur.description, row, strict=True)
        }
        self.conn.executescript(MIGRATION.read_text())

    async def fetch_one(self, sql: str, params: Params = ()) -> Row | None:
        return self.conn.execute(sql, tuple(params)).fetchone()

    async def fetch_all(self, sql: str, params: Params = ()) -> list[Row]:
        return self.conn.execute(sql, tuple(params)).fetchall()

    async def execute(self, sql: str, params: Params = ()) -> int:
        with self.conn:
            return self.conn.execute(sql, tuple(params)).rowcount

    async def batch(self, statements: Sequence[tuple[str, Params]]) -> list[int]:
        with self.conn:  # one transaction: all or nothing
            return [self.conn.execute(sql, tuple(p)).rowcount for sql, p in statements]


class RacyDb(SqliteDb):
    """Runs a hook right after the case is first read, to simulate a rival request."""

    def __init__(self) -> None:
        super().__init__()
        self.hook: Callable[[], Awaitable[object]] | None = None

    async def fetch_one(self, sql: str, params: Params = ()) -> Row | None:
        row = await super().fetch_one(sql, params)
        if self.hook is not None and "FROM cases" in sql:
            hook, self.hook = self.hook, None
            await hook()
        return row


def make_store(db: Db | None = None) -> SqlCaseStore:
    return SqlCaseStore(db or SqliteDb())


async def to_awaiting(store: CaseStore, case_id: str = "c1") -> None:
    await store.create(case_id)
    for event in [
        Event.INTAKE_COMPLETED,
        Event.CODING_COMPLETED,
        Event.POLICY_COMPLETED,
        Event.APPROVAL_REQUESTED,
    ]:
        await store.apply(case_id, event, actor="system")


async def test_create_and_get_round_trip() -> None:
    store = make_store()
    created = await store.create("c1")
    fetched = await store.get("c1")
    assert fetched == created and fetched.state == State.RECEIVED and fetched.data == {}


async def test_unknown_case_is_none_and_apply_fails() -> None:
    store = make_store()
    assert await store.get("nope") is None
    with pytest.raises(CaseNotFound):
        await store.apply("nope", Event.INTAKE_COMPLETED, actor="system")


async def test_creating_twice_fails() -> None:
    store = make_store()
    await store.create("c1")
    with pytest.raises(CaseAlreadyExists):
        await store.create("c1")


async def test_apply_saves_state_data_and_event() -> None:
    store = make_store()
    await store.create("c1")
    await store.apply(
        "c1", Event.INTAKE_COMPLETED, actor="system", data={"intake": {"a": [1, None]}}
    )
    case = await store.apply("c1", Event.CODING_COMPLETED, actor="system", detail="cpt=72148")
    assert case.state == State.CODED
    saved = await store.get("c1")
    assert saved is not None and saved.data == {"intake": {"a": [1, None]}}
    events = await store.history("c1")
    assert [e.to_state for e in events] == [State.INTAKE_DONE, State.CODED]
    assert events[1].detail == "cpt=72148" and events[0].detail is None


async def test_illegal_move_changes_nothing() -> None:
    store = make_store()
    await store.create("c1")
    with pytest.raises(IllegalTransition):
        await store.apply("c1", Event.REVIEWER_APPROVED, actor="dr_smith")
    case = await store.get("c1")
    assert case is not None and case.state == State.RECEIVED
    assert await store.history("c1") == []


async def test_an_actor_is_required() -> None:
    store = make_store()
    await store.create("c1")
    with pytest.raises(ValueError):
        await store.apply("c1", Event.INTAKE_COMPLETED, actor="")


async def test_history_is_ordered_and_separate_per_case() -> None:
    store = make_store()
    await to_awaiting(store, "c1")
    await store.create("c2")
    await store.apply("c2", Event.INTAKE_COMPLETED, actor="system")
    assert len(await store.history("c1")) == 4
    assert len(await store.history("c2")) == 1


async def test_two_reviewers_at_once_only_one_decision_wins() -> None:
    db = RacyDb()
    store = make_store(db)
    await to_awaiting(store)

    async def rival_approves() -> None:
        await store.apply("c1", Event.REVIEWER_APPROVED, actor="dr_jones")

    db.hook = rival_approves  # dr_jones approves while dr_smith's request is in flight
    with pytest.raises(IllegalTransition):
        await store.apply("c1", Event.REVIEWER_APPROVED, actor="dr_smith")

    approvals = [e for e in await store.history("c1") if e.event == Event.REVIEWER_APPROVED]
    assert len(approvals) == 1 and approvals[0].actor == "dr_jones"


async def test_the_database_itself_refuses_to_edit_or_delete_the_audit_log() -> None:
    db = SqliteDb()
    store = make_store(db)
    await to_awaiting(store)
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        db.conn.execute("UPDATE events SET actor = 'someone_else'")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        db.conn.execute("DELETE FROM events")


async def test_whole_workflow_runs_on_the_sql_store() -> None:
    store = make_store()
    await store.create("c1")
    referral = Referral(
        patient_ref="P-1",
        payer="TestPayer",
        requested_service="lumbar MRI",
        clinical_notes="Low back pain for 8 weeks. Tried physical therapy. No red flags.",
    )
    case = await run_until_approval(store, OfflineLlm(), "c1", referral)
    assert case.state == State.AWAITING_APPROVAL
    await record_decision(store, "c1", "dr_smith", approved=True, note="ok")
    saved = await store.get("c1")
    assert saved is not None and saved.state == State.APPROVED
    assert saved.data["policy"]["decision"] == "likely_approve"  # type: ignore[index]
    assert saved.data["reviewer"] == "dr_smith"


def test_sql_store_satisfies_the_contract() -> None:
    store: CaseStore = make_store()
    assert store is not None