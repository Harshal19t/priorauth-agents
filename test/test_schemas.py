import pytest
from pydantic import ValidationError

from priorauth.schemas import CodingResult, IntakeResult, PolicyResult


def intake(**overrides):
    data = {
        "diagnosis": "low back pain",
        "service": "MRI lumbar spine",
        "symptoms_duration_weeks": 8,
        "prior_treatments": ["physiotherapy"],
        "prior_imaging": [],
        "red_flags": [],
    }
    data.update(overrides)
    return data


def test_valid_intake_passes():
    assert IntakeResult.model_validate(intake()).symptoms_duration_weeks == 8


def test_missing_duration_can_be_null():
    assert IntakeResult.model_validate(intake(symptoms_duration_weeks=None)).symptoms_duration_weeks is None


def test_duration_key_is_required_even_though_nullable():
    data = intake()
    del data["symptoms_duration_weeks"]
    with pytest.raises(ValidationError):
        IntakeResult.model_validate(data)


def test_negative_duration_rejected():
    with pytest.raises(ValidationError):
        IntakeResult.model_validate(intake(symptoms_duration_weeks=-1))


def test_extra_field_rejected():
    with pytest.raises(ValidationError):
        IntakeResult.model_validate(intake(surprise="field"))


def test_bad_cpt_rejected():
    with pytest.raises(ValidationError):
        CodingResult.model_validate({"cpt": "7214", "icd10": ["M54.50"], "rationale": "x"})


def test_bad_icd10_rejected():
    with pytest.raises(ValidationError):
        CodingResult.model_validate({"cpt": "72148", "icd10": ["not-a-code"], "rationale": "x"})


def test_valid_policy_result_passes():
    PolicyResult.model_validate(
        {
            "criteria": [{"id": "duration_6_weeks", "status": "met", "evidence": "8 weeks"}],
            "decision": "likely_approve",
            "missing_info": [],
        }
    )


def test_decision_typo_rejected():
    with pytest.raises(ValidationError):
        PolicyResult.model_validate({"criteria": [], "decision": "likey_deny", "missing_info": []})
