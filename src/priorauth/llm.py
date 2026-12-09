"""The contract between our agents and any language model."""

from dataclasses import dataclass
from typing import Literal, Protocol

Task = Literal["intake", "coding", "appeal"]


@dataclass(frozen=True)
class LlmRequest:
    task: Task
    system: str
    input: dict
    retry_hint: str | None = None


class Llm(Protocol):
    async def generate_json(self, req: LlmRequest) -> object: ...


class StepError(Exception):
    def __init__(self, step: str, reason: str) -> None:
        super().__init__(f"{step}: {reason}")
        self.step = step
        self.reason = reason
