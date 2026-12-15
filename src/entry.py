"""The only file that knows about Cloudflare.

It does two jobs:
  1. Worker: turns an HTTP request into one call to priorauth.app.handle.
  2. Workflow: runs a case step by step, then waits for a human decision.

All real logic lives in the priorauth package and is tested offline.
Anything here that cannot be tested offline is kept deliberately thin.
"""

import contextlib
import json
import time
from typing import Any

from workers import Response, WorkerEntrypoint, WorkflowEntrypoint

from priorauth.api import ApiResult
from priorauth.app import Deps, handle, parse_cap
from priorauth.d1 import D1Db
from priorauth.heuristics import OfflineLlm
from priorauth.llm import Llm
from priorauth.ratelimit import RateLimiter
from priorauth.schemas import Referral
from priorauth.sqlstore import SqlCaseStore
from priorauth.usage import StatsReader, UsageStore, log, metered_step, route_of
from priorauth.workersai import DEFAULT_MODEL, WorkersAiLlm
from priorauth.workflow import expire_if_waiting, run_post_approval, run_until_approval

APPROVAL_EVENT = "approval-received"
APPROVAL_TIMEOUT = "24 hours"

_SECURITY_HEADERS = {
    "content-type": "application/json",
    "cache-control": "no-store",
    "x-content-type-options": "nosniff",
}


def _plain(value: Any) -> Any:
    """Turn a JavaScript-backed value into plain Python if it is one."""
    return value.to_py() if hasattr(value, "to_py") else value


def _text_or_none(value: Any) -> str | None:
    """Only real strings count; a missing value from JavaScript becomes None."""
    return value if isinstance(value, str) else None


def _secret(env: Any, name: str) -> str | None:
    """A configured secret, without surrounding whitespace (a piped `secret put` can add a
    newline). An empty value counts as missing, so the service stays closed."""
    value = _text_or_none(getattr(env, name, None))
    return value.strip() or None if value is not None else None


def _reply(result: ApiResult) -> Any:
    return Response(
        json.dumps(result.body),
        status=result.status,
        headers={**_SECURITY_HEADERS, **result.headers},
    )


def _llm(env: Any) -> Llm:
    """The offline model unless the config asks for Workers AI (see wrangler.ai.jsonc)."""
    wanted = _text_or_none(getattr(env, "LLM_MODE", None)) == "workers-ai"
    if not wanted or getattr(env, "AI", None) is None:
        return OfflineLlm()
    model = _text_or_none(getattr(env, "AI_MODEL", None)) or DEFAULT_MODEL
    gateway = _text_or_none(getattr(env, "AI_GATEWAY_ID", None)) or "default"

    async def run(model_name: str, payload: dict[str, Any]) -> object:
        # These two only exist inside the Workers runtime, so import them here.
        from js import Object
        from pyodide.ffi import to_js

        args = to_js(payload, dict_converter=Object.fromEntries)
        options = to_js({"gateway": {"id": gateway}}, dict_converter=Object.fromEntries)
        try:
            return _plain(await env.AI.run(model_name, args, options))
        except Exception as err:  # noqa: BLE001
            # The gateway adds logging and limits, but it is not essential. If the call
            # through it fails, log why and call the model directly once.
            log("gateway_error", gateway=gateway, error=f"{type(err).__name__}: {str(err)[:200]}")
            return _plain(await env.AI.run(model_name, args))

    return WorkersAiLlm(run, model)


class Default(WorkerEntrypoint):
    async def _start_workflow(self, case_id: str, params: dict[str, object]) -> None:
        await self.env.WF.create(id=case_id, params=params)

    async def _notify(self, case_id: str) -> None:
        instance = await self.env.WF.get(case_id)
        await instance.send_event(type=APPROVAL_EVENT, payload={"decided": True})

    async def fetch(self, request: Any) -> Any:
        started = time.perf_counter()
        db = D1Db(self.env.DB)
        deps = Deps(
            store=SqlCaseStore(db),
            start_workflow=self._start_workflow,
            notify=self._notify,
            limiter=RateLimiter(db),
            client_token=_secret(self.env, "CLIENT_TOKEN"),
            reviewer_token=_secret(self.env, "REVIEWER_TOKEN"),
            daily_create_cap=parse_cap(getattr(self.env, "DAILY_CASE_CAP", None)),
            stats=StatsReader(db),
        )
        path = request.url.split("?")[0].split("://", 1)[-1].partition("/")[2]
        result = await handle(
            deps,
            request.method,
            path,
            lambda name: _text_or_none(request.headers.get(name)),
            request.text,
        )
        # One line per request: method, route, status and time. No headers, bodies or tokens.
        log(
            "request",
            method=request.method,
            route=route_of(path),
            status=result.status,
            ms=round((time.perf_counter() - started) * 1000),
        )
        return _reply(result)


class CaseWorkflow(WorkflowEntrypoint):
    async def run(self, event: Any, step: Any) -> dict[str, str]:
        params = _plain(event["payload"])
        case_id = str(params["case_id"])
        referral = Referral.model_validate(params["referral"])
        db = D1Db(self.env.DB)
        store = SqlCaseStore(db)
        usage = UsageStore(db)

        @step.do("process")
        async def process() -> dict[str, str]:
            # Safe to retry: run_until_approval resumes from the saved state.
            llm = _llm(self.env)

            async def work() -> str:
                case = await run_until_approval(store, llm, case_id, referral)
                return case.state.value

            return {"state": await metered_step(case_id, "process", llm, usage, work)}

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
            log("step", case_id=case_id, step="settle", state=case.state.value, ok=True)
            return {"state": case.state.value}

        settled = await settle()
        if settled["state"] != "APPROVED":
            return settled  # rejected, expired, or failed: nothing more to do

        @step.do("payer-and-appeal")
        async def payer_and_appeal() -> dict[str, str]:
            # Simulated payer, then an appeal draft if it has grounds. Safe to retry.
            strict = bool(params.get("strict_payer", False))
            llm = _llm(self.env)

            async def work() -> str:
                case = await run_post_approval(
                    store, llm, case_id, referral, strict_payer=strict
                )
                return case.state.value

            return {"state": await metered_step(case_id, "payer-and-appeal", llm, usage, work)}

        return await payer_and_appeal()
