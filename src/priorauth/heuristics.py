"""OfflineLlm: a rule-based stand-in for a real language model.

It follows the same Llm contract as the real model, but uses plain
regular expressions and keyword lists. That makes it free, instant and
fully predictable, so tests and evals never depend on a live model.
"""

import re

from priorauth.llm import LlmRequest

# --- keyword lists: what we look for -> the label we report -------------

_TREATMENTS = {
    "physical therapy": "physical therapy",
    "physiotherapy": "physical therapy",
    "physio": "physical therapy",
    "physical therapist": "physical therapy",
    "pt": "physical therapy",
    "nsaid": "nsaids",
    "ibuprofen": "nsaids",
    "naproxen": "nsaids",
    "advil": "nsaids",
    "motrin": "nsaids",
    "aleve": "nsaids",
    "meloxicam": "nsaids",
    "diclofenac": "nsaids",
    "chiropractic": "chiropractic",
    "steroid injection": "steroid injection",
    "epidural": "steroid injection",
}
_IMAGING = {
    "x-ray": "x-ray",
    "xray": "x-ray",
    "radiograph": "x-ray",
    "plain film": "x-ray",
    "mri": "mri",
    "ct scan": "ct",
}
_RED_FLAGS = {
    "saddle anesthesia": "saddle anesthesia",
    "cauda equina": "cauda equina",
    "bowel incontinence": "bowel or bladder incontinence",
    "bladder incontinence": "bowel or bladder incontinence",
    "loss of bladder control": "bowel or bladder incontinence",
    "loss of bowel control": "bowel or bladder incontinence",
    "progressive weakness": "progressive weakness",
    "foot drop": "progressive weakness",
    "unexplained weight loss": "unexplained weight loss",
    "history of cancer": "cancer history",
    "fever": "fever",
}

# The labels we report. Real models are told to use exactly these (see agents.py).
TREATMENT_LABELS = sorted(set(_TREATMENTS.values()))
IMAGING_LABELS = sorted(set(_IMAGING.values()))
RED_FLAG_LABELS = sorted(set(_RED_FLAGS.values()))

# --- words that cancel a mention ----------------------------------------

_NEGATION = re.compile(r"\b(no|denies|denied|without|negative for|not)\b")
_NOT_DONE_YET = re.compile(r"\b(ordered|pending|scheduled|requested|to be done)\b")


def _clauses(text: str) -> list[str]:
    """Split a note into small pieces so a 'no' only affects its own sentence."""
    return [c.strip() for c in re.split(r"[.;\n]", text.lower()) if c.strip()]


def word_match(word: str, text: str) -> re.Match[str] | None:
    """Find `word` starting at a word boundary; short words ("pt") must be whole words.

    So "symptoms" and "accepted" do not count as physical therapy.
    """
    return re.search(r"\b" + re.escape(word) + (r"\b" if len(word) <= 3 else ""), text)


def _find(text: str, keywords: dict[str, str], skip_not_done: bool = False) -> list[str]:
    """Return labels for keywords that are really present (not negated)."""
    found: list[str] = []
    for clause in _clauses(text):
        if skip_not_done and _NOT_DONE_YET.search(clause):
            continue
        for word, label in keywords.items():
            # Start at a word boundary; short words ("pt") must be whole words
            # so "symptoms" and "kept" do not count as physical therapy.
            hit = word_match(word, clause)
            if hit is None:
                continue
            if _NEGATION.search(clause[: hit.start()]):  # e.g. "denies fever"
                continue
            if label not in found:
                found.append(label)
    return found


_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
}  # fmt: skip


def _duration_weeks(text: str) -> int | None:
    """Find how long symptoms have lasted, in weeks. None if the note doesn't say."""
    t = text.lower()
    for word, number in _NUMBER_WORDS.items():  # "eight weeks" -> "8 weeks"
        t = re.sub(rf"\b{word}\b(?=\s*(?:weeks?|wks?|months?|mos?)\b)", str(number), t)
    m = re.search(r"\b(\d{1,3})\s*(?:weeks?|wks?)\b", t)  # "8 weeks", "8 wks"
    if m:
        return int(m.group(1))
    m = re.search(r"\b(\d{1,2})\s*(?:months?|mos?)\b", t)  # "3 months"
    if m:
        return round(int(m.group(1)) * 52 / 12)
    m = re.search(r"\b(\d{1,3})/52\b", t)  # clinic shorthand "8/52"
    if m:
        return int(m.group(1))
    return None  # unknown stays unknown: never guess 0


def _diagnosis(text: str) -> str:
    t = text.lower()
    if "back" in t or "lumbar" in t or re.search(r"\blbp\b", t):
        return "low back pain"
    if "knee" in t:
        return "knee pain"
    return "unspecified"


def _intake(data: dict) -> dict:
    notes = str(data.get("clinical_notes", ""))
    return {
        "diagnosis": _diagnosis(notes),
        "service": str(data.get("requested_service", "")),
        "symptoms_duration_weeks": _duration_weeks(notes),
        "prior_treatments": _find(notes, _TREATMENTS),
        "prior_imaging": _find(notes, _IMAGING, skip_not_done=True),
        "red_flags": _find(notes, _RED_FLAGS),
    }


def _coding(data: dict) -> dict:
    service = str(data.get("service", ""))
    diagnosis = str(data.get("diagnosis", "")).lower()
    if "knee" in diagnosis:
        icd = ["M25.569"]
    elif "back" in diagnosis:
        icd = ["M54.50"]
    else:
        icd = []
    return {"icd10": icd, "rationale": f"Matched '{service}' by lookup table."}


def _appeal(data: dict) -> dict:
    """A fixed-template letter built only from the facts it was given."""
    disputed = str(data.get("disputed_criterion", ""))
    evidence = next(
        (c["evidence"] for c in data.get("met_criteria", []) if c["id"] == disputed), None
    )
    parts = [
        (
            f"We request reconsideration of the denial of {data.get('service')} "
            f"(CPT {data.get('cpt')}) for {data.get('diagnosis')}."
        ),
        f"The criterion '{disputed}' is met" + (f": {evidence}." if evidence else "."),
    ]
    treatments = data.get("prior_treatments") or []
    if treatments:
        parts.append("Documented prior treatment: " + ", ".join(treatments) + ".")
    parts.append("We ask that the denial be overturned.")
    return {"letter": " ".join(parts), "cited_criteria": [disputed]}


class OfflineLlm:
    async def generate_json(self, req: LlmRequest) -> object:
        if req.task == "intake":
            return _intake(req.input)
        if req.task == "appeal":
            return _appeal(req.input)
        return _coding(req.input)
