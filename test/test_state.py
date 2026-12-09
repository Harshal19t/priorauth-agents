import pytest

from priorauth.state import (
    TERMINAL,
    Event,
    IllegalTransition,
    State,
    is_terminal,
    legal_events,
    transition,
)

HAPPY_PATH = [
    (Event.INTAKE_COMPLETED, State.INTAKE_DONE),
    (Event.CODING_COMPLETED, State.CODED),
    (Event.POLICY_COMPLETED, State.POLICY_CHECKED),
    (Event.APPROVAL_REQUESTED, State.AWAITING_APPROVAL),
    (Event.REVIEWER_APPROVED, State.APPROVED),
]


def test_happy_path_walks_every_state_in_order() -> None:
    state = State.RECEIVED
    for event, expected in HAPPY_PATH:
        state = transition(state, event)
        assert state == expected


POST_APPROVAL_PATHS = [
    ([Event.PAYER_APPROVED], State.PAYER_APPROVED),
    ([Event.PAYER_DENIED, Event.APPEAL_DRAFTED], State.APPEAL_DRAFTED),
    ([Event.PAYER_DENIED, Event.APPEAL_NOT_POSSIBLE], State.DENIED_NO_APPEAL),
]


@pytest.mark.parametrize(("events", "final"), POST_APPROVAL_PATHS)
def test_after_approval_the_payer_answers_and_an_appeal_may_follow(
    events: list[Event], final: State
) -> None:
    state = State.APPROVED
    for event in events:
        state = transition(state, event)
    assert state == final and is_terminal(state)


def test_approval_alone_is_not_the_end() -> None:
    assert not is_terminal(State.APPROVED)


def test_an_appeal_cannot_skip_the_payer_denial() -> None:
    with pytest.raises(IllegalTransition):
        transition(State.APPROVED, Event.APPEAL_DRAFTED)
    with pytest.raises(IllegalTransition):
        transition(State.PAYER_APPROVED, Event.APPEAL_DRAFTED)


def test_reviewer_can_reject() -> None:
    assert transition(State.AWAITING_APPROVAL, Event.REVIEWER_REJECTED) == State.REJECTED


def test_unanswered_approval_expires() -> None:
    assert transition(State.AWAITING_APPROVAL, Event.TIMED_OUT) == State.EXPIRED


def test_steps_cannot_be_skipped() -> None:
    with pytest.raises(IllegalTransition):
        transition(State.RECEIVED, Event.CODING_COMPLETED)
    with pytest.raises(IllegalTransition):
        transition(State.CODED, Event.APPROVAL_REQUESTED)


def test_approval_before_it_is_requested_is_illegal() -> None:
    with pytest.raises(IllegalTransition):
        transition(State.POLICY_CHECKED, Event.REVIEWER_APPROVED)


def test_approving_twice_is_illegal() -> None:
    state = transition(State.AWAITING_APPROVAL, Event.REVIEWER_APPROVED)
    with pytest.raises(IllegalTransition):
        transition(state, Event.REVIEWER_APPROVED)


def test_late_approval_after_expiry_is_illegal() -> None:
    state = transition(State.AWAITING_APPROVAL, Event.TIMED_OUT)
    with pytest.raises(IllegalTransition):
        transition(state, Event.REVIEWER_APPROVED)


@pytest.mark.parametrize("state", sorted(TERMINAL))
@pytest.mark.parametrize("event", list(Event))
def test_finished_cases_accept_nothing(state: State, event: Event) -> None:
    assert is_terminal(state)
    with pytest.raises(IllegalTransition):
        transition(state, event)


@pytest.mark.parametrize("state", [s for s in State if s not in TERMINAL])
def test_any_unfinished_case_can_fail(state: State) -> None:
    assert transition(state, Event.STEP_FAILED) == State.FAILED


def test_no_unfinished_state_is_a_dead_end() -> None:
    for state in State:
        if not is_terminal(state):
            assert legal_events(state), state


def test_every_state_is_reachable_from_received() -> None:
    seen = {State.RECEIVED}
    frontier = [State.RECEIVED]
    while frontier:
        current = frontier.pop()
        for event in legal_events(current):
            nxt = transition(current, event)
            if nxt not in seen:
                seen.add(nxt)
                frontier.append(nxt)
    assert seen == set(State)


def test_states_round_trip_as_plain_strings_for_the_database() -> None:
    assert State("AWAITING_APPROVAL") is State.AWAITING_APPROVAL
    assert State.CODED == "CODED"