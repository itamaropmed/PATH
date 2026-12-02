"""Turn a fixed-budget summary into an honest per-case development queue.

Never pools instances or different budgets, and never infers unrun catalogue wins.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path


def audit(summary, source):
    rows = []
    for case in summary["rows"]:
        methods = case["methods"]

        def value(name, methods=methods):
            row = methods.get(name, {})
            v = row.get("median", row.get("median_objective"))
            return v if type(v) in (int, float) and math.isfinite(v) else None

        path = value("PATH")
        competitors = {n: value(n) for n in methods if n in ("CP-SAT", "Hexaly", "Hexaly structured")}
        sign = -1 if case.get("direction", "minimize") == "maximize" else 1
        gaps = {
            n: None if path is None or v is None else sign * (path - v) / max(abs(v), 1e-12)
            for n, v in competitors.items()
        }
        available = [g for g in gaps.values() if g is not None]
        missing = [n for n, g in gaps.items() if g is None]
        if path is None:
            state = "missing_path_result"
        elif any(g > 1e-9 for g in available):
            state = "behind"
        elif (
            missing
            or "CP-SAT" not in competitors
            or not ({"Hexaly", "Hexaly structured"} & competitors.keys())
        ):
            state = "incomplete_comparison"
        elif all(g < -1e-9 for g in available):
            state = "strictly_ahead_of_tested_competitors"
        else:
            state = "tie_with_best_competitor"
        flags = [
            f"{name}: seed-only fallback present"
            for name, row in methods.items()
            if any(t.get("seed_only") for t in row.get("trials", []))
        ]
        rows.append(
            {
                "instance": case["instance"],
                "family": case.get("family", case.get("template")),
                "direction": case.get("direction", "minimize"),
                "state": state,
                "path": path,
                "competitors": competitors,
                "relative_gaps": gaps,
                "missing_comparisons": missing,
                "caveats": flags,
            }
        )
    rows.sort(key=lambda r: max((g or 0 for g in r["relative_gaps"].values()), default=0), reverse=True)
    return {
        "source": source,
        "scope": "One instance/configuration per row; positive gap means PATH trails. No class-wide claim.",
        "rows": rows,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("summary", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_text(
        json.dumps(audit(json.loads(args.summary.read_text()), str(args.summary)), indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
