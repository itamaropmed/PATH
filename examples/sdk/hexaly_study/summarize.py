"""Aggregate observed quality and equal-target timings without inventing censored speedups."""

from __future__ import annotations

import argparse
import csv
import html
import json
import statistics
from collections import defaultdict
from pathlib import Path

METHODS = ["PATH", "CP-SAT", "SCIP", "Local search", "CP-SAT log-PWL", "SCIP log-PWL"]


def first_hit(run, target, tolerance):
    for event in run["trace"]:
        if (
            event["objective"] >= target - tolerance
            if run["family"] == "advertising"
            else event["objective"] <= target + tolerance
        ):
            return event["seconds"]
    return None


def summarize(directory):
    runs = [json.loads(p.read_text()) for p in directory.glob("*__*.json")]
    groups = defaultdict(list)
    for run in runs:
        groups[(run["instance"], run["method"])].append(run)
    instances = sorted(
        {r["instance"] for r in runs},
        key=lambda x: (
            not x.startswith("ad_"),
            not x.startswith("airland"),
            int(x[7:-4]) if x.startswith("airland") else x,
        ),
    )
    rows = []
    timings = []
    for instance in instances:
        available = {m: groups[(instance, m)] for m in METHODS if groups[(instance, m)]}
        family = next(iter(available.values()))[0]["family"]
        tolerance = 0.01 if family == "advertising" else 0.00001
        scores = {
            m: statistics.median(r["objective"] for r in rs if r["objective"] is not None)
            for m, rs in available.items()
            if any(r["objective"] is not None for r in rs)
        }
        best = (max if family == "advertising" else min)(scores.values())
        winners = [m for m, v in scores.items() if abs(v - best) <= tolerance]
        row = {"instance": instance, "family": family, "winner": "; ".join(winners), **scores}
        if "PATH" in scores:
            competitors = {m: v for m, v in scores.items() if m != "PATH"}
            second = (max if family == "advertising" else min)(competitors.values())
            row["path_improvement_over_best_competitor_pct"] = (
                100
                * ((scores["PATH"] - second) if family == "advertising" else (second - scores["PATH"]))
                / max(abs(second), 1e-12)
            )
        rows.append(row)
        # Pairwise target: the better final objective of PATH vs CP-SAT, separately for each seed.
        by_seed = {(r["method"], r["seed"]): r for rs in available.values() for r in rs}
        for seed in sorted({r["seed"] for rs in available.values() for r in rs}):
            p = by_seed.get(("PATH", seed))
            c = by_seed.get(("CP-SAT", seed))
            if not p or not c or p["objective"] is None or c["objective"] is None:
                continue
            target = (max if family == "advertising" else min)(p["objective"], c["objective"])
            pt, ct = first_hit(p, target, tolerance), first_hit(c, target, tolerance)
            seed_quality = p["trace"][0]["objective"]
            informative = (
                target > seed_quality + tolerance
                if family == "advertising"
                else target < seed_quality - tolerance
            )
            timings.append(
                {
                    "instance": instance,
                    "seed": seed,
                    "target": target,
                    "path_hit_s": pt,
                    "cpsat_hit_s": ct,
                    "cpsat_over_path_speed_ratio": ct / pt if pt and ct and informative else None,
                    "target_improves_common_seed": informative,
                    "censored": pt is None or ct is None,
                }
            )
    with (directory / "summary.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(
            stream,
            fieldnames=[
                "instance",
                "family",
                *METHODS,
                "winner",
                "path_improvement_over_best_competitor_pct",
            ],
        )
        writer.writeheader()
        writer.writerows(rows)
    (directory / "summary.json").write_text(json.dumps(rows, indent=2))
    with (directory / "equal_target_times.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(
            stream,
            fieldnames=[
                "instance",
                "seed",
                "target",
                "path_hit_s",
                "cpsat_hit_s",
                "cpsat_over_path_speed_ratio",
                "censored",
                "target_improves_common_seed",
            ],
        )
        writer.writeheader()
        writer.writerows(timings)
    head = (
        "<tr><th>Instance</th>"
        + "".join(f"<th>{html.escape(m)}</th>" for m in METHODS)
        + "<th>Best median</th></tr>"
    )
    body = []
    for row in rows:
        body.append(
            "<tr><td>"
            + html.escape(row["instance"])
            + "</td>"
            + "".join(
                f'<td class="{"win" if m in row["winner"].split("; ") else ""}">{row[m]:,.3f}</td>'
                if m in row
                else "<td>—</td>"
                for m in METHODS
            )
            + f"<td>{html.escape(row['winner'])}</td></tr>"
        )
    errors = [(r["instance"], r["method"], r["seed"], r["errors"]) for r in runs if r["errors"]]
    text = f"""<!doctype html><meta charset="utf-8"><title>PATH public-instance pilot</title>
<style>body{{font:16px system-ui;max-width:1500px;margin:42px auto;padding:0 24px;color:#19364f}}h1{{font-size:30px}}table{{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;font-size:14px}}th,td{{padding:12px 9px;border-bottom:1px solid #dce5ed;text-align:right}}th:first-child,td:first-child{{text-align:left}}th{{background:#f2f6fa}}.win{{color:#187acb;font-weight:750}}p{{line-height:1.6;max-width:1100px}}</style>
<h1>PATH / CP-SAT / SCIP / local search</h1>
<p>Public instances downloaded from the three Hexaly template pages. Five seconds per method and seed, one worker, three seeds; sequential execution. Scores below are medians recomputed from the original objectives. Advertising: higher is better. Aircraft and batch: lower is better. This is an exploratory formulation-and-implementation pilot, not a universal solver ranking.</p>
<table>{head}{"".join(body)}</table>
<p>{len(runs)} method/seed results. {len(errors)} reported errors. Downloaded batch data contains 10 tasks and 2 resources. Log-PWL alternatives apply only to advertising.</p>
<p>Timing: equal_target_times.csv uses the same target per PATH/CP-SAT pair. A missing target hit is censored at the budget; no exact speedup is assigned. SCIP records return-time observations rather than actual incumbent discovery times. Quantized advertising encodings have explicit error bounds in each run; original profits are used in this table. A retained common seed is not a solver-discovered improvement.</p>
<p>Raw traces, solutions, environment, input hashes and code provenance accompany this report. See examples/sdk/hexaly_study/README.md for formulations and limits.</p>"""
    (directory / "report.html").write_text(text)
    print(json.dumps({"rows": rows, "runs": len(runs), "errors": errors}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    summarize(args.directory)
