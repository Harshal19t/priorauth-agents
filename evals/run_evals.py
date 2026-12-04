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

from priorauth.evalrun import CHECKS, run_cases, summarize
from priorauth.heuristics import OfflineLlm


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
    return 0 if summary["overall_pass_rate"] >= args.min_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())