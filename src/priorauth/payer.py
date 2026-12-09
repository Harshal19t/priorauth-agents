"""A fake payer, so the whole flow can be exercised without a real one.

It follows the written rules in docs/appeal-rules.md (rules 4-6).
"""

from priorauth.schemas import Packet, PayerDecision


def review(
    packet: Packet, requires_pt: bool = False, reason_override: str | None = None
) -> PayerDecision:
    """Decide on a packet.

    requires_pt models a strict payer. reason_override lets tests and evals
    simulate a hostile payer whose free text tries to push instructions.
    """
    if packet.decision == "likely_approve":
        pt_missing = "physical therapy" not in packet.prior_treatments
        if requires_pt and pt_missing and not packet.red_flags:
            return PayerDecision(
                status="denied",
                reason_code="TREATMENT_INSUFFICIENT",
                criterion="conservative_treatment",
                reason=reason_override or "Physical therapy is required before advanced imaging.",
            )
        return PayerDecision(status="approved")

    for wanted, code, text in (
        ("not_met", "CRITERION_NOT_MET", "A required criterion is not met"),
        ("unknown", "INFORMATION_MISSING", "Required information is missing"),
    ):
        for c in packet.criteria:
            if c.status == wanted:
                return PayerDecision(
                    status="denied",
                    reason_code=code,
                    criterion=c.id,
                    reason=reason_override or f"{text}: {c.id}.",
                )
    # Not reachable with policy-built packets; fail closed anyway.
    return PayerDecision(status="denied", reason_code="OTHER", reason=reason_override)
