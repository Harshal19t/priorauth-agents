import json
from pathlib import Path

from priorauth.heuristics import OfflineLlm
from priorauth.llm import LlmRequest
from priorauth.schemas import Referral
from priorauth.state import State
from priorauth.store import InMemoryStore
from priorauth.workflow import record_decision, run_post_approval, run_until_approval

GOLDEN = json.loads(
    (Path(__file__).parent.parent / "evals" / "golden_appeal.json").read_text()
)
SECRET = "PATIENT-SECRET-123"
GOOD = "Low back pain for 8 weeks. Tried physical therapy and ibuprofen. No red flags."
NSAIDS_ONLY = "Low back pain for 8 weeks. Took ibuprofen. No red flags."


class CountingLlm:
    def __init__(self) -> None:
        self.calls: dict[str, int] = {"intake": 0, "coding": 0, "appeal": 0}
        self._inner = OfflineLlm()

    async def generate_json(self, req: LlmRequest) -> object:
        self.calls[req.task] += 1
        return await self._inner.generate_json(req)


class InventingAppealLlm:
    """A model that invents a fact in the appeal letter."""

    async def generate_json(self, req: LlmRequest) -> object:
        out = await OfflineLlm().generate_json(req)
        if req.task == "appeal" and isinstance(out, dict):
            out["letter"] += " The patient also had surgery."
        return out


def referral(notes: str, service: str = "lumbar MRI") -> Referral:
    return Referral(
        patient_ref="P-1", payer="TestPayer", requested_service=service, clinical_notes=notes
    )


async def approved_case(store: InMemoryStore, notes: str, service: str = "lumbar MRI") -> Referral:
    ref = referral(notes, service)
    await store.create("c1")
    await run_until_approval(store, OfflineLlm(), "c1", ref)
    await record_decision(store, "c1", "dr_test", True, None)
    return ref


async def test_payer_approval_finishes_the_case() -> None:
    store = InMemoryStore()
    ref = await approved_case(store, GOOD)
    case = await run_post_approval(store, OfflineLlm(), "c1", ref)
    assert case.state == State.PAYER_APPROVED
    assert case.data["payer"]["status"] == "approved"
    assert "appeal" not in case.data


async def test_strict_payer_denial_leads_to_a_drafted_appeal() -> None:
    store = InMemoryStore()
    ref = await approved_case(store, NSAIDS_ONLY)
    case = await run_post_approval(store, OfflineLlm(), "c1", ref, strict_payer=True)
    assert case.state == State.APPEAL_DRAFTED
    assert case.data["appeal"]["kind"] == "drafted"
    assert "72148" in case.data["appeal"]["letter"]
    states = [e.to_state for e in await store.history("c1")]
    assert states[-3:] == [State.APPROVED, State.PAYER_DENIED, State.APPEAL_DRAFTED]


async def test_denial_without_grounds_is_not_appealed() -> None:
    store = InMemoryStore()
    ref = await approved_case(store, "Low back pain for 8 weeks. No treatment so far.")
    llm = CountingLlm()
    case = await run_post_approval(store, llm, "c1", ref)
    assert case.state == State.DENIED_NO_APPEAL
    assert case.data["appeal"]["kind"] == "no_grounds"
    assert llm.calls["appeal"] == 0  # code decided; the model was never asked


async def test_running_again_after_a_finish_changes_nothing() -> None:
    store = InMemoryStore()
    ref = await approved_case(store, NSAIDS_ONLY)
    llm = CountingLlm()
    first = await run_post_approval(store, llm, "c1", ref, strict_payer=True)
    events_before = len(await store.history("c1"))
    second = await run_post_approval(store, llm, "c1", ref, strict_payer=True)
    assert second.state == first.state == State.APPEAL_DRAFTED
    assert len(await store.history("c1")) == events_before
    assert llm.calls["appeal"] == 1


async def test_a_crash_between_payer_and_appeal_resumes_without_asking_the_payer_again() -> None:
    store = InMemoryStore()
    ref = await approved_case(store, NSAIDS_ONLY)

    class Crash(Exception):
        pass

    class CrashingLlm:
        async def generate_json(self, req: LlmRequest) -> object:
            raise Crash

    try:
        await run_post_approval(store, CrashingLlm(), "c1", ref, strict_payer=True)
    except Crash:
        pass
    saved = await store.get("c1")
    assert saved is not None and saved.state == State.PAYER_DENIED  # the payer answer is saved

    # Even if the retry is told the payer is lenient, the saved denial is what counts.
    case = await run_post_approval(store, OfflineLlm(), "c1", ref, strict_payer=False)
    assert case.state == State.APPEAL_DRAFTED


async def test_an_invented_fact_in_the_letter_fails_the_case_closed() -> None:
    store = InMemoryStore()
    ref = await approved_case(store, NSAIDS_ONLY)
    case = await run_post_approval(store, InventingAppealLlm(), "c1", ref, strict_payer=True)
    assert case.state == State.FAILED
    assert "appeal" in str(case.data["failed_step"])
    assert "also had" not in json.dumps(case.data)  # the invented sentence is never stored


async def test_nothing_runs_before_a_person_approves() -> None:
    store = InMemoryStore()
    ref = referral(GOOD)
    await store.create("c1")
    await run_until_approval(store, OfflineLlm(), "c1", ref)
    case = await run_post_approval(store, OfflineLlm(), "c1", ref)
    assert case.state == State.AWAITING_APPROVAL


async def test_raw_notes_are_never_stored_with_the_packet() -> None:
    store = InMemoryStore()
    ref = await approved_case(store, GOOD + f" {SECRET}")
    case = await run_post_approval(store, OfflineLlm(), "c1", ref, strict_payer=True)
    assert SECRET not in json.dumps(case.data)


async def test_every_appeal_golden_case_ends_in_the_expected_state() -> None:
    final = {
        "not_needed": State.PAYER_APPROVED,
        "no_grounds": State.DENIED_NO_APPEAL,
        "drafted": State.APPEAL_DRAFTED,
    }
    for item in GOLDEN:
        store = InMemoryStore()
        r = item["referral"]
        ref = await approved_case(store, r["clinical_notes"], r["requested_service"])
        case = await run_post_approval(
            store, OfflineLlm(), "c1", ref, strict_payer=item["payer"]["requires_pt"]
        )
        assert case.state == final[item["expected"]["outcome"]], item["id"]
