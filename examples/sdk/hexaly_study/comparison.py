"""Fixed-budget comparison gates: incomplete seeds and mismatched inputs never become wins."""

from __future__ import annotations

import argparse
import json
import math
import statistics
from pathlib import Path


def summarize(rows, candidate, competitors, seeds=(0, 1, 2)):
    if any(r.get("direction", "minimize") != "minimize" for r in rows):
        raise ValueError("this report requires a minimization objective")
    required = (candidate, *competitors)
    if len(competitors) != 2 or len(set(required)) != 3:
        raise ValueError("one candidate and two distinct competitors are required")
    if not seeds or len(set(seeds)) != len(seeds) or any(type(s) is not int or s < 0 for s in seeds):
        raise ValueError("distinct nonnegative integer seeds are required")
    expected = set(seeds)
    result = []
    for instance in sorted({r["instance"] for r in rows}):
        selected = [r for r in rows if r["instance"] == instance and r["method"] in required]
        metadata = {(r["budget_s"], r["workers"], r["sha256"]) for r in selected}
        if len(metadata) > 1:
            raise ValueError("cannot compare different budgets, worker limits or input hashes: " + instance)
        methods = {}
        complete = len(metadata) == 1
        for method in required:
            trials = sorted((r for r in selected if r["method"] == method), key=lambda r: r["seed"])
            values = []
            valid = len(trials) == len(expected) and {r["seed"] for r in trials} == expected
            for row in trials:
                events = [e for e in row["trace"] if e["seconds"] <= row["budget_s"]]
                value = min((e["objective"] for e in events), default=None)
                if "objective_at_budget" in row and row["objective_at_budget"] != value:
                    raise ValueError("stored cutoff score disagrees with trace")
                valid = (
                    valid and not row.get("errors") and type(value) in (int, float) and math.isfinite(value)
                )
                values.append(value)
            complete = complete and valid
            methods[method] = {
                "values": values,
                "complete": valid,
                "median": statistics.median(values) if valid else None,
            }
        state = "incomplete"
        if complete:
            score = methods[candidate]["median"]
            other = [methods[m]["median"] for m in competitors]
            state = (
                "strict_win_both"
                if all(score < v for v in other)
                else "tie_or_better_both"
                if all(score <= v for v in other)
                else "not_a_joint_win"
            )
        result.append({"instance": instance, "state": state, "methods": methods})
    return {
        "scope": "Minimization; per-instance medians at matching cutoffs; no family-wide or proof claim.",
        "candidate": candidate,
        "competitors": list(competitors),
        "seeds": list(seeds),
        "strict_joint_wins": sum(r["state"] == "strict_win_both" for r in result),
        "complete_cases": sum(r["state"] != "incomplete" for r in result),
        "rows": result,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--competitors", nargs=2, required=True)
    parser.add_argument("--seeds", type=int, nargs="+", default=[0, 1, 2])
    args = parser.parse_args()
    data = json.loads(args.input.read_text())
    args.output.write_text(
        json.dumps(summarize(data["trials"], args.candidate, args.competitors, args.seeds), indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
