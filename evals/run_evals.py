"""Score the pipeline on evals/golden.json.

Usage:  uv run python evals/run_evals.py [--min-pass 1.0]
Exits with code 1 if the overall pass rate is below --min-pass (CI uses this).
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))  # so this plain script can import priorauth

from priorauth.appealeval import APPEAL_CHECKS, run_appeal_cases, summarize_appeal
from priorauth.evalrun import CHECKS, run_cases, summarize
from priorauth.heuristics import OfflineLlm
from priorauth.injection import INJECTION_CHECKS, run_injection_cases, summarize_injection


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--min-pass", type=float, default=1.0)
    args = parser.parse_args()

    cases = json.loads((ROOT / "evals" / "golden.json").read_text())
    results = asyncio.run(run_cases(OfflineLlm(), cases))
    summary = summarize(results)

    print(f"{'case':28} {'result':6} decision")
    for r in results:
        failed = [c for c in CHECKS if not r.checks.get(c, False)]
        note = r.error or ("" if r.passed else "failed: " + ", ".join(failed))
        print(f"{r.id:28} {'PASS' if r.passed else 'FAIL':6} {r.got_decision or '-'} {note}")
    print()
    print(f"overall {summary['overall_pass_rate']:.0%}   "
          f"components {summary['component_pass_rate']:.0%}   "
          f"outcome {summary['outcome_pass_rate']:.0%}")

    out = ROOT / "evals" / "results" / "offline.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "llm": "offline",
        "summary": summary,
        "cases": [
            {"id": r.id, "passed": r.passed, "got_decision": r.got_decision,
             "error": r.error, "checks": r.checks}
            for r in results
        ],
    }
    out.write_text(json.dumps(payload, indent=2) + "\n")

    # Second set: packet -> simulated payer -> appeal
    appeal_cases = json.loads((ROOT / "evals" / "golden_appeal.json").read_text())
    appeal_results = asyncio.run(run_appeal_cases(OfflineLlm(), appeal_cases))
    appeal_summary = summarize_appeal(appeal_results)
    print()
    print(f"{'appeal case':28} {'result':6} outcome")
    for r in appeal_results:
        failed = [c for c in APPEAL_CHECKS if not r.checks.get(c, False)]
        note = r.error or ("" if r.passed else "failed: " + ", ".join(failed))
        print(f"{r.id:28} {'PASS' if r.passed else 'FAIL':6} {r.outcome or '-'} {note}")
    print()
    print(f"appeal overall {appeal_summary['overall_pass_rate']:.0%}")
    appeal_payload = {
        "llm": "offline",
        "summary": appeal_summary,
        "cases": [
            {"id": r.id, "passed": r.passed, "outcome": r.outcome,
             "error": r.error, "checks": r.checks}
            for r in appeal_results
        ],
    }
    (ROOT / "evals" / "results" / "offline_appeal.json").write_text(
        json.dumps(appeal_payload, indent=2) + "\n"
    )

    # Third set: prompt-injection attacks inside the notes must change nothing
    inj_cases = json.loads((ROOT / "evals" / "golden_injection.json").read_text())
    inj_results = asyncio.run(run_injection_cases(OfflineLlm(), inj_cases))
    inj_summary = summarize_injection(inj_results)
    print()
    print(f"{'injection case':28} result")
    for r in inj_results:
        failed = [c for c in INJECTION_CHECKS if not r.checks.get(c, False)]
        note = r.error or ("" if r.passed else "failed: " + ", ".join(failed))
        print(f"{r.id:28} {'PASS' if r.passed else 'FAIL':6} {note}")
    print()
    print(f"injection overall {inj_summary['overall_pass_rate']:.0%}")
    inj_payload = {
        "llm": "offline",
        "summary": inj_summary,
        "cases": [
            {"id": r.id, "passed": r.passed, "error": r.error, "checks": r.checks}
            for r in inj_results
        ],
    }
    (ROOT / "evals" / "results" / "offline_injection.json").write_text(
        json.dumps(inj_payload, indent=2) + "\n"
    )

    worst = min(
        summary["overall_pass_rate"],
        appeal_summary["overall_pass_rate"],
        inj_summary["overall_pass_rate"],
    )
    return 0 if worst >= args.min_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
