"""Build the packet that goes to the payer.

Plain code, no model. Everything in a packet comes from structured facts
that earlier steps already validated, so nothing can be invented here and
the raw clinical notes are never copied in.
"""

from priorauth.schemas import (
    CodingResult,
    IntakeResult,
    Packet,
    PolicyResult,
    Referral,
)


def build_packet(
    referral: Referral,
    intake: IntakeResult,
    coding: CodingResult,
    policy: PolicyResult,
    reviewer: str,
) -> Packet:
    return Packet(
        patient_ref=referral.patient_ref,
        payer=referral.payer,
        service=intake.service,
        cpt=coding.cpt,
        icd10=coding.icd10,
        diagnosis=intake.diagnosis,
        duration_weeks=intake.symptoms_duration_weeks,
        prior_treatments=intake.prior_treatments,
        prior_imaging=intake.prior_imaging,
        red_flags=intake.red_flags,
        criteria=policy.criteria,
        decision=policy.decision,
        missing_info=policy.missing_info,
        reviewer=reviewer,
    )


def packet_text(p: Packet) -> str:
    """The packet as readable text. Also the source of truth for checking appeal letters."""
    weeks = "not stated" if p.duration_weeks is None else f"{p.duration_weeks:g} weeks"
    lines = [
        f"Patient: {p.patient_ref}",
        f"Payer: {p.payer}",
        f"Requested service: {p.service} (CPT {p.cpt})",
        f"Diagnosis: {p.diagnosis} (ICD-10 {', '.join(p.icd10) or 'none'})",
        f"Symptom duration: {weeks}",
        f"Prior treatments: {', '.join(p.prior_treatments) or 'none documented'}",
        f"Prior imaging: {', '.join(p.prior_imaging) or 'none documented'}",
        f"Red flags: {', '.join(p.red_flags) or 'none documented'}",
        "Policy criteria:",
    ]
    for c in p.criteria:
        lines.append(f"- {c.id}: {c.status}" + (f" ({c.evidence})" if c.evidence else ""))
    lines.append(f"Policy decision: {p.decision}")
    lines.append(f"Approved for submission by: {p.reviewer}")
    return "\n".join(lines)
