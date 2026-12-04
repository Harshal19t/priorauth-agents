import pytest

from priorauth.state import Event, IllegalTransition, State
from priorauth.store import (
    CaseAlreadyExists,
    CaseNotFound,
    CaseStore,
    InMemoryStore,
)


class FakeClock:
    """Returns 't1', 't2', ... so tests can check timestamps exactly."""

    def __init__(self) -> None:
        self.n = 0

    def __call__(self) -> str:
        self.n += 1
        return f"t{self.n}"


def make_store() -> InMemoryStore:
    return InMemoryStore(clock=FakeClock())


async def to_awaiting(store: CaseStore, case_id: str = "c1") -> None:
    await store.create(case_id)
    for event in [
        Event.INTAKE_COMPLETED,
        Event.CODING_COMPLETED,
        Event.POLICY_COMPLETED,
        Event.APPROVAL_REQUESTED,
    ]:
        await store.apply(case_id, event, actor="system")


async def test_new_case_starts_as_received() -> None:
    case = await make_store().create("c1")
    assert case.state == State.RECEIVED
    assert case.created_at == "t1"


async def test_get_returns_none_for_unknown_case() -> None:
    assert await make_store().get("nope") is None


async def test_creating_the_same_case_twice_fails() -> None:
    store = make_store()
    await store.create("c1")
    with pytest.raises(CaseAlreadyExists):
        await store.create("c1")


async def test_apply_moves_state_and_records_an_event() -> None:
    store = make_store()
    await store.create("c1")
    case = await store.apply("c1", Event.INTAKE_COMPLETED, actor="system", detail="intake ok")
    assert case.state == State.INTAKE_DONE
    [event] = await store.history("c1")
    assert (event.from_state, event.to_state) == (State.RECEIVED, State.INTAKE_DONE)
    assert event.actor == "system" and event.detail == "intake ok"


async def test_apply_saves_data_and_keeps_earlier_data() -> None:
    store = make_store()
    await store.create("c1")
    await store.apply("c1", Event.INTAKE_COMPLETED, actor="system", data={"intake": {"a": 1}})
    case = await store.apply(
        "c1", Event.CODING_COMPLETED, actor="system", data={"coding": {"cpt": "72148"}}
    )
    assert case.data == {"intake": {"a": 1}, "coding": {"cpt": "72148"}}


async def test_illegal_move_changes_nothing_and_logs_nothing() -> None:
    store = make_store()
    await store.create("c1")
    with pytest.raises(IllegalTransition):
        await store.apply("c1", Event.REVIEWER_APPROVED, actor="dr_smith")
    case = await store.get("c1")
    assert case is not None and case.state == State.RECEIVED
    assert await store.history("c1") == []


async def test_apply_to_unknown_case_fails() -> None:
    with pytest.raises(CaseNotFound):
        await make_store().apply("nope", Event.INTAKE_COMPLETED, actor="system")


async def test_an_actor_is_required() -> None:
    store = make_store()
    await store.create("c1")
    with pytest.raises(ValueError):
        await store.apply("c1", Event.INTAKE_COMPLETED, actor="  ")


async def test_double_approval_is_rejected_and_logged_once() -> None:
    store = make_store()
    await to_awaiting(store)
    await store.apply("c1", Event.REVIEWER_APPROVED, actor="dr_smith")
    with pytest.raises(IllegalTransition):
        await store.apply("c1", Event.REVIEWER_APPROVED, actor="dr_jones")
    approvals = [e for e in await store.history("c1") if e.event == Event.REVIEWER_APPROVED]
    assert len(approvals) == 1 and approvals[0].actor == "dr_smith"


async def test_history_is_ordered_and_per_case() -> None:
    store = make_store()
    await to_awaiting(store, "c1")
    await store.create("c2")
    await store.apply("c2", Event.INTAKE_COMPLETED, actor="system")
    events = await store.history("c1")
    assert [e.to_state for e in events] == [
        State.INTAKE_DONE,
        State.CODED,
        State.POLICY_CHECKED,
        State.AWAITING_APPROVAL,
    ]
    assert len(await store.history("c2")) == 1


async def test_changing_returned_history_does_not_change_the_log() -> None:
    store = make_store()
    await to_awaiting(store)
    log = await store.history("c1")
    log.clear()
    assert len(await store.history("c1")) == 4


async def test_failure_is_recorded_with_its_reason() -> None:
    store = make_store()
    await store.create("c1")
    case = await store.apply(
        "c1", Event.STEP_FAILED, actor="system", detail="intake: invalid output after retry",
        data={"error": "intake: invalid output after retry"},
    )
    assert case.state == State.FAILED
    assert case.data["error"] == "intake: invalid output after retry"


def test_in_memory_store_satisfies_the_contract() -> None:
    store: CaseStore = make_store()
    assert store is not None