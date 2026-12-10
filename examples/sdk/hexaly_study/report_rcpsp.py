"""Observed objective/target-time summaries; misses remain censored."""

from __future__ import annotations

import argparse
import csv
import json
import statistics
from pathlib import Path


def score_at_budget(row):
    """Final observations after a deadline do not establish an at-budget score."""
    if "budget_s" not in row:
        return row.get("objective")
    return min(
        (event["objective"] for event in row.get("trace", ()) if event["seconds"] <= row["budget_s"]),
        default=None,
    )


def summarize(rows):
    targets = {}
    for row in rows:
        value = score_at_budget(row)
        if value is not None and not row.get("errors"):
            targets[row["instance"]] = min(targets.get(row["instance"], float("inf")), value)
    groups = {}
    for row in rows:
        groups.setdefault((row["instance"], row["method"]), []).append(row)
    result = []
    for (instance, method), trials in sorted(groups.items()):
        valid = [r for r in trials if score_at_budget(r) is not None and not r.get("errors")]
        target = targets.get(instance)
        hits, proof, last = [], [], []
        for row in valid:
            limit = row.get("budget_s", float("inf"))
            events = [event for event in row["trace"] if event["seconds"] <= limit]
            hit = next((event["seconds"] for event in events if event["objective"] <= target + 1e-9), None)
            if hit is not None:
                hits.append(hit)
            if (
                row.get("proof_scope") in {"global", "global_analytic_bound"}
                and row.get("proof_time_s") is not None
                and row["proof_time_s"] <= limit
            ):
                proof.append(row["proof_time_s"])
            if events:
                last.append(events[-1]["seconds"])
        result.append(
            {
                "instance": instance,
                "method": method,
                "trials": len(trials),
                "errors": sum(bool(r.get("errors")) for r in trials),
                "missing_at_budget": sum(score_at_budget(r) is None for r in trials),
                "median_objective": statistics.median(score_at_budget(r) for r in valid) if valid else None,
                "best_observed_target": target,
                "target_hits": len(hits),
                "median_target_seconds_all_trials": statistics.median(hits)
                if hits and len(hits) == len(trials)
                else None,
                "median_target_seconds_successes_only": statistics.median(hits) if hits else None,
                "global_proofs": len(proof),
                "median_global_proof_seconds_all_trials": statistics.median(proof)
                if proof and len(proof) == len(trials)
                else None,
                "median_last_observed_improvement_seconds": statistics.median(last) if last else None,
                "max_overrun_s": max(
                    (max(0, r.get("elapsed_s", 0) - r.get("budget_s", float("inf"))) for r in trials),
                    default=0,
                ),
            }
        )
    return result


def write_report(folder):
    folder = Path(folder)
    rows = [json.loads(f.read_text()) for f in sorted(folder.glob("*__seed*.json"))]
    result = summarize(rows)
    (folder / "summary.json").write_text(json.dumps(result, indent=2))
    if result:
        with (folder / "summary.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(result[0]))
            writer.writeheader()
            writer.writerows(result)
    lines = [
        "# Observed RCPSP comparison",
        "",
        "Three-seed screening on a shared host is not an across-family superiority claim. "
        "The common target is the best independently validated score observed in this campaign; "
        "it is not assumed to be globally optimal. Missing targets are censored. "
        "Only independently observed scores within the allocated budget enter comparisons; late final scores "
        "remain in raw artifacts. Last improvement is an observation, not proof of convergence.",
        "",
        "| Instance | Method | Median score | Target hits | Median time to target, all trials | Global proofs |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for r in result:
        t = r["median_target_seconds_all_trials"]
        lines.append(
            f"| {r['instance']} | {r['method']} | {r['median_objective']} | "
            f"{r['target_hits']}/{r['trials']} | {f'{t:.3f} s' if t is not None else 'censored'} | {r['global_proofs']} |"
        )
    (folder / "report.md").write_text("\n".join(lines) + "\n")
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    args = p.parse_args()
    write_report(args.folder)
