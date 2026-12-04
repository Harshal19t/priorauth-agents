"""Where cases are kept, and the append-only log of every change.

CaseStore is the contract. InMemoryStore is the version used in tests; a
Cloudflare D1 version will follow the same contract later.

The one rule: state changes only through apply(), which checks the move is
legal, saves the new state and data, and records an event, all together.
If any part fails, nothing changes.
"""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Protocol

from priorauth.state import Event, State, transition


class CaseNotFound(Exception):
    pass


class CaseAlreadyExists(Exception):
    pass


@dataclass(frozen=True)
class Case:
    id: str
    state: State
    data: dict[str, object] = field(default_factory=dict)  # step outputs, reviewer note, error
    created_at: str = ""
    updated_at: str = ""


@dataclass(frozen=True)
class CaseEvent:
    case_id: str
    event: Event
    from_state: State
    to_state: State
    actor: str  # "system" or the reviewer's name
    at: str
    detail: str | None = None


class CaseStore(Protocol):
    async def create(self, case_id: str) -> Case: ...

    async def get(self, case_id: str) -> Case | None: ...

    async def apply(
        self,
        case_id: str,
        event: Event,
        actor: str,
        detail: str | None = None,
        data: dict[str, object] | None = None,
    ) -> Case: ...

    async def history(self, case_id: str) -> list[CaseEvent]: ...


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class InMemoryStore:
    def __init__(self, clock: Callable[[], str] = _utc_now) -> None:
        self._clock = clock
        self._cases: dict[str, Case] = {}
        self._events: list[CaseEvent] = []

    async def create(self, case_id: str) -> Case:
        if case_id in self._cases:
            raise CaseAlreadyExists(case_id)
        now = self._clock()
        case = Case(id=case_id, state=State.RECEIVED, created_at=now, updated_at=now)
        self._cases[case_id] = case
        return case

    async def get(self, case_id: str) -> Case | None:
        return self._cases.get(case_id)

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
        case = self._cases.get(case_id)
        if case is None:
            raise CaseNotFound(case_id)

        new_state = transition(case.state, event)  # raises IllegalTransition, changes nothing
        now = self._clock()
        updated = replace(
            case, state=new_state, data={**case.data, **(data or {})}, updated_at=now
        )
        self._cases[case_id] = updated
        self._events.append(
            CaseEvent(
                case_id=case_id,
                event=event,
                from_state=case.state,
                to_state=new_state,
                actor=actor,
                at=now,
                detail=detail,
            )
        )
        return updated

    async def history(self, case_id: str) -> list[CaseEvent]:
        return [e for e in self._events if e.case_id == case_id]