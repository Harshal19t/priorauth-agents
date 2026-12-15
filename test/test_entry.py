"""The Cloudflare layer (src/entry.py), run against fakes of the Workers runtime.

entry.py imports `workers` (and, for Workers AI, `js` and `pyodide.ffi`), which only
exist inside Cloudflare. Here they are replaced by small fakes, so the real Worker and
Workflow classes run end to end on a laptop: HTTP in, D1 rows, workflow steps, logs.
"""

import json
import re
import sqlite3
import sys
import types
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from priorauth.heuristics import OfflineLlm
from priorauth.llm import LlmRequest

MIGRATIONS = sorted((Path(__file__).parent.parent / "migrations").glob("*.sql"))
CLIENT = "c" * 32
REVIEWER = "r" * 32
NOTE = "Low back pain for 8 weeks. Tried physical therapy and ibuprofen. No red flags."


# --- fakes of the Cloudflare runtime -------------------------------------------------

class _Response:
    def __init__(self, body: str, status: int = 200, headers: dict[str, str] | None = None):
        self.body, self.status, self.headers = body, status, headers or {}

    def json(self) -> Any:
        return json.loads(self.body)


class _Entrypoint:
    def __init__(self, env: Any) -> None:
        self.env = env


def _install_fake_runtime() -> None:
    workers = types.ModuleType("workers")
    workers.Response = _Response  # type: ignore[attr-defined]
    workers.WorkerEntrypoint = _Entrypoint  # type: ignore[attr-defined]
    workers.WorkflowEntrypoint = _Entrypoint  # type: ignore[attr-defined]
    js = types.ModuleType("js")
    js.Object = SimpleNamespace(fromEntries=dict)  # type: ignore[attr-defined]
    pyodide = types.ModuleType("pyodide")
    ffi = types.ModuleType("pyodide.ffi")
    ffi.to_js = lambda value, dict_converter=None: value  # type: ignore[attr-defined]
    sys.modules.update({"workers": workers, "js": js, "pyodide": pyodide, "pyodide.ffi": ffi})


_install_fake_runtime()
import entry


class _Statement:
    def __init__(self, conn: sqlite3.Connection, sql: str, params: tuple[Any, ...] = ()):
        self.conn, self.sql, self.params = conn, sql, params

    def bind(self, *params: Any) -> "_Statement":
        return _Statement(self.conn, self.sql, params)

    async def first(self) -> dict[str, Any] | None:
        return self.conn.execute(self.sql, self.params).fetchone()

    async def all(self) -> dict[str, Any]:
        return {"results": self.conn.execute(self.sql, self.params).fetchall()}

    async def run(self) -> dict[str, Any]:
        with self.conn:
            return {"meta": {"changes": self.conn.execute(self.sql, self.params).rowcount}}


class FakeD1:
    def __init__(self) -> None:
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = lambda cur, row: {
            col[0]: value for col, value in zip(cur.description, row, strict=True)
        }
        for path in MIGRATIONS:
            self.conn.executescript(path.read_text())

    def prepare(self, sql: str) -> _Statement:
        return _Statement(self.conn, sql)

    async def batch(self, statements: list[_Statement]) -> list[dict[str, Any]]:
        with self.conn:
            return [
                {"meta": {"changes": self.conn.execute(s.sql, s.params).rowcount}}
                for s in statements
            ]


class FakeWorkflows:
    def __init__(self) -> None:
        self.created: dict[str, dict[str, Any]] = {}
        self.events: list[str] = []

    async def create(self, id: str, params: dict[str, Any]) -> None:
        self.created[id] = params

    async def get(self, id: str) -> Any:
        async def send_event(type: str, payload: Any) -> None:
            self.events.append(id)

        return SimpleNamespace(send_event=send_event)


class FakeAI:
    """Answers like Workers AI, using the offline model's logic, and records the gateway."""

    def __init__(self, gateway_fails: bool = False, always_fails: bool = False) -> None:
        self.gateways: list[str | None] = []
        self.models: list[str] = []
        self.gateway_fails, self.always_fails = gateway_fails, always_fails

    async def run(
        self, model: str, payload: dict[str, Any], options: dict[str, Any] | None = None
    ) -> Any:
        self.models.append(model)
        self.gateways.append(options["gateway"]["id"] if options else None)
        if self.always_fails or (self.gateway_fails and options):
            raise RuntimeError("AiError: 5007: gateway not found")
        user = payload["messages"][1]["content"]
        task = re.match(r"Task: (\w+)\.", user)
        data = re.search(r"<data>\n(.*)\n</data>", user, re.DOTALL)
        assert task and data
        req = LlmRequest(
            task=task.group(1),  # type: ignore[arg-type]
            system=payload["messages"][0]["content"],
            input=json.loads(data.group(1)),
        )
        answer = await OfflineLlm().generate_json(req)
        return {"response": answer, "usage": {"prompt_tokens": 400, "completion_tokens": 60}}


class FakeStep:
    """Runs workflow steps in order. wait_for_event calls `on_wait` (or times out)."""

    def __init__(self, on_wait: Callable[[], Any] | None = None) -> None:
        self.on_wait = on_wait
        self.names: list[str] = []

    def do(self, name: str) -> Callable[[Any], Any]:
        def register(fn: Any) -> Any:
            async def run() -> Any:
                self.names.append(name)
                return await fn()

            return run

        return register

    async def wait_for_event(self, name: str, event_type: str, timeout: str) -> None:
        if self.on_wait is None:
            raise TimeoutError("no decision in 24 hours")
        await self.on_wait()


def make_env(**extra: Any) -> SimpleNamespace:
    return SimpleNamespace(
        DB=FakeD1(), WF=FakeWorkflows(), CLIENT_TOKEN=CLIENT, REVIEWER_TOKEN=REVIEWER, **extra
    )


async def request(
    env: Any, method: str, path: str, token: str | None = None, body: Any = None
) -> _Response:
    headers = {"authorization": f"Bearer {token}"} if token else {}

    async def text() -> str:
        return "" if body is None else json.dumps(body)

    req = SimpleNamespace(
        url=f"https://priorauth.example.workers.dev{path}",
        method=method,
        headers=SimpleNamespace(get=lambda name: headers.get(name.lower())),
        text=text,
    )
    return await entry.Default(env).fetch(req)  # type: ignore[no-any-return]


async def create(env: Any, note: str = NOTE, **extra: Any) -> str:
    body = {"requested_service": "lumbar MRI", "clinical_notes": note, **extra}
    res = await request(env, "POST", "/cases", CLIENT, body)
    assert res.status == 202, res.body
    return str(res.json()["case_id"])


async def run_workflow(env: Any, case_id: str, step: FakeStep) -> dict[str, str]:
    event = {"payload": env.WF.created[case_id]}
    return await entry.CaseWorkflow(env).run(event, step)  # type: ignore[no-any-return]


def log_lines(capsys: pytest.CaptureFixture[str]) -> list[dict[str, Any]]:
    return [json.loads(line) for line in capsys.readouterr().out.splitlines() if line]


# --- the tests -----------------------------------------------------------------------

async def test_a_case_runs_end_to_end_through_the_cloudflare_layer(
    capsys: pytest.CaptureFixture[str],
) -> None:
    env = make_env()
    case_id = await create(env)

    async def reviewer_approves() -> None:
        res = await request(
            env, "POST", f"/cases/{case_id}/decision", REVIEWER,
            {"reviewer": "dr-lee", "approved": True},
        )
        assert res.status == 200

    step = FakeStep(on_wait=reviewer_approves)
    result = await run_workflow(env, case_id, step)

    assert result == {"state": "PAYER_APPROVED"}
    assert step.names == ["process", "settle", "payer-and-appeal"]
    assert env.WF.events == [case_id]  # the decision woke the workflow

    res = await request(env, "GET", f"/cases/{case_id}", CLIENT)
    assert res.json()["state"] == "PAYER_APPROVED"
    assert res.headers["x-content-type-options"] == "nosniff"

    lines = log_lines(capsys)
    requests = [line for line in lines if line["kind"] == "request"]
    assert [(r["route"], r["status"]) for r in requests] == [
        ("/cases", 202), ("/cases/:id/decision", 200), ("/cases/:id", 200),
    ]
    assert [s["step"] for s in lines if s["kind"] == "step"] == [
        "process", "settle", "payer-and-appeal",
    ]
    assert "back pain" not in json.dumps(lines)  # no clinical text in logs


async def test_no_decision_in_time_expires_the_case() -> None:
    env = make_env()
    case_id = await create(env)
    assert await run_workflow(env, case_id, FakeStep(on_wait=None)) == {"state": "EXPIRED"}


async def test_a_rejected_case_stops_before_the_payer() -> None:
    env = make_env()
    case_id = await create(env)

    async def reviewer_rejects() -> None:
        await request(
            env, "POST", f"/cases/{case_id}/decision", REVIEWER,
            {"reviewer": "dr-lee", "approved": False},
        )

    step = FakeStep(on_wait=reviewer_rejects)
    assert await run_workflow(env, case_id, step) == {"state": "REJECTED"}
    assert "payer-and-appeal" not in step.names


async def test_production_settings_use_workers_ai_through_the_default_gateway() -> None:
    prod = json.loads(
        re.sub(r"^\s*//.*$", "", (Path(__file__).parent.parent / "wrangler.prod.jsonc")
               .read_text(), flags=re.MULTILINE)
    )
    ai = FakeAI()
    env = make_env(AI=ai, **prod["vars"])
    # NSAIDs only: a strict payer denies for missing physical therapy, which the appeal disputes.
    note = "Low back pain for 8 weeks. Tried ibuprofen. No red flags."
    case_id = await create(env, note, strict_payer=True)

    async def approve() -> None:
        await request(
            env, "POST", f"/cases/{case_id}/decision", REVIEWER,
            {"reviewer": "dr-lee", "approved": True},
        )

    result = await run_workflow(env, case_id, FakeStep(on_wait=approve))

    assert result == {"state": "APPEAL_DRAFTED"}
    assert set(ai.gateways) == {"default"}  # the only gateway Cloudflare creates by itself
    assert set(ai.models) == {prod["vars"]["AI_MODEL"]}

    stats = (await request(env, "GET", "/stats", REVIEWER)).json()
    assert stats["model_today"]["calls"] == len(ai.models) == 3  # intake, coding, appeal
    assert stats["model_today"]["input_tokens"] == 3 * 400
    assert stats["model_today"]["est_cost_usd"] > 0
    assert stats["cases_by_state"] == {"APPEAL_DRAFTED": 1}
    assert stats["daily_case_cap"] == int(prod["vars"]["DAILY_CASE_CAP"])


async def test_a_bad_cap_setting_falls_back_to_the_default() -> None:
    env = make_env(DAILY_CASE_CAP="lots")
    stats = (await request(env, "GET", "/stats", REVIEWER)).json()
    assert stats["daily_case_cap"] == 200


async def test_missing_tokens_keep_everything_but_health_closed() -> None:
    env = make_env()
    env.CLIENT_TOKEN = None
    assert (await request(env, "GET", "/health")).status == 200
    assert (await request(env, "POST", "/cases", CLIENT, {})).status == 503


async def test_secrets_with_a_trailing_newline_still_work() -> None:
    env = make_env()
    env.CLIENT_TOKEN = CLIENT + "\r\n"  # what a piped `wrangler secret put` can store
    assert (await request(env, "POST", "/cases", CLIENT, {})).status == 422  # authenticated
    env.CLIENT_TOKEN = "   "
    assert (await request(env, "POST", "/cases", CLIENT, {})).status == 503  # blank = missing


PROD_VARS = {"LLM_MODE": "workers-ai", "AI_MODEL": "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
             "AI_GATEWAY_ID": "default"}


async def test_if_the_gateway_fails_the_model_is_called_directly(
    capsys: pytest.CaptureFixture[str],
) -> None:
    ai = FakeAI(gateway_fails=True)
    env = make_env(AI=ai, **PROD_VARS)
    case_id = await create(env)
    result = await run_workflow(env, case_id, FakeStep(on_wait=None))
    assert result == {"state": "EXPIRED"}  # processed fine, then nobody decided
    assert ai.gateways == ["default", None, "default", None]  # intake, coding
    lines = log_lines(capsys)
    assert sum(line["kind"] == "gateway_error" for line in lines) == 2
    assert "gateway not found" in json.dumps(lines)


async def test_a_failing_model_call_is_explained_in_the_step_log(
    capsys: pytest.CaptureFixture[str],
) -> None:
    env = make_env(AI=FakeAI(always_fails=True), **PROD_VARS)
    case_id = await create(env)
    assert await run_workflow(env, case_id, FakeStep()) == {"state": "FAILED"}
    (step,) = [line for line in log_lines(capsys) if line["kind"] == "step"]
    assert step["ok"] is False and step["model_failures"] == 2
    assert step["model_errors"] and "gateway not found" in step["model_errors"][0]
