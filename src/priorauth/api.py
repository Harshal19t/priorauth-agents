"""Request handlers, independent of HTTP and of Cloudflare.

Each function takes plain data and returns an ApiResult (status + body).
entry.py only translates real requests into these calls, so everything
here is testable offline.
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError

from priorauth.schemas import Referral
from priorauth.state import Event, IllegalTransition
from priorauth.store import CaseNotFound, CaseStore
from priorauth.workflow import SYSTEM, record_decision

StartWorkflow = Callable[[str, dict[str, object]], Awaitable[None]]
NotifyWorkflow = Callable[[str], Awaitable[None]]


@dataclass(frozen=True)
class ApiResult:
    status: int
    body: dict[str, Any]
    headers: dict[str, str] = field(default_factory=dict)


class CreateCaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requested_service: str = Field(min_length=1, max_length=100)
    clinical_notes: str = Field(min_length=1, max_length=5000)
    payer: str = Field(default="TestPayer", max_length=100)
    # Simulation switch: makes the fake payer strict, so the appeal path can be exercised.
    strict_payer: StrictBool = False


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reviewer: str = Field(min_length=1, max_length=100)
    approved: StrictBool  # the string "true" is not accepted
    note: str | None = Field(default=None, max_length=1000)


def _invalid(err: ValidationError) -> ApiResult:
    # Field names and messages only: never echo the submitted values back.
    problems = [
        {"field": ".".join(str(p) for p in e["loc"]), "message": e["msg"]} for e in err.errors()
    ]
    return ApiResult(422, {"error": "invalid request", "problems": problems})


def _new_id() -> str:
    return uuid.uuid4().hex


async def create_case(
    store: CaseStore,
    start_workflow: StartWorkflow,
    payload: object,
    new_id: Callable[[], str] = _new_id,
) -> ApiResult:
    try:
        req = CreateCaseRequest.model_validate(payload)
    except ValidationError as err:
        return _invalid(err)

    case_id = new_id()
    await store.create(case_id)
    referral = Referral(
        patient_ref=f"synthetic-{case_id[:8]}",
        payer=req.payer,
        requested_service=req.requested_service,
        clinical_notes=req.clinical_notes,
    )
    try:
        await start_workflow(
            case_id,
            {
                "case_id": case_id,
                "referral": referral.model_dump(),
                "strict_payer": req.strict_payer,
            },
        )
    except Exception:  # noqa: BLE001 - any failure to start must be recorded, not hidden
        await store.apply(
            case_id, Event.STEP_FAILED, actor=SYSTEM, detail="processing did not start"
        )
        return ApiResult(502, {"error": "could not start processing", "case_id": case_id})
    return ApiResult(202, {"case_id": case_id, "state": "RECEIVED"})


async def get_case(store: CaseStore, case_id: str) -> ApiResult:
    case = await store.get(case_id)
    if case is None:
        return ApiResult(404, {"error": "case not found"})
    history = [
        {
            "event": e.event.value,
            "from": e.from_state.value,
            "to": e.to_state.value,
            "actor": e.actor,
            "at": e.at,
            "detail": e.detail,
        }
        for e in await store.history(case_id)
    ]
    return ApiResult(
        200,
        {
            "case_id": case.id,
            "state": case.state.value,
            "data": case.data,
            "history": history,
        },
    )


async def post_decision(
    store: CaseStore, notify: NotifyWorkflow, case_id: str, payload: object
) -> ApiResult:
    try:
        req = DecisionRequest.model_validate(payload)
    except ValidationError as err:
        return _invalid(err)

    try:
        case = await record_decision(store, case_id, req.reviewer, req.approved, req.note)
    except CaseNotFound:
        return ApiResult(404, {"error": "case not found"})
    except IllegalTransition as err:
        return ApiResult(
            409, {"error": "this case cannot take a decision now", "state": err.state.value}
        )

    # The decision is already saved. Waking the waiting workflow is best effort:
    # if it has already finished or timed out, the saved state is still correct.
    notified = True
    try:
        await notify(case_id)
    except Exception:  # noqa: BLE001
        notified = False
    return ApiResult(
        200, {"case_id": case_id, "state": case.state.value, "workflow_notified": notified}
    )