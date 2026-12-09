"""Lookup tables for the codes our agents are allowed to produce.

Only code numbers live here, with our own plain-English names.
CPT descriptions are AMA-copyrighted, so we never copy them.
"""

# Our own wording for a service -> its CPT code.
_SERVICE_TO_CPT: dict[str, str] = {
    # spine
    "cervical mri": "72141",
    "mri cervical spine": "72141",
    "thoracic mri": "72146",
    "mri thoracic spine": "72146",
    "lumbar mri": "72148",
    "mri lumbar spine": "72148",
    # brain
    "brain mri": "70551",
    "mri brain": "70551",
    # joints
    "shoulder mri": "73221",
    "mri shoulder": "73221",
    "knee mri": "73721",
    "mri knee": "73721",
    # pelvis
    "pelvis mri": "72195",
    "mri pelvis": "72195",
}

# CPT code -> the ICD-10 diagnosis codes we accept for it.
_ALLOWED_ICD10: dict[str, frozenset[str]] = {
    "72141": frozenset({"M54.2", "M54.12"}),
    "72146": frozenset({"M54.6"}),
    "72148": frozenset({"M54.50", "M54.51", "M54.59", "M54.16", "M51.26"}),
    "70551": frozenset({"R51.9", "G43.909", "R42"}),
    "73221": frozenset({"M25.511", "M25.512", "M25.519"}),
    "73721": frozenset({"M25.561", "M25.562", "M25.569"}),
    "72195": frozenset({"R10.2"}),
}


def _normalize(text: str) -> str:
    """Lowercase and collapse extra spaces so ' Lumbar  MRI ' matches."""
    return " ".join(text.lower().split())


def cpt_for_service(service: str) -> str | None:
    """Return the CPT code for a service name, or None if we don't know it."""
    return _SERVICE_TO_CPT.get(_normalize(service))


def icd10_allowed(cpt: str) -> frozenset[str]:
    """Return the ICD-10 codes accepted for a CPT code (empty if the CPT is unknown)."""
    return _ALLOWED_ICD10.get(cpt, frozenset())


def catalog_text() -> str:
    """The codes we accept, as plain text for a model prompt (code numbers and our own names)."""
    names: dict[str, list[str]] = {}
    for service, cpt in _SERVICE_TO_CPT.items():
        names.setdefault(cpt, []).append(service)
    lines = []
    for cpt in sorted(_ALLOWED_ICD10):
        services = " / ".join(sorted(names.get(cpt, [])))
        lines.append(f"- CPT {cpt} ({services}): ICD-10 {', '.join(sorted(_ALLOWED_ICD10[cpt]))}")
    return "\n".join(lines)
