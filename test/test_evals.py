import json
from pathlib import Path

from priorauth.evalrun import normalize, run_cases, summarize
from priorauth.heuristics import OfflineLlm
from priorauth.llm import LlmRequest

GOLDEN = json.loads((Path(__file__).parent.parent / "evals" / "golden.json").read_text())


class ZeroForUnknownLlm:
    """A model bug: reports 0 weeks when the duration is unknown."""

    async def generate_json(self, req: LlmRequest) -> object:
        out = await OfflineLlm().generate_json(req)
        if isinstance(out, dict) and out.get("symptoms_duration_weeks", 1) is None:
            out["symptoms_duration_weeks"] = 0
        return out


class WrongCodeLlm:
    """A model bug that grounding cannot catch: a valid but wrong diagnosis code."""

    async def generate_json(self, req: LlmRequest) -> object:
        out = await OfflineLlm().generate_json(req)
        if req.task == "coding" and isinstance(out, dict) and out.get("icd10") == ["M54.50"]:
            out["icd10"] = ["M54.59"]  # allowed for this CPT, but not what the case calls for
        return out


class GarbageLlm:
    async def generate_json(self, req: LlmRequest) -> object:
        return "not json at all"


def test_golden_file_is_well_formed() -> None:
    ids = [c["id"] for c in GOLDEN]
    assert len(ids) == 12 and len(set(ids)) == 12


async def test_offline_model_passes_every_golden_case() -> None:
    results = await run_cases(OfflineLlm(), GOLDEN)
    failed = [r.id for r in results if not r.passed]
    assert failed == []
    assert summarize(results)["overall_pass_rate"] == 1.0


async def test_grounding_turns_a_model_bug_of_zero_for_unknown_back_into_unknown() -> None:
    results = {r.id: r for r in await run_cases(ZeroForUnknownLlm(), GOLDEN)}
    assert results["lumbar-missing-duration"].passed  # the note gives no duration, so 0 is refused
    assert results["number-trap"].passed


async def test_evals_catch_a_valid_but_wrong_code() -> None:
    results = {r.id: r for r in await run_cases(WrongCodeLlm(), GOLDEN)}
    assert not results["lumbar-clean-approve"].passed
    assert results["lumbar-clean-approve"].checks["icd10"] is False
    assert "M54.59" in results["lumbar-clean-approve"].details["icd10"]
    assert results["knee-approve"].passed


async def test_garbage_model_fails_closed_without_crashing() -> None:
    results = await run_cases(GarbageLlm(), GOLDEN)
    assert all(not r.passed and r.error is not None for r in results)
    assert summarize(results)["overall_pass_rate"] == 0.0


def test_normalize_treats_synonyms_as_equal() -> None:
    assert normalize(["Ibuprofen", "physiotherapy"]) == normalize(["nsaids", "physical therapy"])