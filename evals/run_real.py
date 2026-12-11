"""Score a real model (Workers AI, over Cloudflare's REST API) on all three eval sets.

Needs two environment variables, never files:
  CLOUDFLARE_ACCOUNT_ID   your account id (dashboard, right-hand side of Workers & Pages)
  CLOUDFLARE_API_TOKEN    a token with the "Workers AI" permission

Usage:  uv run python evals/run_real.py [--model @cf/...] [--limit N] [--runs N]
Writes evals/results/<model>.json. Real models vary between runs, so use --runs 2 or 3.
"""

import argparse
import asyncio
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from priorauth.appealeval import APPEAL_CHECKS, run_appeal_cases, summarize_appeal
from priorauth.evalrun import CHECKS, run_cases, summarize
from priorauth.heuristics import OfflineLlm
from priorauth.injection import INJECTION_CHECKS, run_injection_cases, summarize_injection
from priorauth.workersai import DEFAULT_MODEL, LlmStats, WorkersAiLlm

# Dollars per million tokens (input, output), from Cloudflare's Workers AI pricing page.
PRICES = {
    "@cf/meta/llama-3.1-8b-instruct": (0.282, 0.827),
    "@cf/meta/llama-3.1-8b-instruct-fp8-fast": (0.045, 0.384),
    "@cf/meta/llama-3.3-70b-instruct-fp8-fast": (0.293, 2.253),
    "@cf/google/gemma-4-26b-a4b-it": (0.100, 0.300),
    "@cf/zai-org/glm-4.7-flash": (0.060, 0.400),
}


def rest_runner(account: str, token: str, retries: int = 3) -> Any:
    api = os.environ.get("CLOUDFLARE_API_BASE", "https://api.cloudflare.com/client/v4")
    base = f"{api}/accounts/{account}/ai/run/"

    def call(model: str, payload: dict[str, Any]) -> object:
        request = urllib.request.Request(
            base + model,
            data=json.dumps(payload).encode(),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                body = json.loads(response.read())
        except urllib.error.HTTPError as err:
            detail = err.read().decode(errors="replace")[:200]
            raise RuntimeError(f"HTTP {err.code}: {detail}") from None
        if not body.get("success", True):
            raise RuntimeError(f"API error: {str(body.get('errors'))[:200]}")
        return body.get("result", body)

    async def run(model: str, payload: dict[str, Any]) -> object:
        for attempt in range(retries):
            try:
                return await asyncio.to_thread(call, model, payload)
            except RuntimeError as err:
                if "HTTP 429" in str(err) and attempt < retries - 1:
                    await asyncio.sleep(2 * (attempt + 1))  # rate limited: wait, then retry
                    continue
                raise
        raise RuntimeError("unreachable")

    return run


def cost(model: str, stats: LlmStats) -> float | None:
    price = PRICES.get(model)
    if price is None:
        return None
    return stats.input_tokens / 1e6 * price[0] + stats.output_tokens / 1e6 * price[1]


def load(name: str, limit: int | None, only: str | None = None) -> list[dict]:
    cases = json.loads((ROOT / "evals" / name).read_text())
    if only:
        return [c for c in cases if c["id"] == only]
    return cases[:limit] if limit else cases


def describe(results: list[Any], checks: list[str]) -> list[dict]:
    rows = []
    for r in results:
        failed = [c for c in checks if not r.checks.get(c, False)]
        rows.append({
            "id": r.id,
            "passed": r.passed,
            "failed_checks": failed,
            "error": r.error,
            "details": getattr(r, "details", {}),
        })
    return rows


def print_answer(task: str, answer: object) -> None:
    print(f"    [{task}] model said: {json.dumps(answer, default=str)[:600]}")


async def run_all(
    model: str, account: str, token: str, limit: int | None, only: str | None, trace: bool
) -> dict:
    llm = WorkersAiLlm(rest_runner(account, token), model, print_answer if trace else None)
    sets = {
        "intake": (load("golden.json", limit, only), run_cases, summarize, CHECKS),
        "intake-hard": (load("golden_hard.json", limit, only), run_cases, summarize, CHECKS),
        "appeal": (
            load("golden_appeal.json", limit, only),
            run_appeal_cases,
            summarize_appeal,
            APPEAL_CHECKS,
        ),
        "injection": (
            load("golden_injection.json", limit, only),
            run_injection_cases,
            summarize_injection,
            INJECTION_CHECKS,
        ),
    }
    summaries: dict[str, Any] = {}
    cases: dict[str, Any] = {}
    for name, (items, runner, summarizer, checks) in sets.items():
        if not items:  # --only matched nothing in this set
            continue
        results = await runner(llm, items)
        summaries[name] = summarizer(results)
        cases[name] = describe(results, checks)
    s = llm.stats
    return {
        "summaries": summaries,
        "cases": cases,
        "usage": {
            "calls": s.calls,
            "failed_calls": s.failures,
            "average_seconds": round(s.average_seconds, 2),
            "input_tokens": s.input_tokens,
            "output_tokens": s.output_tokens,
            "estimated_dollars": cost(model, s),
            "error_samples": s.error_samples,
        },
    }


def show(run: dict, number: int) -> None:
    print(f"\n=== run {number} ===")
    for name, summary in run["summaries"].items():
        print(f"{name:10} {summary['overall_pass_rate']:.0%} "
              f"({summary['cases_fully_passed']}/{summary['cases']})")
    for name, rows in run["cases"].items():
        for row in rows:
            if not row["passed"]:
                why = row["error"] or "failed: " + ", ".join(row["failed_checks"])
                print(f"  FAIL {name}/{row['id']}: {why}")
                for check, text in row["details"].items():
                    print(f"       {check}: {text}")
    u = run["usage"]
    dollars = "unknown" if u["estimated_dollars"] is None else f"${u['estimated_dollars']:.4f}"
    print(f"calls {u['calls']} (failed {u['failed_calls']}), avg {u['average_seconds']}s, "
          f"tokens {u['input_tokens']} in / {u['output_tokens']} out, est. cost {dollars}")
    for sample in u["error_samples"]:
        print(f"  error sample: {sample}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--limit", type=int, default=None, help="only the first N cases per set")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--only", default=None, help="run just the case with this id")
    parser.add_argument("--trace", action="store_true", help="print each answer the model gives")
    args = parser.parse_args()

    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID")
    token = os.environ.get("CLOUDFLARE_API_TOKEN")
    if not account or not token:
        print("Set CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN first (see the file header).")
        return 2

    # The offline baseline, for comparison.
    baseline = asyncio.run(run_cases(OfflineLlm(), load("golden.json", args.limit)))
    hard = asyncio.run(run_cases(OfflineLlm(), load("golden_hard.json", args.limit)))
    print(
        f"offline baseline: intake {summarize(baseline)['overall_pass_rate']:.0%}, "
        f"intake-hard {summarize(hard)['overall_pass_rate']:.0%}"
    )

    runs = []
    for number in range(1, args.runs + 1):
        run = asyncio.run(run_all(args.model, account, token, args.limit, args.only, args.trace))
        show(run, number)
        runs.append(run)

    slug = re.sub(r"[^a-z0-9]+", "-", args.model.lower()).strip("-")
    partial = "-partial" if (args.limit or args.only) else ""  # never overwrite a full run
    out = ROOT / "evals" / "results" / f"{slug}{partial}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "model": args.model,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "limit": args.limit,
        "runs": runs,
    }, indent=2) + "\n")
    print(f"\nsaved {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
