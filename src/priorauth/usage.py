"""Observability and cost: what each case step cost, and a daily summary.

Three pieces, all plain Python and tested offline:

  log()           one JSON line per event. Cloudflare Workers Logs collects stdout, so
                  these lines are searchable in the dashboard (observability is on).
  metered_step()  runs one workflow step, measures the model calls it made, writes a
                  "step" log line and a row in model_usage.
  StatsReader     the numbers behind GET /stats: cases by state, today's model usage
                  and estimated cost, and how much of the daily case cap is left.

What is never logged or stored here: clinical notes, letters, model answers, tokens or
anything a patient said. Only ids, step names, states, counts and timings.

Telemetry must never break a case: if writing a usage row fails, the step's result
stands and a "telemetry_error" line is logged instead.
"""

import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from priorauth.sqlstore import Db

# Workers AI list prices, USD per million tokens (input, output), December 2026.
# Estimates only: the free plan's daily allowance means most use costs nothing.
PRICES: dict[str, tuple[float, float]] = {
    "@cf/meta/llama-3.1-8b-instruct": (0.282, 0.827),  # retired on the Workers binding
    "@cf/meta/llama-3.1-8b-instruct-fp8-fast": (0.045, 0.384),
    "@cf/meta/llama-3.3-70b-instruct-fp8-fast": (0.293, 2.253),
    "@cf/google/gemma-4-26b-a4b-it": (0.100, 0.300),
    "@cf/zai-org/glm-4.7-flash": (0.060, 0.400),
}

DAY_SECONDS = 86_400


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float | None:
    """Estimated USD at list price, or None for a model without a known price."""
    price = PRICES.get(model)
    if price is None:
        return None
    return input_tokens / 1e6 * price[0] + output_tokens / 1e6 * price[1]


def log(kind: str, **fields: Any) -> None:
    """Write one structured log line."""
    print(json.dumps({"kind": kind, **fields}, sort_keys=True, default=str))


def route_of(path: str) -> str:
    """Group request paths for logs: /cases/<id>/decision becomes /cases/:id/decision."""
    parts = [p for p in path.split("/") if p]
    if len(parts) >= 2 and parts[0] == "cases":
        parts[1] = ":id"
    return "/" + "/".join(parts)


def day_of(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, UTC).date().isoformat()


@dataclass(frozen=True)
class StepUsage:
    case_id: str
    step: str
    model: str
    calls: int
    failures: int
    input_tokens: int
    output_tokens: int
    seconds: float


class UsageStore:
    def __init__(self, db: Db, now: Callable[[], float] = time.time) -> None:
        self._db = db
        self._now = now

    async def record(self, usage: StepUsage) -> None:
        now = self._now()
        at = datetime.fromtimestamp(now, UTC).isoformat(timespec="seconds")
        await self._db.execute(
            "INSERT INTO model_usage (case_id, step, model, calls, failures, input_tokens, "
            "output_tokens, latency_ms, at, day) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                usage.case_id,
                usage.step,
                usage.model,
                usage.calls,
                usage.failures,
                usage.input_tokens,
                usage.output_tokens,
                round(usage.seconds * 1000),
                at,
                day_of(now),
            ),
        )


def _error_count(llm: object) -> int:
    stats = getattr(llm, "stats", None)
    return len(stats.error_samples) if stats is not None else 0


def _new_errors(llm: object, before: int) -> list[str]:
    """Provider error messages seen during this step (type and first 200 characters).
    These come from the model service, not from the note, so they are safe to log."""
    stats = getattr(llm, "stats", None)
    return list(stats.error_samples[before:]) if stats is not None else []


def _counters(llm: object) -> tuple[int, int, int, int, float]:
    stats = getattr(llm, "stats", None)
    if stats is None:  # the offline model makes no paid calls
        return (0, 0, 0, 0, 0.0)
    return (
        stats.calls,
        stats.failures,
        stats.input_tokens,
        stats.output_tokens,
        stats.seconds,
    )


async def metered_step(
    case_id: str,
    step: str,
    llm: object,
    usage: UsageStore | None,
    work: Callable[[], Awaitable[str]],
) -> str:
    """Run one step (work returns the case's state afterwards) and account for it."""
    before = _counters(llm)
    errors_before = _error_count(llm)
    started = time.perf_counter()
    state = "ERROR"
    try:
        state = await work()
        return state
    finally:
        after = _counters(llm)
        calls, failures, tin, tout, model_seconds = (a - b for a, b in zip(after, before, strict=True))
        model = str(getattr(llm, "model", "offline"))
        cost = estimate_cost(model, int(tin), int(tout))
        log(
            "step",
            case_id=case_id,
            step=step,
            state=state,
            ok=state not in {"FAILED", "ERROR"},
            ms=round((time.perf_counter() - started) * 1000),
            model=model,
            model_calls=calls,
            model_failures=failures,
            input_tokens=tin,
            output_tokens=tout,
            est_cost_usd=None if cost is None else round(cost, 6),
            model_errors=_new_errors(llm, errors_before),
        )
        if usage is not None and calls:
            try:
                await usage.record(
                    StepUsage(
                        case_id, step, model, int(calls), int(failures), int(tin), int(tout),
                        float(model_seconds),
                    )
                )
            except Exception as err:  # noqa: BLE001 - telemetry must never break a case
                log("telemetry_error", case_id=case_id, step=step, error=type(err).__name__)


class StatsReader:
    """Read-only numbers for GET /stats. Reviewer role only (see app.py)."""

    def __init__(self, db: Db, now: Callable[[], float] = time.time) -> None:
        self._db = db
        self._now = now

    async def _model_totals(self, where: str, params: tuple[object, ...]) -> dict[str, Any]:
        rows = await self._db.fetch_all(
            "SELECT model, SUM(calls) AS calls, SUM(failures) AS failures, "
            "SUM(input_tokens) AS tin, SUM(output_tokens) AS tout, SUM(latency_ms) AS ms "
            f"FROM model_usage {where} GROUP BY model ORDER BY model",
            params,
        )
        calls = failures = tin = tout = ms = 0
        cost = 0.0
        by_model = []
        for r in rows:
            c, f, i, o, m = (int(str(r[k] or 0)) for k in ("calls", "failures", "tin", "tout", "ms"))
            est = estimate_cost(str(r["model"]), i, o)
            by_model.append(
                {
                    "model": r["model"],
                    "calls": c,
                    "failures": f,
                    "input_tokens": i,
                    "output_tokens": o,
                    "est_cost_usd": None if est is None else round(est, 6),
                }
            )
            calls, failures, tin, tout, ms = calls + c, failures + f, tin + i, tout + o, ms + m
            cost += est or 0.0
        return {
            "calls": calls,
            "failures": failures,
            "input_tokens": tin,
            "output_tokens": tout,
            "avg_latency_ms": round(ms / calls) if calls else 0,
            "est_cost_usd": round(cost, 6),
            "by_model": by_model,
        }

    async def read(self, daily_cap: int) -> dict[str, Any]:
        now = self._now()
        day = day_of(now)
        states = await self._db.fetch_all(
            "SELECT state, COUNT(*) AS n FROM cases GROUP BY state ORDER BY state"
        )
        used_row = await self._db.fetch_one(
            "SELECT count FROM rate_limits WHERE key = ? AND window = ?",
            ("create:all", int(now) // DAY_SECONDS),
        )
        used = int(str(used_row["count"])) if used_row else 0
        return {
            "day": day,
            "cases_by_state": {str(r["state"]): int(str(r["n"])) for r in states},
            "daily_case_cap": daily_cap,
            # Counts every create attempt that reached the daily check, as the cap does.
            "daily_cap_used": min(used, daily_cap),
            "daily_cap_left": max(daily_cap - used, 0),
            "model_today": await self._model_totals("WHERE day = ?", (day,)),
            "model_all_time": await self._model_totals("", ()),
        }
