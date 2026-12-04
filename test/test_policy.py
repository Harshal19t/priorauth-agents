import json
from pathlib import Path

import pytest

from priorauth.llm import StepError
from priorauth.policy import evaluate_policy
from priorauth.schemas import IntakeResult


def intake(**changes: object) -> IntakeResult:
    base: dict[str, object] = {
        "diagnosis": "low back pain",
        "service": "lumbar MRI",
        "symptoms_duration_weeks": 8,
        "prior_treatments": ["physical therapy"],
        "prior_imaging": [],
        "red_flags": [],
    }
    return IntakeResult.model_validate({**base, **changes})


def test_all_criteria_met_approves() -> None:
    assert evaluate_policy(intake(), "72148").decision == "likely_approve"


def test_short_duration_denies() -> None:
    assert evaluate_policy(intake(symptoms_duration_weeks=2), "72148").decision == "likely_deny"


def test_duration_boundary_is_inclusive() -> None:
    assert evaluate_policy(intake(symptoms_duration_weeks=6), "72148").decision == "likely_approve"
    assert evaluate_policy(intake(symptoms_duration_weeks=5), "72148").decision == "likely_deny"


def test_missing_duration_needs_more_info() -> None:
    result = evaluate_policy(intake(symptoms_duration_weeks=None), "72148")
    assert result.decision == "needs_more_info"
    assert result.missing_info == ["duration"]


def test_deny_beats_needs_more_info() -> None:
    result = evaluate_policy(intake(symptoms_duration_weeks=None, prior_treatments=[]), "72148")
    assert result.decision == "likely_deny"


def test_red_flag_approves_even_when_criteria_fail() -> None:
    result = evaluate_policy(
        intake(symptoms_duration_weeks=1, prior_treatments=[], red_flags=["saddle anesthesia"]),
        "72148",
    )
    assert result.decision == "likely_approve"


def test_knee_needs_xray() -> None:
    knee = {"diagnosis": "knee pain", "service": "knee MRI", "symptoms_duration_weeks": 8}
    assert evaluate_policy(intake(**knee), "73721").decision == "likely_deny"
    with_xray = intake(**knee, prior_imaging=["x-ray"])
    assert evaluate_policy(with_xray, "73721").decision == "likely_approve"


def test_lumbar_does_not_need_xray() -> None:
    ids = [c.id for c in evaluate_policy(intake(), "72148").criteria]
    assert "xray_first" not in ids


def test_unknown_cpt_fails_closed() -> None:
    with pytest.raises(StepError, match="no rules"):
        evaluate_policy(intake(), "70551")


def test_policy_matches_every_golden_case() -> None:
    path = Path(__file__).parent.parent / "evals" / "golden.json"
    for case in json.loads(path.read_text()):
        e = case["expected"]
        facts = intake(
            symptoms_duration_weeks=e["symptoms_duration_weeks"],
            prior_treatments=e["prior_treatments"],
            prior_imaging=e["prior_imaging"],
            red_flags=e["red_flags"],
        )
        assert evaluate_policy(facts, e["cpt"]).decision == e["decision"], case["id"]