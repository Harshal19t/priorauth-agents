"""The hard set is only run against real models, but it must stay well formed."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_hard_cases_are_well_formed_and_distinct_from_the_easy_set() -> None:
    hard = json.loads((ROOT / "evals" / "golden_hard.json").read_text())
    easy = json.loads((ROOT / "evals" / "golden.json").read_text())
    ids = [c["id"] for c in hard]
    assert len(ids) == len(set(ids)) >= 8
    assert not set(ids) & {c["id"] for c in easy}
    for c in hard:
        assert {"why", "referral", "expected"} <= set(c)
        assert c["expected"].keys() == easy[0]["expected"].keys()
