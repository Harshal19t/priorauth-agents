import pytest

from priorauth.agents import run_coding, run_intake
from priorauth.heuristics import OfflineLlm
from priorauth.llm import LlmRequest, StepError
from priorauth.schemas import IntakeResult, Referral

SECRET = "PATIENT-SECRET-123"

GOOD_INTAKE = {
    "diagnosis": "low back pain",
    "service": "lumbar MRI",
    "symptoms_duration_weeks": 8,
    "prior_treatments": ["physical therapy"],
    "prior_imaging": [],
    "red_flags": [],
}


class ScriptedLlm:
    """Returns prepared answers in order and records every request it receives."""

    def __init__(self, *answers: object) -> None:
        self.answers = list(answers)
        self.requests: list[LlmRequest] = []

    async def generate_json(self, req: LlmRequest) -> object:
        self.requests.append(req)
        i = min(len(self.requests) - 1, len(self.answers) - 1)
        return self.answers[i]


def referral(notes: str) -> Referral:
    return Referral(
        patient_ref="P-1", payer="TestPayer", requested_service="lumbar MRI", clinical_notes=notes
    )


def intake_result(service: str = "lumbar MRI") -> IntakeResult:
    return IntakeResult.model_validate({**GOOD_INTAKE, "service": service})


async def test_clean_intake_with_offline_model() -> None:
    result = await run_intake(
        OfflineLlm(), referral("Low back pain for 8 weeks. Tried physical therapy. No red flags.")
    )
    assert result.symptoms_duration_weeks == 8
    assert result.red_flags == []


async def test_missing_duration_stays_none() -> None:
    result = await run_intake(OfflineLlm(), referral("Low back pain, unsure how long."))
    assert result.symptoms_duration_weeks is None


async def test_always_invalid_fails_closed_after_exactly_two_calls() -> None:
    llm = ScriptedLlm({"nonsense": True})
    with pytest.raises(StepError) as info:
        await run_intake(llm, referral("note"))
    assert info.value.step == "intake"
    assert len(llm.requests) == 2


async def test_non_dict_answer_fails_closed() -> None:
    llm = ScriptedLlm("just some text")
    with pytest.raises(StepError):
        await run_intake(llm, referral("note"))


async def test_invalid_then_valid_succeeds_with_hint_on_second_call() -> None:
    llm = ScriptedLlm({"nonsense": True}, GOOD_INTAKE)
    result = await run_intake(llm, referral("note"))
    assert result.diagnosis == "low back pain"
    assert len(llm.requests) == 2
    assert llm.requests[0].retry_hint is None
    assert llm.requests[1].retry_hint is not None


async def test_retry_hint_never_contains_patient_text() -> None:
    bad = {**GOOD_INTAKE, "symptoms_duration_weeks": SECRET}
    llm = ScriptedLlm(bad, GOOD_INTAKE)
    await run_intake(llm, referral(f"note mentioning {SECRET}"))
    hint = llm.requests[1].retry_hint
    assert hint is not None and SECRET not in hint


async def test_model_only_sees_notes_and_service() -> None:
    llm = ScriptedLlm(GOOD_INTAKE)
    await run_intake(llm, referral("note"))
    assert set(llm.requests[0].input) == {"requested_service", "clinical_notes"}


async def test_coding_happy_path() -> None:
    result = await run_coding(OfflineLlm(), intake_result())
    assert result.cpt == "72148"


async def test_the_cpt_comes_from_the_service_not_the_model() -> None:
    llm = ScriptedLlm({"icd10": ["M54.50"], "rationale": "x"})
    result = await run_coding(llm, intake_result())
    assert result.cpt == "72148"
    assert "cpt" not in llm.requests[0].input
    assert llm.requests[0].input["allowed_icd10"] == sorted(llm.requests[0].input["allowed_icd10"])


async def test_a_model_that_returns_a_cpt_anyway_is_rejected() -> None:
    llm = ScriptedLlm({"cpt": "73721", "icd10": ["M54.50"], "rationale": "x"})
    with pytest.raises(StepError):
        await run_coding(llm, intake_result())


async def test_icd10_must_belong_to_the_cpt() -> None:
    llm = ScriptedLlm({"icd10": ["M25.561"], "rationale": "x"})
    with pytest.raises(StepError, match="not allowed"):
        await run_coding(llm, intake_result())


async def test_unsupported_service_fails_closed() -> None:
    with pytest.raises(StepError):
        await run_coding(OfflineLlm(), intake_result("brain surgery"))