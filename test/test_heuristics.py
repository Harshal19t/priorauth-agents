from priorauth.heuristics import _IMAGING, _RED_FLAGS, OfflineLlm, _duration_weeks, _find
from priorauth.llm import LlmRequest, Task


def intake(notes: str, service: str = "lumbar MRI") -> dict:
    return {"clinical_notes": notes, "requested_service": service}


async def run(task: Task, data: dict) -> dict:
    out = await OfflineLlm().generate_json(LlmRequest(task=task, system="", input=data))
    assert isinstance(out, dict)
    return out


def test_duration_in_weeks() -> None:
    assert _duration_weeks("back pain for 8 weeks") == 8


def test_duration_abbreviations() -> None:
    assert _duration_weeks("pain x 8 wks") == 8
    assert _duration_weeks("seen 8/52 ago") == 8


def test_duration_in_months() -> None:
    assert _duration_weeks("pain for 3 months") == 13


def test_duration_ignores_pain_score_and_age() -> None:
    assert _duration_weeks("pain 8/10, age 52, no duration given") is None


def test_pain_score_does_not_hide_real_duration() -> None:
    assert _duration_weeks("pain 8/10 for 6 weeks") == 6


def test_missing_duration_is_none_not_zero() -> None:
    assert _duration_weeks("back pain, unsure how long") is None


def test_negated_red_flag_is_ignored() -> None:
    assert _find("Denies fever or saddle anesthesia.", _RED_FLAGS) == []


def test_real_red_flag_is_found() -> None:
    assert _find("Reports saddle anesthesia.", _RED_FLAGS) == ["saddle anesthesia"]


def test_ordered_imaging_is_not_prior_imaging() -> None:
    assert _find("X-ray ordered.", _IMAGING, skip_not_done=True) == []
    assert _find("X-ray showed mild changes.", _IMAGING, skip_not_done=True) == ["x-ray"]


async def test_full_intake() -> None:
    out = await run(
        "intake",
        intake(
            "Low back pain for 8 weeks. Tried physical therapy and ibuprofen. "
            "No red flags. X-ray normal."
        ),
    )
    assert out["symptoms_duration_weeks"] == 8
    assert out["prior_treatments"] == ["physical therapy", "nsaids"]
    assert out["prior_imaging"] == ["x-ray"]
    assert out["red_flags"] == []


async def test_coding_lumbar() -> None:
    out = await run("coding", {"service": "lumbar MRI", "diagnosis": "low back pain"})
    assert out["cpt"] == "72148" and out["icd10"] == ["M54.50"]


async def test_coding_unknown_service_gives_no_cpt() -> None:
    out = await run("coding", {"service": "brain surgery", "diagnosis": "low back pain"})
    assert out["cpt"] is None