from priorauth.heuristics import OfflineLlm
from priorauth.packet import build_packet, packet_text
from priorauth.pipeline import run_pipeline
from priorauth.schemas import Packet, Referral


async def _packet(notes: str, service: str = "lumbar MRI") -> Packet:
    ref = Referral(patient_ref="synthetic-1", payer="TestPayer", requested_service=service,
                   clinical_notes=notes)
    out = await run_pipeline(OfflineLlm(), ref)
    return build_packet(ref, out.intake, out.coding, out.policy, reviewer="dr_test")


async def test_packet_holds_the_validated_facts() -> None:
    p = await _packet("Low back pain for 8 weeks. Tried physical therapy and ibuprofen.")
    assert p.cpt == "72148" and p.duration_weeks == 8
    assert p.decision == "likely_approve" and p.reviewer == "dr_test"
    assert {c.id for c in p.criteria} == {"duration", "conservative_treatment"}


async def test_packet_never_carries_the_raw_notes() -> None:
    notes = "Low back pain for 8 weeks. Tried physical therapy. SECRET-MARKER-123"
    p = await _packet(notes)
    assert "clinical_notes" not in Packet.model_fields
    assert "SECRET-MARKER-123" not in p.model_dump_json()
    assert "SECRET-MARKER-123" not in packet_text(p)


async def test_text_says_not_stated_when_duration_unknown() -> None:
    p = await _packet("Low back pain. Tried physical therapy.")
    text = packet_text(p)
    assert "Symptom duration: not stated" in text
    assert "- duration: unknown" in text
    assert "Policy decision: needs_more_info" in text


async def test_text_lists_evidence_for_met_criteria() -> None:
    text = packet_text(await _packet("Low back pain for 8 weeks. Tried physical therapy."))
    assert "- duration: met (8" in text and "(needs 6)" in text
