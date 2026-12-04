"""A CaseStore backed by SQL (Cloudflare D1 in production, sqlite3 in tests).

Db is the tiny contract this store needs from a database. The D1 adapter
will implement it later; tests use sqlite3.

Two people acting on one case at once is handled with optimistic
concurrency: the UPDATE only succeeds if the case is still in the state we
read, and the audit event is only written if the UPDATE succeeded. If we
lose the race we read again and re-check the move.
"""

import json
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Protocol

from priorauth.state import Event, State, transition
from priorauth.store import (
    Case,
    CaseAlreadyExists,
    CaseEvent,
    CaseNotFound,
    _utc_now,
)

Params = Sequence[object]
Row = dict[str, object]


class ConcurrentUpdate(Exception):
    """The case kept changing underneath us; give up instead of looping forever."""


class Db(Protocol):
    async def fetch_one(self, sql: str, params: Params = ()) -> Row | None: ...

    async def fetch_all(self, sql: str, params: Params = ()) -> list[Row]: ...

    async def execute(self, sql: str, params: Params = ()) -> int:
        """Run one statement; return the number of rows it changed."""
        ...

    async def batch(self, statements: Sequence[tuple[str, Params]]) -> list[int]:
        """Run statements all-or-nothing; return rows changed by each."""
        ...


_MAX_ATTEMPTS = 3


def _case_from_row(row: Row) -> Case:
    return Case(
        id=str(row["id"]),
        state=State(str(row["state"])),
        data=json.loads(str(row["data"])),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


class SqlCaseStore:
    def __init__(self, db: Db, clock: Callable[[], str] = _utc_now) -> None:
        self._db = db
        self._clock = clock

    async def create(self, case_id: str) -> Case:
        now = self._clock()
        changed = await self._db.execute(
            "INSERT INTO cases (id, state, data, created_at, updated_at) "
            "VALUES (?, ?, '{}', ?, ?) ON CONFLICT(id) DO NOTHING",
            (case_id, State.RECEIVED.value, now, now),
        )
        if changed != 1:
            raise CaseAlreadyExists(case_id)
        return Case(id=case_id, state=State.RECEIVED, created_at=now, updated_at=now)

    async def get(self, case_id: str) -> Case | None:
        row = await self._db.fetch_one("SELECT * FROM cases WHERE id = ?", (case_id,))
        return _case_from_row(row) if row else None

    async def apply(
        self,
        case_id: str,
        event: Event,
        actor: str,
        detail: str | None = None,
        data: dict[str, object] | None = None,
    ) -> Case:
        if not actor.strip():
            raise ValueError("every change needs an actor for the audit log")

        for _ in range(_MAX_ATTEMPTS):
            case = await self.get(case_id)
            if case is None:
                raise CaseNotFound(case_id)

            new_state = transition(case.state, event)  # raises IllegalTransition
            now = self._clock()
            new_data = {**case.data, **(data or {})}

            changed = await self._db.batch(
                [
                    # Only succeeds if nobody changed the case since we read it.
                    (
                        (
                            "UPDATE cases SET state = ?, data = ?, updated_at = ? "
                            "WHERE id = ? AND state = ?"
                        ),
                        (new_state.value, json.dumps(new_data), now, case_id, case.state.value),
                    ),
                    # Only written if the UPDATE above really changed a row.
                    (
                        (
                            "INSERT INTO events "
                            "(case_id, event, from_state, to_state, actor, at, detail) "
                            "SELECT ?, ?, ?, ?, ?, ?, ? WHERE changes() = 1"
                        ),
                        (
                            case_id,
                            event.value,
                            case.state.value,
                            new_state.value,
                            actor,
                            now,
                            detail,
                        ),
                    ),
                ]
            )
            if changed[0] == 1:
                return replace(case, state=new_state, data=new_data, updated_at=now)
            # Lost the race: loop, re-read, and re-check that the move is still legal.
        raise ConcurrentUpdate(case_id)

    async def history(self, case_id: str) -> list[CaseEvent]:
        rows = await self._db.fetch_all(
            "SELECT * FROM events WHERE case_id = ? ORDER BY seq", (case_id,)
        )
        return [
            CaseEvent(
                case_id=str(r["case_id"]),
                event=Event(str(r["event"])),
                from_state=State(str(r["from_state"])),
                to_state=State(str(r["to_state"])),
                actor=str(r["actor"]),
                at=str(r["at"]),
                detail=None if r["detail"] is None else str(r["detail"]),
            )
            for r in rows
        ]