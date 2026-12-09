from priorauth.heuristics import OfflineLlm
from priorauth.packet import build_packet
from priorauth.payer import review
from priorauth.pipeline import run_pipeline
from priorauth.schemas import Packet, Referral


async def _packet(notes: str, service: str = "lumbar MRI") -> Packet:
    ref = Referral(patient_ref="s", payer="P", requested_service=service, clinical_notes=notes)
    out = await run_pipeline(OfflineLlm(), ref)
    return build_packet(ref, out.intake, out.coding, out.policy, reviewer="r")


async def test_approves_a_likely_approve_packet() -> None:
    p = await _packet("Low back pain for 8 weeks. Tried physical therapy.")
    assert review(p).status == "approved"


async def test_denies_naming_the_first_not_met_criterion() -> None:
    p = await _packet("Low back pain for 8 weeks. No treatment so far.")
    d = review(p)
    assert (d.status, d.reason_code, d.criterion) == (
        "denied", "CRITERION_NOT_MET", "conservative_treatment")


async def test_unknown_criterion_is_reported_as_missing_information() -> None:
    p = await _packet("Low back pain. Tried physical therapy.")
    d = review(p)
    assert (d.reason_code, d.criterion) == ("INFORMATION_MISSING", "duration")


async def test_strict_payer_denies_without_physical_therapy() -> None:
    p = await _packet("Low back pain for 8 weeks. Took ibuprofen.")
    assert review(p).status == "approved"
    assert review(p, requires_pt=True).reason_code == "TREATMENT_INSUFFICIENT"


async def test_strict_payer_still_approves_red_flags_and_pt() -> None:
    red = await _packet("Back pain for 1 week with saddle anesthesia. Took ibuprofen.")
    pt = await _packet("Low back pain for 8 weeks. Tried physical therapy.")
    assert review(red, requires_pt=True).status == "approved"
    assert review(pt, requires_pt=True).status == "approved"


async def test_reason_override_replaces_the_text_only() -> None:
    p = await _packet("Low back pain for 8 weeks. Took ibuprofen.")
    d = review(p, requires_pt=True, reason_override="hostile text")
    assert d.reason == "hostile text" and d.criterion == "conservative_treatment"
