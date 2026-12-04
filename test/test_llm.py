import dataclasses

import pytest

from priorauth.llm import Llm, LlmRequest, StepError


def make_request() -> LlmRequest:
    return LlmRequest(task="intake", system="extract fields", input={"note": "hello"})


def test_retry_hint_defaults_to_none() -> None:
    assert make_request().retry_hint is None


def test_request_is_frozen() -> None:
    req = make_request()
    with pytest.raises(dataclasses.FrozenInstanceError):
        req.task = "coding"  # type: ignore[misc]


def test_step_error_carries_step_and_reason() -> None:
    err = StepError("intake", "invalid output after retry")
    assert err.step == "intake"
    assert err.reason == "invalid output after retry"
    assert str(err) == "intake: invalid output after retry"


async def test_plain_class_counts_as_llm() -> None:
    class FakeLlm:
        async def generate_json(self, req: LlmRequest) -> object:
            return {"echo": req.task}

    llm: Llm = FakeLlm()  # mypy checks this line: no inheritance needed
    assert await llm.generate_json(make_request()) == {"echo": "intake"}