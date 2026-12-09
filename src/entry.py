"""The only file that knows about Cloudflare.

It does two jobs:
  1. Worker: turns HTTP requests into calls to priorauth.api.
  2. Workflow: runs a case step by step, then waits for a human decision.

All real logic lives in the priorauth package and is tested offline.
Anything here that cannot be tested offline is kept deliberately thin.
"""

import contextlib
import json
from typing import Any

from workers import Response, WorkerEntrypoint, WorkflowEntrypoint

from priorauth.api import ApiResult, create_case, get_case, post_decision
from priorauth.d1 import D1Db
from priorauth.heuristics import OfflineLlm
from priorauth.schemas import Referral
from priorauth.sqlstore import SqlCaseStore
from priorauth.workflow import expire_if_waiting, run_post_approval, run_until_approval

APPROVAL_EVENT = "approval-received"
APPROVAL_TIMEOUT = "24 hours"


def _plain(value: Any) -> Any:
    """Turn a JavaScript-backed value into plain Python if it is one."""
    return value.to_py() if hasattr(value, "to_py") else value


def _reply(result: ApiResult) -> Any:
    return Response(
        json.dumps(result.body),
        status=result.status,
        headers={"content-type": "application/json"},
    )


async def _read_json(request: Any) -> object:
    """Parse the body ourselves. A bad body becomes None, which the API rejects with 422."""
    try:
        return json.loads(await request.text())
    except ValueError:
        return None


class Default(WorkerEntrypoint):
    def _store(self) -> SqlCaseStore:
        return SqlCaseStore(D1Db(self.env.DB))

    async def _start_workflow(self, case_id: str, params: dict[str, object]) -> None:
        await self.env.WF.create(id=case_id, params=params)

    async def _notify(self, case_id: str) -> None:
        instance = await self.env.WF.get(case_id)
        await instance.send_event(type=APPROVAL_EVENT, payload={"decided": True})

    async def fetch(self, request: Any) -> Any:
        path = request.url.split("?")[0].split("://", 1)[-1].partition("/")[2].strip("/")
        parts = path.split("/") if path else []
        method = request.method

        if parts == ["health"]:
            return _reply(ApiResult(200, {"status": "ok"}))
        if parts == ["cases"] and method == "POST":
            return _reply(
                await create_case(self._store(), self._start_workflow, await _read_json(request))
            )
        if len(parts) == 2 and parts[0] == "cases" and method == "GET":
            return _reply(await get_case(self._store(), parts[1]))
        if len(parts) == 3 and parts[0] == "cases" and parts[2] == "decision" and method == "POST":
            return _reply(
                await post_decision(
                    self._store(), self._notify, parts[1], await _read_json(request)
                )
            )
        return _reply(ApiResult(404, {"error": "not found"}))


class CaseWorkflow(WorkflowEntrypoint):
    async def run(self, event: Any, step: Any) -> dict[str, str]:
        params = _plain(event["payload"])
        case_id = str(params["case_id"])
        referral = Referral.model_validate(params["referral"])
        store = SqlCaseStore(D1Db(self.env.DB))

        @step.do("process")
        async def process() -> dict[str, str]:
            # Safe to retry: run_until_approval resumes from the saved state.
            case = await run_until_approval(store, OfflineLlm(), case_id, referral)
            return {"state": case.state.value}

        processed = await process()
        if processed["state"] != "AWAITING_APPROVAL":
            return processed  # failed closed: a person must look

        # A timeout surfaces as an exception. Either way, `settle` below checks the saved state.
        with contextlib.suppress(Exception):
            await step.wait_for_event("await-approval", APPROVAL_EVENT, timeout=APPROVAL_TIMEOUT)

        @step.do("settle")
        async def settle() -> dict[str, str]:
            # If a decision was saved, this changes nothing. If not, the case expires.
            case = await expire_if_waiting(store, case_id)
            return {"state": case.state.value}

        settled = await settle()
        if settled["state"] != "APPROVED":
            return settled  # rejected, expired, or failed: nothing more to do

        @step.do("payer-and-appeal")
        async def payer_and_appeal() -> dict[str, str]:
            # Simulated payer, then an appeal draft if it has grounds. Safe to retry.
            case = await run_post_approval(
                store, OfflineLlm(), case_id, referral, strict_payer=bool(params.get("strict_payer", False))
            )
            return {"state": case.state.value}

        return await payer_and_appeal()