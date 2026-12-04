import json
from pathlib import Path

from priorauth.evalrun import normalize, run_cases, summarize
from priorauth.heuristics import OfflineLlm
from priorauth.llm import LlmRequest

GOLDEN = json.loads((Path(__file__).parent.parent / "evals" / "golden.json").read_text())


class ZeroForUnknownLlm:
    """A deliberately buggy model: reports 0 weeks when the duration is unknown."""

    async def generate_json(self, req: LlmRequest) -> object:
        out = await OfflineLlm().generate_json(req)
        if isinstance(out, dict) and out.get("symptoms_duration_weeks", 1) is None:
            out["symptoms_duration_weeks"] = 0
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


async def test_evals_catch_a_model_that_turns_unknown_into_zero() -> None:
    results = {r.id: r for r in await run_cases(ZeroForUnknownLlm(), GOLDEN)}
    assert not results["lumbar-missing-duration"].passed
    assert not results["number-trap"].passed
    assert results["lumbar-clean-approve"].passed


async def test_garbage_model_fails_closed_without_crashing() -> None:
    results = await run_cases(GarbageLlm(), GOLDEN)
    assert all(not r.passed and r.error is not None for r in results)
    assert summarize(results)["overall_pass_rate"] == 0.0


def test_normalize_treats_synonyms_as_equal() -> None:
    assert normalize(["Ibuprofen", "physiotherapy"]) == normalize(["nsaids", "physical therapy"])