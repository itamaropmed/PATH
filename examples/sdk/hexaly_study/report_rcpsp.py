"""Observed objective/target-time summaries; misses remain censored."""

from __future__ import annotations

import argparse
import csv
import json
import statistics
from pathlib import Path


def summarize(rows):
    targets = {}
    for row in rows:
        value = row.get("objective")
        if value is not None and not row.get("errors"):
            targets[row["instance"]] = min(targets.get(row["instance"], float("inf")), value)
    groups = {}
    for row in rows:
        groups.setdefault((row["instance"], row["method"]), []).append(row)
    result = []
    for (instance, method), trials in sorted(groups.items()):
        valid = [r for r in trials if r.get("objective") is not None and not r.get("errors")]
        target = targets.get(instance)
        hits = []
        proof = []
        last = []
        for row in valid:
            hit = next(
                (event["seconds"] for event in row["trace"] if event["objective"] <= target + 1e-9), None
            )
            if hit is not None:
                hits.append(hit)
            if row.get("proof_scope") == "global" and row.get("proof_time_s") is not None:
                proof.append(row["proof_time_s"])
            if row["trace"]:
                last.append(row["trace"][-1]["seconds"])
        result.append(
            {
                "instance": instance,
                "method": method,
                "trials": len(trials),
                "errors": len(trials) - len(valid),
                "median_objective": statistics.median(r["objective"] for r in valid) if valid else None,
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
        "Last improvement is an observation, not proof of convergence.",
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
