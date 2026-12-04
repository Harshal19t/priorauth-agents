"""The workflow: intake -> coding -> policy. Code controls the path."""

from dataclasses import dataclass

from priorauth.agents import run_coding, run_intake
from priorauth.llm import Llm
from priorauth.policy import evaluate_policy
from priorauth.schemas import CodingResult, IntakeResult, PolicyResult, Referral


@dataclass(frozen=True)
class PipelineResult:
    intake: IntakeResult
    coding: CodingResult
    policy: PolicyResult


async def run_pipeline(llm: Llm, referral: Referral) -> PipelineResult:
    intake = await run_intake(llm, referral)
    coding = await run_coding(llm, intake)
    policy = evaluate_policy(intake, coding.cpt)
    return PipelineResult(intake=intake, coding=coding, policy=policy)