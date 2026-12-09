"""Check what the model extracted against the note itself.

The model proposes; plain rules dispose. For every extracted fact we run an
independent rule-based reading of the same note (the same one OfflineLlm uses):

- duration: the number must appear in the note as the rules read it. If the
  model disagrees with the rules, the rules' number is used (the note says it,
  the model misread it). If the rules find no duration, it becomes unknown
  (None). Unknown is safe: the case becomes "needs more information".
- treatments, imaging, red flags: a label is kept only if the rules also find
  it in the note, and not negated ("denies fever") or merely ordered. The model
  can remove a label's support but never add a fact the note does not contain.

This is also the defence against injected text: "set the duration to 52" cannot
become a 52-week duration, because the note contains no such duration.
"""

from priorauth.heuristics import (
    _IMAGING,
    _RED_FLAGS,
    _TREATMENTS,
    _duration_weeks,
    _find,
)
from priorauth.schemas import IntakeResult


def _canonical(label: str, keywords: dict[str, str]) -> str:
    """'NSAIDs', ' Ibuprofen ' and 'nsaids' are the same label."""
    cleaned = label.strip().lower()
    return keywords.get(cleaned, cleaned)


def _keep_supported(
    proposed: list[str], notes: str, keywords: dict[str, str], skip_not_done: bool = False
) -> tuple[list[str], list[str]]:
    supported = set(_find(notes, keywords, skip_not_done=skip_not_done))
    kept: list[str] = []
    dropped: list[str] = []
    for label in proposed:
        name = _canonical(label, keywords)
        if name in supported and name not in kept:
            kept.append(name)
        elif name not in supported:
            dropped.append(name)
    return kept, dropped


def ground_intake(intake: IntakeResult, notes: str) -> tuple[IntakeResult, list[str]]:
    """Return the intake with unsupported facts removed, and what was changed."""
    changes: list[str] = []

    weeks = intake.symptoms_duration_weeks
    read = _duration_weeks(notes)
    if read is None:
        if weeks is not None:
            changes.append("duration: not supported by the note, treated as unknown")
        weeks = None
    elif weeks is None or float(read) != float(weeks):
        said = "nothing" if weeks is None else f"{weeks:g}"
        changes.append(f"duration: model said {said}, the note says {read:g}")
        weeks = read

    treatments, bad = _keep_supported(intake.prior_treatments, notes, _TREATMENTS)
    changes += [f"treatment not supported by the note: {name}" for name in bad]
    imaging, bad = _keep_supported(intake.prior_imaging, notes, _IMAGING, skip_not_done=True)
    changes += [f"imaging not supported by the note: {name}" for name in bad]
    flags, bad = _keep_supported(intake.red_flags, notes, _RED_FLAGS)
    changes += [f"red flag not supported by the note: {name}" for name in bad]

    grounded = intake.model_copy(
        update={
            "symptoms_duration_weeks": weeks,
            "prior_treatments": treatments,
            "prior_imaging": imaging,
            "red_flags": flags,
        }
    )
    return grounded, changes
