import re

from priorauth.codes import (
    _ALLOWED_ICD10,
    _SERVICE_TO_CPT,
    cpt_for_service,
    icd10_allowed,
)


def test_known_services_map_to_cpt() -> None:
    assert cpt_for_service("lumbar MRI") == "72148"
    assert cpt_for_service("knee mri") == "73721"


def test_service_matching_ignores_case_and_extra_spaces() -> None:
    assert cpt_for_service("  Lumbar   MRI ") == "72148"


def test_unknown_service_returns_none() -> None:
    assert cpt_for_service("brain surgery") is None


def test_allowed_icd10_for_known_cpt() -> None:
    assert "M54.50" in icd10_allowed("72148")
    assert "M25.561" in icd10_allowed("73721")


def test_icd10_does_not_cross_between_cpts() -> None:
    assert "M25.561" not in icd10_allowed("72148")


def test_unknown_cpt_has_no_allowed_icd10() -> None:
    assert icd10_allowed("99999") == frozenset()


def test_every_service_cpt_has_an_icd10_list() -> None:
    assert set(_SERVICE_TO_CPT.values()) <= set(_ALLOWED_ICD10)


def test_all_codes_match_schema_patterns() -> None:
    for cpt, icds in _ALLOWED_ICD10.items():
        assert re.fullmatch(r"\d{5}", cpt)
        for icd in icds:
            assert re.fullmatch(r"[A-Z]\d{2}(\.\w{1,4})?", icd), icd