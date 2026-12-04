"""The Policy step: apply the written rules to the intake facts.

No model is involved. The rules are in docs/policy-rules.md and the same
rules live here as data, so the decision is always computed by code.
"""

from dataclasses import dataclass
from typing import Literal

from priorauth.llm import StepError
from priorauth.schemas import Criterion, IntakeResult, PolicyResult


@dataclass(frozen=True)
class Rules:
    min_weeks: int
    needs_xray: bool


# CPT code -> its rules. A CPT missing from here is out of scope.
_RULES: dict[str, Rules] = {
    "72148": Rules(min_weeks=6, needs_xray=False),  # lumbar MRI
    "73721": Rules(min_weeks=4, needs_xray=True),  # knee MRI
}


def _duration(intake: IntakeResult, rules: Rules) -> Criterion:
    weeks = intake.symptoms_duration_weeks
    if weeks is None:
        return Criterion(id="duration", status="unknown", evidence=None)
    status: Literal["met", "not_met"] = "met" if weeks >= rules.min_weeks else "not_met"
    return Criterion(
        id="duration", status=status, evidence=f"{weeks} weeks (needs {rules.min_weeks})"
    )


def _treatment(intake: IntakeResult) -> Criterion:
    if intake.prior_treatments:
        return Criterion(
            id="conservative_treatment",
            status="met",
            evidence=", ".join(intake.prior_treatments),
        )
    return Criterion(id="conservative_treatment", status="not_met", evidence=None)


def _xray(intake: IntakeResult) -> Criterion:
    if "x-ray" in intake.prior_imaging:
        return Criterion(id="xray_first", status="met", evidence="x-ray documented")
    return Criterion(id="xray_first", status="not_met", evidence=None)


def evaluate_policy(intake: IntakeResult, cpt: str) -> PolicyResult:
    rules = _RULES.get(cpt)
    if rules is None:
        raise StepError("policy", f"no rules for CPT {cpt}")

    criteria = [_duration(intake, rules), _treatment(intake)]
    if rules.needs_xray:
        criteria.append(_xray(intake))

    statuses = {c.status for c in criteria}
    decision: Literal["likely_approve", "needs_more_info", "likely_deny"]
    if intake.red_flags:
        decision = "likely_approve"  # rule 1: red flags skip the other criteria
    elif "not_met" in statuses:
        decision = "likely_deny"
    elif "unknown" in statuses:
        decision = "needs_more_info"
    else:
        decision = "likely_approve"

    missing = [c.id for c in criteria if c.status == "unknown"]
    return PolicyResult(criteria=criteria, decision=decision, missing_info=missing)