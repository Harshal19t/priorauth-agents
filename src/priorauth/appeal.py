"""Appeals. Code decides whether to appeal; the model only drafts the letter.

Rules 7-13 in docs/appeal-rules.md. A drafted letter is checked by code
before anyone sees it, because a model can invent facts.
"""

import re
from dataclasses import dataclass, replace
from typing import Literal

from priorauth.agents import call_validated
from priorauth.heuristics import _RED_FLAGS, _TREATMENTS, word_match
from priorauth.llm import Llm, LlmRequest, StepError
from priorauth.packet import packet_text
from priorauth.schemas import AppealDraft, Packet, PayerDecision

APPEAL_SYSTEM = (
    "Write a short, factual appeal letter for the disputed criterion. "
    "Use only the facts provided. Do not add numbers, treatments or events that are "
    "not in the facts. Never name a treatment that is not in prior_treatments, even to say it "
    "was not done: argue only from what the facts show. "
    "You get structured facts only; the payer's own wording is deliberately not provided. "
    "Do not number your paragraphs. Reply with JSON only: letter, cited_criteria."
)

# Words that state a clinical fact. If a letter uses one, the packet must contain
# its label. Procedures the packet never mentions are listed so they cannot slip in.
_CLAIMS: dict[str, str] = {
    **_TREATMENTS,
    **_RED_FLAGS,
    "surgery": "surgery",
    "surgical": "surgery",
    "fracture": "fracture",
    "hospitalized": "hospitalized",
}
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_LIST_MARKER = re.compile(r"(?m)^\s*\d+[.)]\s")


@dataclass(frozen=True)
class AppealOutcome:
    kind: Literal["not_needed", "no_grounds", "drafted"]
    reason: str
    draft: AppealDraft | None = None


def appeal_grounds(packet: Packet, denial: PayerDecision) -> str | None:
    """Return the disputed criterion id if an appeal has grounds, else None (rules 8-9)."""
    if denial.status != "denied" or denial.criterion is None:
        return None
    for c in packet.criteria:
        if c.id == denial.criterion and c.status == "met":
            return c.id
    return None


def check_appeal(draft: AppealDraft, packet: Packet, disputed: str) -> None:
    """Reject a letter that cites wrongly or invents facts (rule 11). Raises StepError."""
    met = {c.id for c in packet.criteria if c.status == "met"}
    if disputed not in draft.cited_criteria:
        raise StepError("appeal", "letter does not cite the disputed criterion")
    if not set(draft.cited_criteria) <= met:
        raise StepError("appeal", "letter cites a criterion that is not met")

    facts = packet_text(packet).lower()
    letter = draft.letter.lower()

    # Compare as numbers, so "8" and "8.0" are the same.
    allowed = {float(n) for n in _NUMBER.findall(facts)}
    unknown = {float(n) for n in _NUMBER.findall(_LIST_MARKER.sub("", letter))} - allowed
    if unknown:
        shown = ", ".join(f"{n:g}" for n in sorted(unknown))
        raise StepError("appeal", f"letter contains a number that is not in the packet: {shown}")

    for word, label in _CLAIMS.items():
        if word_match(word, letter) and label not in facts:
            # `label` comes from our own vocabulary, never from the letter or the notes.
            raise StepError("appeal", f"letter states a fact that is not in the packet: {label}")


def _appeal_input(packet: Packet, denial: PayerDecision, disputed: str) -> dict:
    return {
        "service": packet.service,
        "cpt": packet.cpt,
        "icd10": packet.icd10,
        "diagnosis": packet.diagnosis,
        "duration_weeks": packet.duration_weeks,
        "prior_treatments": packet.prior_treatments,
        "prior_imaging": packet.prior_imaging,
        "met_criteria": [
            {"id": c.id, "evidence": c.evidence} for c in packet.criteria if c.status == "met"
        ],
        "disputed_criterion": disputed,
        "denial_code": denial.reason_code,
    }


async def run_appeal(llm: Llm, packet: Packet, denial: PayerDecision) -> AppealOutcome:
    if denial.status == "approved":
        return AppealOutcome("not_needed", "payer approved")

    disputed = appeal_grounds(packet, denial)
    if disputed is None:
        return AppealOutcome(
            "no_grounds",
            "the payer's objection is to a criterion our records do not support; "
            "gather more information instead of appealing",
        )

    req = LlmRequest(
        task="appeal", system=APPEAL_SYSTEM, input=_appeal_input(packet, denial, disputed)
    )
    rejected: StepError | None = None
    for attempt in range(2):
        this_req = req
        if rejected is not None:
            # The hint holds only a number or a word from our own vocabulary, never letter text.
            hint = f"Your letter was rejected: {rejected.reason}. Write it again using only the facts."
            this_req = replace(req, retry_hint=hint)
        draft = await call_validated(llm, this_req, AppealDraft, "appeal")
        try:
            check_appeal(draft, packet, disputed)
        except StepError as err:
            rejected = err
            continue
        return AppealOutcome("drafted", f"appeal drafted for criterion {disputed}", draft)
    assert rejected is not None  # the loop only ends here after two rejected drafts
    raise rejected  # fail closed: a person writes this appeal
