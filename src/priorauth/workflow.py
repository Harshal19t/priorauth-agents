"""Runs a case through its lifecycle, saving every step to the store.

Plain Python, no Cloudflare. The Cloudflare Workflow (later) will call these
same functions, so the real logic is testable offline.

Each function looks at the case's saved state first, so running it again
after a crash resumes where it stopped and never repeats a finished step
(and never pays for a second model call).
"""

from priorauth.agents import run_coding, run_intake
from priorauth.llm import Llm, StepError
from priorauth.policy import evaluate_policy
from priorauth.schemas import CodingResult, IntakeResult, Referral
from priorauth.state import Event, State
from priorauth.store import Case, CaseNotFound, CaseStore

SYSTEM = "system"


async def _fail(store: CaseStore, case_id: str, err: StepError) -> Case:
    """A step failed closed: record why and stop. A person must look."""
    return await store.apply(
        case_id,
        Event.STEP_FAILED,
        actor=SYSTEM,
        detail=str(err),
        data={"error": str(err), "failed_step": err.step},
    )


async def run_until_approval(
    store: CaseStore, llm: Llm, case_id: str, referral: Referral
) -> Case:
    """Run every step up to 'awaiting approval'. Safe to call again after a crash."""
    case = await store.get(case_id)
    if case is None:
        raise CaseNotFound(case_id)

    try:
        if case.state == State.RECEIVED:
            intake = await run_intake(llm, referral)
            case = await store.apply(
                case_id,
                Event.INTAKE_COMPLETED,
                actor=SYSTEM,
                data={"intake": intake.model_dump()},
            )

        if case.state == State.INTAKE_DONE:
            intake = IntakeResult.model_validate(case.data["intake"])
            coding = await run_coding(llm, intake)
            case = await store.apply(
                case_id,
                Event.CODING_COMPLETED,
                actor=SYSTEM,
                detail=f"cpt={coding.cpt}",
                data={"coding": coding.model_dump()},
            )

        if case.state == State.CODED:
            intake = IntakeResult.model_validate(case.data["intake"])
            coding = CodingResult.model_validate(case.data["coding"])
            policy = evaluate_policy(intake, coding.cpt)
            case = await store.apply(
                case_id,
                Event.POLICY_COMPLETED,
                actor=SYSTEM,
                detail=f"decision={policy.decision}",
                data={"policy": policy.model_dump()},
            )
    except StepError as err:
        return await _fail(store, case_id, err)

    if case.state == State.POLICY_CHECKED:
        # Every case waits for a person, whatever the policy decision was.
        case = await store.apply(case_id, Event.APPROVAL_REQUESTED, actor=SYSTEM)
    return case


async def record_decision(
    store: CaseStore, case_id: str, reviewer: str, approved: bool, note: str | None = None
) -> Case:
    """Record the reviewer's decision. Raises IllegalTransition if not awaiting one."""
    event = Event.REVIEWER_APPROVED if approved else Event.REVIEWER_REJECTED
    return await store.apply(
        case_id,
        event,
        actor=reviewer,
        detail=note,
        data={"reviewer": reviewer, "reviewer_note": note},
    )


async def expire_if_waiting(store: CaseStore, case_id: str) -> Case:
    """Time ran out. Expire the case, unless a decision already arrived (a race)."""
    case = await store.get(case_id)
    if case is None:
        raise CaseNotFound(case_id)
    if case.state != State.AWAITING_APPROVAL:
        return case
    return await store.apply(case_id, Event.TIMED_OUT, actor=SYSTEM, detail="no decision in time")