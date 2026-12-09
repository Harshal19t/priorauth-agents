"""The case lifecycle: which states exist and which moves between them are legal.

Pure logic, no I/O. Every change of state in the system goes through
transition(), so an illegal move (like approving twice) is impossible.
"""

from enum import StrEnum


class State(StrEnum):
    RECEIVED = "RECEIVED"
    INTAKE_DONE = "INTAKE_DONE"
    CODED = "CODED"
    POLICY_CHECKED = "POLICY_CHECKED"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    APPROVED = "APPROVED"  # a person approved submission; the payer has not answered yet
    PAYER_APPROVED = "PAYER_APPROVED"  # the payer approved: finished
    PAYER_DENIED = "PAYER_DENIED"  # the payer denied; deciding whether an appeal has grounds
    APPEAL_DRAFTED = "APPEAL_DRAFTED"  # a checked letter waits for a person to review it
    DENIED_NO_APPEAL = "DENIED_NO_APPEAL"  # denied, no grounds: a person gathers information
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"  # nobody answered in time
    FAILED = "FAILED"  # a step failed closed; a person must look


class Event(StrEnum):
    INTAKE_COMPLETED = "INTAKE_COMPLETED"
    CODING_COMPLETED = "CODING_COMPLETED"
    POLICY_COMPLETED = "POLICY_COMPLETED"
    APPROVAL_REQUESTED = "APPROVAL_REQUESTED"
    REVIEWER_APPROVED = "REVIEWER_APPROVED"
    REVIEWER_REJECTED = "REVIEWER_REJECTED"
    TIMED_OUT = "TIMED_OUT"
    PAYER_APPROVED = "PAYER_APPROVED"
    PAYER_DENIED = "PAYER_DENIED"
    APPEAL_DRAFTED = "APPEAL_DRAFTED"
    APPEAL_NOT_POSSIBLE = "APPEAL_NOT_POSSIBLE"
    STEP_FAILED = "STEP_FAILED"


TERMINAL = frozenset(
    {
        State.PAYER_APPROVED,
        State.APPEAL_DRAFTED,
        State.DENIED_NO_APPEAL,
        State.REJECTED,
        State.EXPIRED,
        State.FAILED,
    }
)

# (current state, event) -> next state. Anything not listed is illegal.
_TRANSITIONS: dict[tuple[State, Event], State] = {
    (State.RECEIVED, Event.INTAKE_COMPLETED): State.INTAKE_DONE,
    (State.INTAKE_DONE, Event.CODING_COMPLETED): State.CODED,
    (State.CODED, Event.POLICY_COMPLETED): State.POLICY_CHECKED,
    (State.POLICY_CHECKED, Event.APPROVAL_REQUESTED): State.AWAITING_APPROVAL,
    (State.AWAITING_APPROVAL, Event.REVIEWER_APPROVED): State.APPROVED,
    (State.AWAITING_APPROVAL, Event.REVIEWER_REJECTED): State.REJECTED,
    (State.AWAITING_APPROVAL, Event.TIMED_OUT): State.EXPIRED,
    (State.APPROVED, Event.PAYER_APPROVED): State.PAYER_APPROVED,
    (State.APPROVED, Event.PAYER_DENIED): State.PAYER_DENIED,
    (State.PAYER_DENIED, Event.APPEAL_DRAFTED): State.APPEAL_DRAFTED,
    (State.PAYER_DENIED, Event.APPEAL_NOT_POSSIBLE): State.DENIED_NO_APPEAL,
}
# A failure can happen at any point until the case is finished.
for _state in State:
    if _state not in TERMINAL:
        _TRANSITIONS[(_state, Event.STEP_FAILED)] = State.FAILED


class IllegalTransition(Exception):
    def __init__(self, state: State, event: Event) -> None:
        super().__init__(f"cannot apply {event} while in {state}")
        self.state = state
        self.event = event


def transition(state: State, event: Event) -> State:
    """Return the next state, or raise IllegalTransition."""
    try:
        return _TRANSITIONS[(state, event)]
    except KeyError:
        raise IllegalTransition(state, event) from None


def is_terminal(state: State) -> bool:
    return state in TERMINAL


def legal_events(state: State) -> set[Event]:
    return {event for (s, event) in _TRANSITIONS if s == state}