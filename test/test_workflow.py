import pytest

from priorauth.agents import run_intake
from priorauth.heuristics import OfflineLlm
from priorauth.llm import LlmRequest
from priorauth.schemas import Referral
from priorauth.state import Event, IllegalTransition, State
from priorauth.store import CaseNotFound, InMemoryStore
from priorauth.workflow import expire_if_waiting, record_decision, run_until_approval

SECRET = "PATIENT-SECRET-123"
GOOD_NOTE = "Low back pain for 8 weeks. Tried physical therapy and ibuprofen. No red flags."


class CountingLlm:
    """Wraps the offline model and counts calls per task."""

    def __init__(self) -> None:
        self.calls: dict[str, int] = {"intake": 0, "coding": 0}
        self._inner = OfflineLlm()

    async def generate_json(self, req: LlmRequest) -> object:
        self.calls[req.task] += 1
        return await self._inner.generate_json(req)


class GarbageLlm:
    async def generate_json(self, req: LlmRequest) -> object:
        return "not json"


def referral(notes: str = GOOD_NOTE, service: str = "lumbar MRI") -> Referral:
    return Referral(
        patient_ref="P-1", payer="TestPayer", requested_service=service, clinical_notes=notes
    )


async def new_case(store: InMemoryStore, case_id: str = "c1") -> None:
    await store.create(case_id)


async def test_happy_path_stops_at_awaiting_approval() -> None:
    store = InMemoryStore()
    await new_case(store)
    case = await run_until_approval(store, CountingLlm(), "c1", referral())
    assert case.state == State.AWAITING_APPROVAL
    assert {"intake", "coding", "policy"} <= set(case.data)
    states = [e.to_state for e in await store.history("c1")]
    assert states == [
        State.INTAKE_DONE,
        State.CODED,
        State.POLICY_CHECKED,
        State.AWAITING_APPROVAL,
    ]


async def test_every_case_waits_for_a_human_even_when_policy_says_needs_more_info() -> None:
    store = InMemoryStore()
    await new_case(store)
    notes = "Back pain 8/10 severity, patient age 52. Tried physical therapy."
    case = await run_until_approval(store, CountingLlm(), "c1", referral(notes))
    assert case.state == State.AWAITING_APPROVAL
    assert case.data["policy"]["decision"] == "needs_more_info"  # type: ignore[index]


async def test_reviewer_approval_is_recorded_with_name_and_note() -> None:
    store = InMemoryStore()
    await new_case(store)
    await run_until_approval(store, CountingLlm(), "c1", referral())
    case = await record_decision(store, "c1", "dr_smith", approved=True, note="looks right")
    assert case.state == State.APPROVED
    last = (await store.history("c1"))[-1]
    assert last.actor == "dr_smith" and last.detail == "looks right"


async def test_reviewer_rejection() -> None:
    store = InMemoryStore()
    await new_case(store)
    await run_until_approval(store, CountingLlm(), "c1", referral())
    case = await record_decision(store, "c1", "dr_smith", approved=False)
    assert case.state == State.REJECTED


async def test_bad_model_output_fails_closed_and_stops() -> None:
    store = InMemoryStore()
    await new_case(store)
    case = await run_until_approval(store, GarbageLlm(), "c1", referral())
    assert case.state == State.FAILED
    assert case.data["failed_step"] == "intake"
    last = (await store.history("c1"))[-1]
    assert last.event == Event.STEP_FAILED and last.actor == "system"


async def test_unsupported_service_fails_at_coding_and_keeps_intake() -> None:
    store = InMemoryStore()
    await new_case(store)
    case = await run_until_approval(store, CountingLlm(), "c1", referral(service="brain surgery"))
    assert case.state == State.FAILED
    assert case.data["failed_step"] == "coding"
    assert "intake" in case.data and "policy" not in case.data


async def test_resuming_after_a_crash_does_not_repeat_finished_steps() -> None:
    store = InMemoryStore()
    await new_case(store)
    first = CountingLlm()
    # Simulate a crash right after intake: run intake only, then stop.
    intake = await run_intake(first, referral())
    await store.apply(
        "c1", Event.INTAKE_COMPLETED, actor="system", data={"intake": intake.model_dump()}
    )
    assert first.calls == {"intake": 1, "coding": 0}

    second = CountingLlm()
    case = await run_until_approval(store, second, "c1", referral())
    assert case.state == State.AWAITING_APPROVAL
    assert second.calls == {"intake": 0, "coding": 1}  # intake was not paid for twice


async def test_running_twice_is_harmless() -> None:
    store = InMemoryStore()
    await new_case(store)
    llm = CountingLlm()
    await run_until_approval(store, llm, "c1", referral())
    events_before = len(await store.history("c1"))
    calls_before = dict(llm.calls)
    case = await run_until_approval(store, llm, "c1", referral())
    assert case.state == State.AWAITING_APPROVAL
    assert len(await store.history("c1")) == events_before
    assert llm.calls == calls_before


async def test_unknown_case_is_reported() -> None:
    with pytest.raises(CaseNotFound):
        await run_until_approval(InMemoryStore(), CountingLlm(), "nope", referral())


async def test_deciding_twice_is_rejected() -> None:
    store = InMemoryStore()
    await new_case(store)
    await run_until_approval(store, CountingLlm(), "c1", referral())
    await record_decision(store, "c1", "dr_smith", approved=True)
    with pytest.raises(IllegalTransition):
        await record_decision(store, "c1", "dr_jones", approved=False)


async def test_deciding_before_the_case_is_ready_is_rejected() -> None:
    store = InMemoryStore()
    await new_case(store)
    with pytest.raises(IllegalTransition):
        await record_decision(store, "c1", "dr_smith", approved=True)


async def test_timeout_expires_a_waiting_case_and_blocks_late_approval() -> None:
    store = InMemoryStore()
    await new_case(store)
    await run_until_approval(store, CountingLlm(), "c1", referral())
    case = await expire_if_waiting(store, "c1")
    assert case.state == State.EXPIRED
    with pytest.raises(IllegalTransition):
        await record_decision(store, "c1", "dr_smith", approved=True)


async def test_timeout_does_not_overwrite_a_decision_that_won_the_race() -> None:
    store = InMemoryStore()
    await new_case(store)
    await run_until_approval(store, CountingLlm(), "c1", referral())
    await record_decision(store, "c1", "dr_smith", approved=True)
    case = await expire_if_waiting(store, "c1")
    assert case.state == State.APPROVED


async def test_raw_patient_notes_are_never_stored() -> None:
    store = InMemoryStore()
    await new_case(store)
    note = f"{GOOD_NOTE} Extra detail {SECRET}."
    await run_until_approval(store, CountingLlm(), "c1", referral(note))
    case = await store.get("c1")
    assert case is not None
    stored = repr(case.data) + repr(await store.history("c1"))
    assert SECRET not in stored