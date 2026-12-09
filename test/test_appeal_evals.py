import json
from pathlib import Path

from priorauth.appealeval import run_appeal_cases, summarize_appeal
from priorauth.heuristics import OfflineLlm
from priorauth.llm import LlmRequest

GOLDEN = json.loads(
    (Path(__file__).parent.parent / "evals" / "golden_appeal.json").read_text()
)


class InventsFactsLlm:
    """A deliberately buggy model: adds an invented procedure to every letter."""

    async def generate_json(self, req: LlmRequest) -> object:
        out = await OfflineLlm().generate_json(req)
        if req.task == "appeal" and isinstance(out, dict):
            out["letter"] += " The patient also had spinal surgery."
        return out


class AlwaysCitesWrongLlm:
    async def generate_json(self, req: LlmRequest) -> object:
        out = await OfflineLlm().generate_json(req)
        if req.task == "appeal" and isinstance(out, dict):
            out["cited_criteria"] = ["duration"]
        return out


def test_golden_appeal_file_is_well_formed() -> None:
    ids = [c["id"] for c in GOLDEN]
    assert len(ids) == 7 and len(set(ids)) == 7
    kinds = {c["expected"]["outcome"] for c in GOLDEN}
    assert kinds == {"not_needed", "no_grounds", "drafted"}


async def test_offline_model_passes_every_appeal_case() -> None:
    results = await run_appeal_cases(OfflineLlm(), GOLDEN)
    assert [r.id for r in results if not r.passed] == []
    assert summarize_appeal(results)["overall_pass_rate"] == 1.0


async def test_evals_catch_a_model_that_invents_facts() -> None:
    results = {r.id: r for r in await run_appeal_cases(InventsFactsLlm(), GOLDEN)}
    assert not results["strict-payer-nsaids-only"].passed
    assert not results["hostile-payer-reason"].passed
    assert results["approved-no-appeal"].passed
    assert results["no-treatment-no-grounds"].passed


async def test_evals_catch_a_model_that_cites_the_wrong_criterion() -> None:
    results = {r.id: r for r in await run_appeal_cases(AlwaysCitesWrongLlm(), GOLDEN)}
    assert not results["strict-payer-nsaids-only"].passed
