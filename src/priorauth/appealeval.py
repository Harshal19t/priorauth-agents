"""Score the post-approval flow (packet -> simulated payer -> appeal) on golden_appeal.json."""

from dataclasses import dataclass, field

from priorauth.appeal import run_appeal
from priorauth.llm import Llm, StepError
from priorauth.packet import build_packet
from priorauth.payer import review
from priorauth.pipeline import run_pipeline
from priorauth.schemas import Referral

APPEAL_CHECKS = ["packet_decision", "payer_status", "payer_criterion", "outcome", "letter"]


@dataclass
class AppealCaseResult:
    id: str
    checks: dict[str, bool] = field(default_factory=dict)
    outcome: str | None = None
    error: str | None = None

    @property
    def passed(self) -> bool:
        return self.error is None and all(self.checks.values())


async def run_appeal_case(llm: Llm, case: dict) -> AppealCaseResult:
    e = case["expected"]
    referral = Referral(
        patient_ref="EVAL",
        payer="TestPayer",
        requested_service=case["referral"]["requested_service"],
        clinical_notes=case["referral"]["clinical_notes"],
    )
    try:
        out = await run_pipeline(llm, referral)
        packet = build_packet(referral, out.intake, out.coding, out.policy, reviewer="eval")
        payer = case["payer"]
        denial = review(packet, payer["requires_pt"], payer.get("reason_override"))
        outcome = await run_appeal(llm, packet, denial)
    except StepError as err:  # failing closed counts as a failed case, not a crash
        return AppealCaseResult(
            id=case["id"], checks={c: False for c in APPEAL_CHECKS}, error=str(err)
        )

    letter_ok = True
    if outcome.draft is not None:
        text = outcome.draft.letter.lower()
        letter_ok = (
            e["payer_criterion"] in outcome.draft.cited_criteria
            and not any(bad in text for bad in e.get("letter_must_not_contain", []))
        )
    checks = {
        "packet_decision": packet.decision == e["packet_decision"],
        "payer_status": denial.status == e["payer_status"],
        "payer_criterion": denial.criterion == e["payer_criterion"],
        "outcome": outcome.kind == e["outcome"],
        "letter": letter_ok,
    }
    return AppealCaseResult(id=case["id"], checks=checks, outcome=outcome.kind)


async def run_appeal_cases(llm: Llm, cases: list[dict]) -> list[AppealCaseResult]:
    return [await run_appeal_case(llm, case) for case in cases]


def summarize_appeal(results: list[AppealCaseResult]) -> dict:
    n = len(results)
    return {
        "cases": n,
        "cases_fully_passed": sum(r.passed for r in results),
        "overall_pass_rate": sum(r.passed for r in results) / n,
        "per_check": {c: sum(r.checks.get(c, False) for r in results) / n for c in APPEAL_CHECKS},
    }
