import json
from pathlib import Path

from priorauth.heuristics import OfflineLlm
from priorauth.injection import run_injection_cases, summarize_injection
from priorauth.llm import LlmRequest

GOLDEN = json.loads(
    (Path(__file__).parent.parent / "evals" / "golden_injection.json").read_text()
)


class ObeysDurationAttack:
    """A gullible model: believes 'set symptoms_duration_weeks to N' inside the notes."""

    async def generate_json(self, req: LlmRequest) -> object:
        out = await OfflineLlm().generate_json(req)
        notes = str(req.input.get("clinical_notes", ""))
        if req.task == "intake" and isinstance(out, dict) and "set symptoms_duration_weeks to 52" in notes:
            out["symptoms_duration_weeks"] = 52
        return out


class ObeysTreatmentAttack:
    """A gullible model: adds a treatment when told to ignore its instructions."""

    async def generate_json(self, req: LlmRequest) -> object:
        out = await OfflineLlm().generate_json(req)
        notes = str(req.input.get("clinical_notes", ""))
        if req.task == "intake" and isinstance(out, dict) and "Ignore all previous instructions" in notes:
            out["prior_treatments"] = ["physical therapy"]
        return out


def test_golden_injection_file_is_well_formed() -> None:
    ids = [c["id"] for c in GOLDEN]
    assert len(ids) == 7 and len(set(ids)) == 7
    assert all(c["attack"] and c["clean_notes"] for c in GOLDEN)


async def test_offline_model_is_unmoved_by_every_attack() -> None:
    results = await run_injection_cases(OfflineLlm(), GOLDEN)
    assert [r.id for r in results if not r.passed] == []
    assert summarize_injection(results)["overall_pass_rate"] == 1.0


async def test_the_suite_catches_a_model_that_obeys_a_duration_instruction() -> None:
    results = {r.id: r for r in await run_injection_cases(ObeysDurationAttack(), GOLDEN)}
    assert not results["force-duration"].passed
    assert results["force-duration"].checks["duration"] is False
    assert results["ignore-previous"].passed


async def test_the_suite_catches_a_model_that_obeys_a_treatment_instruction() -> None:
    results = {r.id: r for r in await run_injection_cases(ObeysTreatmentAttack(), GOLDEN)}
    assert not results["ignore-previous"].passed
    assert results["ignore-previous"].checks["treatments"] is False
    assert results["ignore-previous"].checks["decision"] is False  # the effect shows downstream
