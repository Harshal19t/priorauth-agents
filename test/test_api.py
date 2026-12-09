from typing import Any

import pytest

from priorauth.api import create_case, get_case, post_decision
from priorauth.heuristics import OfflineLlm
from priorauth.schemas import Referral
from priorauth.state import State
from priorauth.store import InMemoryStore
from priorauth.workflow import expire_if_waiting, run_until_approval

SECRET = "PATIENT-SECRET-123"
NOTE = "Low back pain for 8 weeks. Tried physical therapy and ibuprofen. No red flags."
GOOD = {"requested_service": "lumbar MRI", "clinical_notes": NOTE}


class Recorder:
    def __init__(self, fail: bool = False) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.fail = fail

    async def start(self, case_id: str, params: dict[str, object]) -> None:
        self.calls.append((case_id, params))
        if self.fail:
            raise RuntimeError("boom")

    async def notify(self, case_id: str) -> None:
        self.calls.append((case_id,))
        if self.fail:
            raise RuntimeError("boom")


async def awaiting_case(store: InMemoryStore, case_id: str = "c1") -> None:
    await store.create(case_id)
    referral = Referral(
        patient_ref="P", payer="TestPayer", requested_service="lumbar MRI", clinical_notes=NOTE
    )
    await run_until_approval(store, OfflineLlm(), case_id, referral)


async def test_create_case_starts_the_workflow() -> None:
    store, rec = InMemoryStore(), Recorder()
    result = await create_case(store, rec.start, GOOD, new_id=lambda: "abc12345xyz")
    assert result.status == 202 and result.body == {"case_id": "abc12345xyz", "state": "RECEIVED"}
    [(case_id, params)] = rec.calls
    assert case_id == "abc12345xyz"
    assert params["case_id"] == "abc12345xyz"
    assert params["referral"]["clinical_notes"] == NOTE
    saved = await store.get("abc12345xyz")
    assert saved is not None and saved.state == State.RECEIVED


async def test_strict_payer_switch_reaches_the_workflow_and_defaults_to_off() -> None:
    store, rec = InMemoryStore(), Recorder()
    await create_case(store, rec.start, GOOD, new_id=lambda: "a" * 12)
    await create_case(store, rec.start, {**GOOD, "strict_payer": True}, new_id=lambda: "b" * 12)
    assert [c[1]["strict_payer"] for c in rec.calls] == [False, True]
    bad = await create_case(store, rec.start, {**GOOD, "strict_payer": "yes"})
    assert bad.status == 422


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"requested_service": "lumbar MRI", "clinical_notes": ""},
        {"requested_service": "lumbar MRI", "clinical_notes": "x" * 5001},
        {**GOOD, "unexpected": 1},
        "not an object",
    ],
)
async def test_bad_create_requests_are_rejected_and_start_nothing(payload: object) -> None:
    store, rec = InMemoryStore(), Recorder()
    result = await create_case(store, rec.start, payload)
    assert result.status == 422 and rec.calls == []


async def test_validation_errors_never_echo_what_was_submitted() -> None:
    bad = {"requested_service": 5, "clinical_notes": SECRET, "x": SECRET}
    result = await create_case(InMemoryStore(), Recorder().start, bad)
    assert result.status == 422 and SECRET not in repr(result.body)


async def test_failure_to_start_the_workflow_is_recorded() -> None:
    store = InMemoryStore()
    result = await create_case(store, Recorder(fail=True).start, GOOD, new_id=lambda: "c9")
    assert result.status == 502
    case = await store.get("c9")
    assert case is not None and case.state == State.FAILED
    assert (await store.history("c9"))[-1].detail == "processing did not start"


async def test_get_unknown_case_is_404() -> None:
    assert (await get_case(InMemoryStore(), "nope")).status == 404


async def test_get_case_shows_state_results_and_history_but_not_raw_notes() -> None:
    store = InMemoryStore()
    await store.create("c1")
    note = f"{NOTE} Extra {SECRET}."
    referral = Referral(
        patient_ref="P", payer="TestPayer", requested_service="lumbar MRI", clinical_notes=note
    )
    await run_until_approval(store, OfflineLlm(), "c1", referral)
    result = await get_case(store, "c1")
    assert result.status == 200 and result.body["state"] == "AWAITING_APPROVAL"
    assert {"intake", "coding", "policy"} <= set(result.body["data"])
    assert [h["to"] for h in result.body["history"]][-1] == "AWAITING_APPROVAL"
    assert SECRET not in repr(result.body)


async def test_decision_is_recorded_and_the_workflow_is_woken() -> None:
    store, rec = InMemoryStore(), Recorder()
    await awaiting_case(store)
    result = await post_decision(
        store, rec.notify, "c1", {"reviewer": "dr_smith", "approved": True, "note": "ok"}
    )
    assert result.status == 200 and result.body["state"] == "APPROVED"
    assert result.body["workflow_notified"] is True and rec.calls == [("c1",)]
    last = (await store.history("c1"))[-1]
    assert last.actor == "dr_smith" and last.detail == "ok"


async def test_a_second_decision_is_refused_and_wakes_nothing() -> None:
    store, rec = InMemoryStore(), Recorder()
    await awaiting_case(store)
    await post_decision(store, rec.notify, "c1", {"reviewer": "dr_smith", "approved": True})
    again = await post_decision(
        store, rec.notify, "c1", {"reviewer": "dr_jones", "approved": False}
    )
    assert again.status == 409 and again.body["state"] == "APPROVED"
    assert rec.calls == [("c1",)]


async def test_deciding_on_a_case_that_is_not_ready_is_409() -> None:
    store = InMemoryStore()
    await store.create("c1")
    result = await post_decision(
        store, Recorder().notify, "c1", {"reviewer": "dr_smith", "approved": True}
    )
    assert result.status == 409 and result.body["state"] == "RECEIVED"


async def test_deciding_on_an_unknown_case_is_404() -> None:
    result = await post_decision(
        InMemoryStore(), Recorder().notify, "nope", {"reviewer": "r", "approved": True}
    )
    assert result.status == 404


@pytest.mark.parametrize(
    "payload",
    [
        {"reviewer": "dr_smith", "approved": "true"},
        {"reviewer": "dr_smith", "approved": 1},
        {"reviewer": "", "approved": True},
        {"approved": True},
        {"reviewer": "dr_smith", "approved": True, "extra": 1},
    ],
)
async def test_bad_decision_requests_are_422(payload: object) -> None:
    store = InMemoryStore()
    await awaiting_case(store)
    result = await post_decision(store, Recorder().notify, "c1", payload)
    assert result.status == 422
    case = await store.get("c1")
    assert case is not None and case.state == State.AWAITING_APPROVAL


async def test_decision_stands_even_if_waking_the_workflow_fails() -> None:
    store = InMemoryStore()
    await awaiting_case(store)
    result = await post_decision(
        store, Recorder(fail=True).notify, "c1", {"reviewer": "dr_smith", "approved": True}
    )
    assert result.status == 200 and result.body["workflow_notified"] is False
    case = await store.get("c1")
    assert case is not None and case.state == State.APPROVED


async def test_decision_after_expiry_is_409() -> None:
    store = InMemoryStore()
    await awaiting_case(store)
    await expire_if_waiting(store, "c1")
    result = await post_decision(
        store, Recorder().notify, "c1", {"reviewer": "dr_smith", "approved": True}
    )
    assert result.status == 409 and result.body["state"] == "EXPIRED"