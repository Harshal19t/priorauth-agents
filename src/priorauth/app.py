"""The whole HTTP surface, without any Cloudflare types.

entry.py only turns a real request into one handle() call and the result back
into a response. Order of checks, cheapest first:

  /health is open  ->  tokens configured?  ->  who is calling?  ->  does the route exist?
  ->  is this role allowed?  ->  rate limit  ->  body size  ->  the real handler
"""

import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from priorauth.api import (
    ApiResult,
    NotifyWorkflow,
    StartWorkflow,
    create_case,
    get_case,
    post_decision,
)
from priorauth.ratelimit import Limiter
from priorauth.security import Role, authenticate, tokens_configured
from priorauth.store import CaseStore
from priorauth.usage import StatsReader

MAX_BODY_CHARS = 20_000
WINDOW_SECONDS = 60
CREATE_PER_MINUTE = 10  # creating a case calls the model, so it is the costly route
OTHER_PER_MINUTE = 60
DAY_SECONDS = 86_400
DEFAULT_DAILY_CREATE_CAP = 200  # across all callers: the ceiling on a day's model spend

def parse_cap(value: object, default: int = DEFAULT_DAILY_CREATE_CAP) -> int:
    """Read a configured cap (a string or number from the environment); bad values mean the default."""
    if isinstance(value, bool):
        return default
    try:
        number = int(str(value).strip())
    except ValueError:
        return default
    return number if number >= 0 else default


_CASE_ID = re.compile(r"^[0-9a-f]{32}$")  # ids we generate; anything else cannot exist


@dataclass(frozen=True)
class Deps:
    store: CaseStore
    start_workflow: StartWorkflow
    notify: NotifyWorkflow
    limiter: Limiter
    client_token: str | None
    reviewer_token: str | None
    daily_create_cap: int = DEFAULT_DAILY_CREATE_CAP
    stats: StatsReader | None = None  # GET /stats; absent means the route answers 404


def _json_error(status: int, message: str, **headers: str) -> ApiResult:
    return ApiResult(status, {"error": message}, dict(headers))


async def _parse(read_text: Callable[[], Awaitable[str]]) -> tuple[object, ApiResult | None]:
    text = await read_text()
    if len(text) > MAX_BODY_CHARS:
        return None, _json_error(413, "request too large")
    try:
        return json.loads(text), None
    except ValueError:
        return None, None  # a bad body becomes None, which the handlers reject with 422


def _match(method: str, parts: list[str]) -> tuple[str, set[Role], str, int] | None:
    """Which route is this, who may use it, and which rate bucket does it count against?"""
    both = {Role.CLIENT, Role.REVIEWER}
    if parts == ["stats"] and method == "GET":
        return "stats", {Role.REVIEWER}, "other", OTHER_PER_MINUTE
    if parts == ["cases"] and method == "POST":
        return "create", {Role.CLIENT}, "create", CREATE_PER_MINUTE
    if len(parts) == 2 and parts[0] == "cases" and method == "GET":
        return "get", both, "other", OTHER_PER_MINUTE
    if len(parts) == 3 and parts[0] == "cases" and parts[2] == "decision" and method == "POST":
        return "decide", {Role.REVIEWER}, "other", OTHER_PER_MINUTE
    return None


async def handle(
    deps: Deps,
    method: str,
    path: str,
    header: Callable[[str], str | None],
    read_text: Callable[[], Awaitable[str]],
) -> ApiResult:
    parts = [p for p in path.split("/") if p]

    if parts == ["health"] and method == "GET":
        return ApiResult(200, {"status": "ok"})

    if not tokens_configured(deps.client_token, deps.reviewer_token):
        return _json_error(503, "service is not configured")

    role = authenticate(header("authorization"), deps.client_token, deps.reviewer_token)
    if role is None:
        return _json_error(401, "unauthorized", **{"www-authenticate": "Bearer"})

    match = _match(method, parts)
    if match is None:
        return _json_error(404, "not found")
    route, allowed, bucket, limit = match

    if role not in allowed:
        return _json_error(403, "forbidden")

    if route not in {"create", "stats"} and not _CASE_ID.match(parts[1]):
        return _json_error(404, "case not found")

    caller = header("cf-connecting-ip") or "unknown"
    try:
        verdict = await deps.limiter.hit(f"{bucket}:{role.value}:{caller}", limit, WINDOW_SECONDS)
    except Exception:  # noqa: BLE001 - if limiting is broken, refuse rather than run unlimited
        return _json_error(503, "try again later")
    if not verdict.allowed:
        return _json_error(429, "too many requests", **{"retry-after": str(verdict.retry_after)})

    if route == "create":
        # One shared counter for everyone: a hard ceiling on how many model calls a day can cost,
        # whoever is calling. Reached means stop, not "try again in a minute".
        try:
            day = await deps.limiter.hit("create:all", deps.daily_create_cap, DAY_SECONDS)
        except Exception:  # noqa: BLE001 - same reasoning as above: broken limiter means refuse
            return _json_error(503, "try again later")
        if not day.allowed:
            return _json_error(
                429, "daily limit reached", **{"retry-after": str(day.retry_after)}
            )

    if route == "stats":
        if deps.stats is None:
            return _json_error(404, "not found")
        return ApiResult(200, await deps.stats.read(deps.daily_create_cap))

    if route == "get":
        return await get_case(deps.store, parts[1])

    payload, too_big = await _parse(read_text)
    if too_big is not None:
        return too_big
    if route == "create":
        return await create_case(deps.store, deps.start_workflow, payload)
    return await post_decision(deps.store, deps.notify, parts[1], payload)
