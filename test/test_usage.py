"""Observability and cost tracking: what each step cost, logs, and GET /stats."""

import json
from typing import Any

import pytest

from priorauth.usage import (
    PRICES,
    StatsReader,
    StepUsage,
    UsageStore,
    estimate_cost,
    log,
    metered_step,
    route_of,
)
from priorauth.workersai import LlmStats
from support import Clock, MigratedDb

DAY1 = 1_800_000_000.0  # 2027-01-15 08:00 UTC
MODEL = "@cf/meta/llama-3.1-8b-instruct"


class FakeLlm:
    """Looks like WorkersAiLlm to the meter: a model name and running stats."""

    def __init__(self, model: str = MODEL) -> None:
        self.model = model
        self.stats = LlmStats()

    def call(self, tin: int, tout: int, seconds: float = 0.5, failed: bool = False) -> None:
        self.stats.calls += 1
        self.stats.failures += int(failed)
        self.stats.input_tokens += tin
        self.stats.output_tokens += tout
        self.stats.seconds += seconds


def lines(capsys: pytest.CaptureFixture[str]) -> list[dict[str, Any]]:
    return [json.loads(line) for line in capsys.readouterr().out.splitlines() if line]


# --- prices and small helpers -------------------------------------------------------

def test_cost_is_estimated_from_list_prices() -> None:
    assert estimate_cost(MODEL, 1_000_000, 1_000_000) == pytest.approx(sum(PRICES[MODEL]))
    assert estimate_cost(MODEL, 0, 0) == 0
    assert estimate_cost("@cf/unknown/model", 10, 10) is None


@pytest.mark.parametrize(
    ("path", "route"),
    [
        ("cases", "/cases"),
        ("cases/" + "a" * 32, "/cases/:id"),
        ("/cases/" + "a" * 32 + "/decision", "/cases/:id/decision"),
        ("health", "/health"),
        ("", "/"),
    ],
)
def test_routes_are_grouped_without_ids(path: str, route: str) -> None:
    assert route_of(path) == route


def test_a_log_line_is_one_json_object(capsys: pytest.CaptureFixture[str]) -> None:
    log("request", method="GET", status=200)
    assert lines(capsys) == [{"kind": "request", "method": "GET", "status": 200}]


# --- metered steps -------------------------------------------------------------------

async def test_a_step_records_only_its_own_model_calls(capsys: pytest.CaptureFixture[str]) -> None:
    db = MigratedDb()
    usage = UsageStore(db, Clock(DAY1))
    llm = FakeLlm()
    llm.call(999, 999)  # an earlier step on the same model object must not be counted again

    async def work() -> str:
        llm.call(300, 40, seconds=0.25)
        llm.call(200, 10, seconds=0.25, failed=True)
        return "AWAITING_APPROVAL"

    assert await metered_step("c1", "process", llm, usage, work) == "AWAITING_APPROVAL"

    rows = db.conn.execute("SELECT * FROM model_usage").fetchall()
    assert len(rows) == 1
    row = rows[0]
    assert (row["case_id"], row["step"], row["model"]) == ("c1", "process", MODEL)
    assert (row["calls"], row["failures"], row["input_tokens"], row["output_tokens"]) == (
        2, 1, 500, 50,
    )
    assert row["latency_ms"] == 500 and row["day"] == "2027-01-15"

    (line,) = lines(capsys)
    assert line["kind"] == "step" and line["ok"] is True and line["model_calls"] == 2
    assert line["est_cost_usd"] == pytest.approx(estimate_cost(MODEL, 500, 50), abs=1e-6)


async def test_logs_and_rows_never_contain_clinical_text(capsys: pytest.CaptureFixture[str]) -> None:
    db = MigratedDb()
    llm = FakeLlm()
    note = "Patient reports low back pain after a fall at work"

    async def work() -> str:
        llm.call(10, 10)
        return "AWAITING_APPROVAL"

    await metered_step("c1", "process", llm, UsageStore(db), work)
    stored = json.dumps(db.conn.execute("SELECT * FROM model_usage").fetchall())
    assert "back pain" not in capsys.readouterr().out + stored and note not in stored


async def test_a_failed_case_is_logged_as_not_ok(capsys: pytest.CaptureFixture[str]) -> None:
    async def work() -> str:
        return "FAILED"

    await metered_step("c1", "process", FakeLlm(), None, work)
    assert lines(capsys)[0]["ok"] is False


async def test_an_exception_is_still_logged_and_still_raised(
    capsys: pytest.CaptureFixture[str],
) -> None:
    llm = FakeLlm()

    async def work() -> str:
        llm.call(10, 10)
        raise RuntimeError("database down")

    db = MigratedDb()
    with pytest.raises(RuntimeError):
        await metered_step("c1", "process", llm, UsageStore(db), work)
    assert lines(capsys)[0]["state"] == "ERROR"
    assert db.conn.execute("SELECT COUNT(*) AS n FROM model_usage").fetchone()["n"] == 1


async def test_the_offline_model_writes_a_log_line_but_no_usage_row(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from priorauth.heuristics import OfflineLlm

    db = MigratedDb()

    async def work() -> str:
        return "AWAITING_APPROVAL"

    await metered_step("c1", "process", OfflineLlm(), UsageStore(db), work)
    assert lines(capsys)[0]["model"] == "offline"
    assert db.conn.execute("SELECT COUNT(*) AS n FROM model_usage").fetchone()["n"] == 0


async def test_broken_telemetry_never_breaks_the_case(capsys: pytest.CaptureFixture[str]) -> None:
    class BrokenUsage(UsageStore):
        async def record(self, usage: StepUsage) -> None:
            raise RuntimeError("disk full")

    llm = FakeLlm()

    async def work() -> str:
        llm.call(10, 10)
        return "AWAITING_APPROVAL"

    state = await metered_step("c1", "process", llm, BrokenUsage(MigratedDb()), work)
    assert state == "AWAITING_APPROVAL"
    assert [line["kind"] for line in lines(capsys)] == ["step", "telemetry_error"]


# --- the stats summary ---------------------------------------------------------------

async def test_stats_summarise_today_and_all_time() -> None:
    db = MigratedDb()
    clock = Clock(DAY1)
    usage = UsageStore(db, clock)
    await usage.record(StepUsage("old", "process", MODEL, 3, 0, 900, 90, 1.5))
    clock.t += 86_400  # next day
    await usage.record(StepUsage("c1", "process", MODEL, 3, 1, 1000, 100, 1.2))
    await usage.record(StepUsage("c1", "payer-and-appeal", MODEL, 1, 0, 500, 200, 0.3))
    db.conn.execute(
        "INSERT INTO cases VALUES ('c1', 'APPEAL_DRAFTED', '{}', 'x', 'x'), "
        "('c2', 'AWAITING_APPROVAL', '{}', 'x', 'x'), ('c3', 'AWAITING_APPROVAL', '{}', 'x', 'x')"
    )
    db.conn.execute(
        "INSERT INTO rate_limits VALUES ('create:all', ?, 3, 0)", (int(clock.t) // 86_400,)
    )

    stats = await StatsReader(db, clock).read(daily_cap=200)

    assert stats["day"] == "2027-01-16"
    assert stats["cases_by_state"] == {"APPEAL_DRAFTED": 1, "AWAITING_APPROVAL": 2}
    assert (stats["daily_cap_used"], stats["daily_cap_left"]) == (3, 197)
    today = stats["model_today"]
    assert (today["calls"], today["failures"]) == (4, 1)
    assert (today["input_tokens"], today["output_tokens"]) == (1500, 300)
    assert today["avg_latency_ms"] == 375
    assert today["est_cost_usd"] == pytest.approx(estimate_cost(MODEL, 1500, 300), abs=1e-6)
    assert stats["model_all_time"]["calls"] == 7


async def test_stats_on_an_empty_database_are_zeros() -> None:
    stats = await StatsReader(MigratedDb(), Clock(DAY1)).read(daily_cap=0)
    assert stats["cases_by_state"] == {}
    assert stats["daily_cap_left"] == 0
    assert stats["model_today"]["calls"] == 0 and stats["model_today"]["avg_latency_ms"] == 0
