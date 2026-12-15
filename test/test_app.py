import json
from collections.abc import Callable
from typing import Any

import pytest

from priorauth.api import ApiResult
from priorauth.app import CREATE_PER_MINUTE, MAX_BODY_CHARS, Deps, handle, parse_cap
from priorauth.heuristics import OfflineLlm
from priorauth.ratelimit import RateLimiter, RateResult
from priorauth.schemas import Referral
from priorauth.sqlstore import SqlCaseStore
from priorauth.usage import StatsReader
from priorauth.workflow import run_until_approval
from support import Clock, MigratedDb

CLIENT = "c" * 32
REVIEWER = "r" * 32
NOTE = "Low back pain for 8 weeks. Tried physical therapy and ibuprofen. No red flags."
BODY = json.dumps({"requested_service": "lumbar MRI", "clinical_notes": NOTE})
CASE_ID = "a" * 32


class Recorder:
    def __init__(self) -> None:
        self.started: list[str] = []
        self.notified: list[str] = []

    async def start(self, case_id: str, params: dict[str, object]) -> None:
        self.started.append(case_id)

    async def notify(self, case_id: str) -> None:
        self.notified.append(case_id)


def make(
    clock: Clock | None = None, **overrides: Any
) -> tuple[Deps, MigratedDb, Recorder]:
    db, rec = MigratedDb(), Recorder()
    clock = clock or Clock()
    deps = Deps(
        store=SqlCaseStore(db),
        start_workflow=rec.start,
        notify=rec.notify,
        limiter=RateLimiter(db, clock),
        client_token=CLIENT,
        reviewer_token=REVIEWER,
        stats=StatsReader(db, clock),
    )
    return (Deps(**{**deps.__dict__, **overrides}) if overrides else deps), db, rec


def headers(token: str | None = None, ip: str | None = None) -> Callable[[str], str | None]:
    values = {}
    if token:
        values["authorization"] = f"Bearer {token}"
    if ip:
        values["cf-connecting-ip"] = ip
    return values.get


def body(text: str = BODY) -> Callable[[], Any]:
    async def read() -> str:
        return text

    return read


async def call(
    deps: Deps, method: str, path: str, token: str | None = None, text: str = BODY,
    ip: str | None = None,
) -> ApiResult:
    return await handle(deps, method, path, headers(token, ip), body(text))


async def awaiting_case(deps: Deps, case_id: str = CASE_ID) -> None:
    await deps.store.create(case_id)
    ref = Referral(patient_ref="P", payer="T", requested_service="lumbar MRI", clinical_notes=NOTE)
    await run_until_approval(deps.store, OfflineLlm(), case_id, ref)


# --- open and closed doors ---------------------------------------------------

async def test_health_is_open_and_everything_else_needs_a_token() -> None:
    deps, _, _ = make()
    assert (await call(deps, "GET", "/health")).status == 200
    for method, path in [("POST", "/cases"), ("GET", f"/cases/{CASE_ID}"),
                         ("POST", f"/cases/{CASE_ID}/decision"), ("GET", "/anything")]:
        result = await call(deps, method, path)
        assert result.status == 401, (method, path)
        assert result.headers["www-authenticate"] == "Bearer"


async def test_wrong_and_missing_tokens_look_identical() -> None:
    deps, _, _ = make()
    missing = await call(deps, "POST", "/cases")
    wrong = await call(deps, "POST", "/cases", token="w" * 32)
    assert (missing.status, missing.body) == (wrong.status, wrong.body) == (401, {"error": "unauthorized"})


@pytest.mark.parametrize(
    "overrides",
    [{"client_token": None}, {"reviewer_token": None}, {"client_token": "short"},
     {"reviewer_token": CLIENT}],
)
async def test_unconfigured_service_refuses_everything_but_health(overrides: dict[str, Any]) -> None:
    deps, _, rec = make(**overrides)
    assert (await call(deps, "GET", "/health")).status == 200
    result = await call(deps, "POST", "/cases", token=CLIENT)
    assert result.status == 503 and rec.started == []


async def test_unknown_routes_are_404_only_after_authentication() -> None:
    deps, _, _ = make()
    assert (await call(deps, "GET", "/nope", token=CLIENT)).status == 404
    assert (await call(deps, "DELETE", f"/cases/{CASE_ID}", token=CLIENT)).status == 404


# --- who may do what -----------------------------------------------------------

@pytest.mark.parametrize(
    ("method", "path", "token", "expected"),
    [
        ("POST", "/cases", CLIENT, 202),
        ("POST", "/cases", REVIEWER, 403),
        ("GET", f"/cases/{CASE_ID}", CLIENT, 200),
        ("GET", f"/cases/{CASE_ID}", REVIEWER, 200),
        ("POST", f"/cases/{CASE_ID}/decision", CLIENT, 403),
        ("POST", f"/cases/{CASE_ID}/decision", REVIEWER, 200),
    ],
)
async def test_role_matrix(method: str, path: str, token: str, expected: int) -> None:
    deps, _, _ = make()
    await awaiting_case(deps)
    text = json.dumps({"reviewer": "dr_test", "approved": True}) if "decision" in path else BODY
    assert (await call(deps, method, path, token=token, text=text)).status == expected


async def test_a_client_cannot_approve_its_own_case() -> None:
    deps, _, rec = make()
    created = await call(deps, "POST", "/cases", token=CLIENT)
    case_id = created.body["case_id"]
    approve = json.dumps({"reviewer": "me", "approved": True})
    assert (await call(deps, "POST", f"/cases/{case_id}/decision", CLIENT, approve)).status == 403
    assert rec.notified == []


async def test_reviewer_decision_flows_through() -> None:
    deps, _, rec = make()
    await awaiting_case(deps)
    approve = json.dumps({"reviewer": "dr_test", "approved": True})
    result = await call(deps, "POST", f"/cases/{CASE_ID}/decision", REVIEWER, approve)
    assert result.status == 200 and result.body["state"] == "APPROVED"
    assert rec.notified == [CASE_ID]


# --- rate limits ------------------------------------------------------------------

async def test_creating_cases_is_limited_per_caller() -> None:
    deps, _, rec = make()
    statuses = [(await call(deps, "POST", "/cases", CLIENT, ip="1.1.1.1")).status
                for _ in range(CREATE_PER_MINUTE + 2)]
    assert statuses == [202] * CREATE_PER_MINUTE + [429, 429]
    assert len(rec.started) == CREATE_PER_MINUTE  # blocked requests never reached the model path
    other = await call(deps, "POST", "/cases", CLIENT, ip="2.2.2.2")
    assert other.status == 202


async def test_a_blocked_request_says_when_to_retry_and_the_limit_resets() -> None:
    clock = Clock()
    deps, _, _ = make(clock)
    for _ in range(CREATE_PER_MINUTE):
        await call(deps, "POST", "/cases", CLIENT)
    blocked = await call(deps, "POST", "/cases", CLIENT)
    assert blocked.status == 429 and int(blocked.headers["retry-after"]) >= 1
    clock.t += 61
    assert (await call(deps, "POST", "/cases", CLIENT)).status == 202


async def test_reading_has_its_own_bucket() -> None:
    deps, _, _ = make()
    for _ in range(CREATE_PER_MINUTE):
        await call(deps, "POST", "/cases", CLIENT)
    assert (await call(deps, "GET", f"/cases/{CASE_ID}", CLIENT)).status == 404  # not 429


async def test_a_broken_limiter_refuses_instead_of_running_unlimited() -> None:
    class Broken:
        async def hit(self, key: str, limit: int, window_seconds: int) -> RateResult:
            raise RuntimeError("db down")

    deps, _, rec = make(limiter=Broken())
    assert (await call(deps, "POST", "/cases", CLIENT)).status == 503
    assert rec.started == []


# --- the daily ceiling --------------------------------------------------------------

async def test_the_daily_cap_stops_every_caller_not_just_one() -> None:
    deps, _, rec = make(daily_create_cap=3)
    statuses = [(await call(deps, "POST", "/cases", CLIENT, ip=f"9.9.9.{n}")).status
                for n in range(5)]
    assert statuses == [202, 202, 202, 429, 429]
    assert len(rec.started) == 3
    blocked = await call(deps, "POST", "/cases", CLIENT, ip="9.9.9.99")
    assert int(blocked.headers["retry-after"]) >= 1 and blocked.body == {"error": "daily limit reached"}


async def test_the_daily_cap_resets_the_next_day_and_never_blocks_reads() -> None:
    clock = Clock()
    deps, _, _ = make(clock, daily_create_cap=1)
    assert (await call(deps, "POST", "/cases", CLIENT)).status == 202
    assert (await call(deps, "POST", "/cases", CLIENT)).status == 429
    assert (await call(deps, "GET", f"/cases/{CASE_ID}", CLIENT)).status == 404  # reads unaffected
    clock.t += 86_401
    assert (await call(deps, "POST", "/cases", CLIENT)).status == 202


async def test_a_cap_of_zero_means_no_new_cases() -> None:
    deps, _, rec = make(daily_create_cap=0)
    assert (await call(deps, "POST", "/cases", CLIENT)).status == 429
    assert rec.started == []


@pytest.mark.parametrize(
    ("value", "expected"),
    [("50", 50), (" 7 ", 7), (12, 12), (0, 0), (None, 200), ("lots", 200), ("-5", 200), (True, 200)],
)
def test_the_configured_cap_is_read_safely(value: object, expected: int) -> None:
    assert parse_cap(value) == expected


# --- GET /stats ----------------------------------------------------------------------

async def test_stats_are_for_reviewers_only() -> None:
    deps, _, _ = make()
    assert (await call(deps, "GET", "/stats")).status == 401
    assert (await call(deps, "GET", "/stats", CLIENT)).status == 403
    result = await call(deps, "GET", "/stats", REVIEWER)
    assert result.status == 200 and result.body["daily_case_cap"] == 200


async def test_stats_count_the_cases_created_through_the_api() -> None:
    deps, _, _ = make(daily_create_cap=5)
    for _ in range(2):
        await call(deps, "POST", "/cases", CLIENT)
    body = (await call(deps, "GET", "/stats", REVIEWER)).body
    assert body["cases_by_state"] == {"RECEIVED": 2}
    assert (body["daily_cap_used"], body["daily_cap_left"]) == (2, 3)


async def test_stats_without_a_reader_is_not_found() -> None:
    deps, _, _ = make(stats=None)
    assert (await call(deps, "GET", "/stats", REVIEWER)).status == 404


# --- hostile input -----------------------------------------------------------------

async def test_oversized_body_is_refused_before_parsing() -> None:
    deps, _, rec = make()
    result = await call(deps, "POST", "/cases", CLIENT, text="x" * (MAX_BODY_CHARS + 1))
    assert result.status == 413 and rec.started == []


async def test_bad_json_is_a_422_not_a_crash() -> None:
    deps, _, _ = make()
    assert (await call(deps, "POST", "/cases", CLIENT, text="{not json")).status == 422


async def test_unauthenticated_requests_never_read_the_body() -> None:
    deps, _, _ = make()
    read = False

    async def spy() -> str:
        nonlocal read
        read = True
        return BODY

    await handle(deps, "POST", "/cases", headers(None), spy)
    assert not read


@pytest.mark.parametrize(
    "case_id",
    ["x' OR '1'='1", "1; DROP TABLE cases;--", "../../etc/passwd", "A" * 32, "a" * 31, "a" * 33,
     "%27%20OR%201=1"],
)
async def test_odd_case_ids_are_404_and_the_database_is_untouched(case_id: str) -> None:
    deps, db, _ = make()
    await awaiting_case(deps)
    for method, token in [("GET", CLIENT), ("POST", REVIEWER)]:
        suffix = "/decision" if method == "POST" else ""
        text = json.dumps({"reviewer": "dr", "approved": True})
        result = await call(deps, method, f"/cases/{case_id}{suffix}", token, text)
        assert result.status == 404
    rows = await db.fetch_all("SELECT id FROM cases")
    assert [r["id"] for r in rows] == [CASE_ID]
