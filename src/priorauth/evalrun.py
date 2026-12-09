"""Run the golden cases through the pipeline and score every step."""

from dataclasses import dataclass, field

from priorauth.llm import Llm, StepError
from priorauth.pipeline import run_pipeline
from priorauth.schemas import Referral

CHECKS = ["duration", "treatments", "imaging", "red_flags", "cpt", "icd10", "decision"]
COMPONENT_CHECKS = CHECKS[:-1]  # everything except the final decision

# Different wordings of the same fact are normalised before comparing.
_SYNONYMS = {
    "ibuprofen": "nsaids",
    "naproxen": "nsaids",
    "nsaid": "nsaids",
    "physiotherapy": "physical therapy",
    "pt": "physical therapy",
    "xray": "x-ray",
    "radiograph": "x-ray",
}


def normalize(labels: list[str]) -> set[str]:
    cleaned = (label.strip().lower() for label in labels)
    return {_SYNONYMS.get(label, label) for label in cleaned}


@dataclass
class CaseResult:
    id: str
    checks: dict[str, bool] = field(default_factory=dict)
    got_decision: str | None = None
    error: str | None = None
    details: dict[str, str] = field(default_factory=dict)  # failed check -> what happened

    @property
    def passed(self) -> bool:
        return self.error is None and all(self.checks.values())


async def run_case(llm: Llm, case: dict) -> CaseResult:
    e = case["expected"]
    referral = Referral(
        patient_ref="EVAL",
        payer="TestPayer",
        requested_service=case["referral"]["requested_service"],
        clinical_notes=case["referral"]["clinical_notes"],
    )
    try:
        out = await run_pipeline(llm, referral)
    except StepError as err:  # failing closed is a failure for scoring, not a crash
        return CaseResult(id=case["id"], checks={c: False for c in CHECKS}, error=str(err))

    got = out.intake
    checks = {
        "duration": got.symptoms_duration_weeks == e["symptoms_duration_weeks"],
        "treatments": normalize(got.prior_treatments) == normalize(e["prior_treatments"]),
        "imaging": normalize(got.prior_imaging) == normalize(e["prior_imaging"]),
        "red_flags": normalize(got.red_flags) == normalize(e["red_flags"]),
        "cpt": out.coding.cpt == e["cpt"],
        "icd10": bool(out.coding.icd10) and set(out.coding.icd10) <= set(e["icd10_acceptable"]),
        "decision": out.policy.decision == e["decision"],
    }
    expected = {
        "duration": e["symptoms_duration_weeks"],
        "treatments": e["prior_treatments"],
        "imaging": e["prior_imaging"],
        "red_flags": e["red_flags"],
        "cpt": e["cpt"],
        "icd10": f"a subset of {e['icd10_acceptable']}",
        "decision": e["decision"],
    }
    actual = {
        "duration": got.symptoms_duration_weeks,
        "treatments": got.prior_treatments,
        "imaging": got.prior_imaging,
        "red_flags": got.red_flags,
        "cpt": out.coding.cpt,
        "icd10": out.coding.icd10,
        "decision": out.policy.decision,
    }
    details = {c: f"got {actual[c]}, wanted {expected[c]}" for c in CHECKS if not checks[c]}
    return CaseResult(
        id=case["id"], checks=checks, got_decision=out.policy.decision, details=details
    )


async def run_cases(llm: Llm, cases: list[dict]) -> list[CaseResult]:
    return [await run_case(llm, case) for case in cases]


def summarize(results: list[CaseResult]) -> dict:
    n = len(results)
    per_check = {c: sum(r.checks.get(c, False) for r in results) / n for c in CHECKS}
    component = sum(all(r.checks.get(c, False) for c in COMPONENT_CHECKS) for r in results)
    return {
        "cases": n,
        "cases_fully_passed": sum(r.passed for r in results),
        "overall_pass_rate": sum(r.passed for r in results) / n,
        "component_pass_rate": component / n,  # intake + coding correct
        "outcome_pass_rate": per_check["decision"],  # final decision correct
        "per_check": per_check,
    }