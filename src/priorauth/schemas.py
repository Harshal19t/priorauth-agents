"""Data shapes for every step of the pipeline.

Every model output is validated against one of these models before any other
code uses it (see docs/adr/002-validate-every-model-output.md). All models
forbid unknown fields, so a model that invents extra keys fails validation.

Note: `PolicyResult.decision` is computed by our code, never by the model.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

ICD10_PATTERN = r"^[A-Z]\d{2}(\.\w{1,4})?$"
CPT_PATTERN = r"^\d{5}$"

CriterionStatus = Literal["met", "not_met", "unknown"]
Decision = Literal["likely_approve", "needs_more_info", "likely_deny"]

IcdCode = Annotated[str, Field(pattern=ICD10_PATTERN)]
Weeks = Annotated[float, Field(ge=0, le=520)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Referral(_Strict):
    patient_ref: str
    payer: str
    requested_service: str
    clinical_notes: str = Field(max_length=5000)


class IntakeResult(_Strict):
    diagnosis: str
    service: str
    # None means "the note does not say". Never default this to 0.
    symptoms_duration_weeks: Weeks | None
    prior_treatments: list[str] = Field(max_length=500)
    prior_imaging: list[str] = Field(max_length=500)
    red_flags: list[str] = Field(max_length=500)


class CodingResult(_Strict):
    cpt: str = Field(pattern=CPT_PATTERN)
    icd10: list[IcdCode] = Field(max_length=500)
    rationale: str


class Criterion(_Strict):
    id: str
    status: CriterionStatus
    evidence: str | None


class PolicyResult(_Strict):
    criteria: list[Criterion]
    decision: Decision
    missing_info: list[str] = Field(max_length=20)
