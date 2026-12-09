"""Conservative catalogue-level joint-win accounting, separate from executable coverage.

A qualifying catalogue gate needs two predeclared held-out cases and >=5 matched
seeds per case. Descriptive paired-bootstrap speed intervals are not a guarantee
about other hardware or all instances in a family.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import statistics
from pathlib import Path

from pathopt.templates import catalog
from .catalogue_campaign import RUNNERS

METHODS = ("PATH native", "CP-SAT", "Hexaly")


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _lower_ci(values, *, logarithmic=False):
    if not values:
        return None
    sample = [math.log(v) for v in values] if logarithmic else list(values)
    rng = random.Random(79031)
    estimates = sorted(statistics.mean(rng.choices(sample, k=len(sample))) for _ in range(2000))
    lower = estimates[int(0.025 * (len(estimates) - 1))]
    return math.exp(lower) if logarithmic else lower


def _hit(row, target, sign):
    times = [
        event["seconds"]
        for event in row["trace"]
        if _number(event.get("seconds"))
        and 0 < event["seconds"] <= row["budget_s"]
        and _number(event.get("objective"))
        and sign * (event["objective"] - target) <= 1e-7
    ]
    return min(times) if times else None


def compare_case(rows, seeds, *, minimum_seeds=5, speed_margin=1.1, baseline_methods=None, reference=None):
    methods = ("PATH native", *(baseline_methods or ("CP-SAT", "Hexaly")))
    if len(set(methods)) != len(methods):
        return dict(status="invalid_baselines", qualified=False)
    grouped = {m: [r for r in rows if r.get("method") == m] for m in methods}
    if len(seeds) < minimum_seeds or any(
        sorted(r.get("seed", -1) for r in grouped[m]) != sorted(seeds) for m in methods
    ):
        return dict(status="incomplete_or_development_only", qualified=False)
    selected = [r for group in grouped.values() for r in group]
    settings = {(r.get("workers"), r.get("budget_s"), r.get("sha256"), r.get("direction")) for r in selected}
    if len(settings) != 1:
        return dict(status="incomparable_settings", qualified=False)
    if any(
        r.get("errors")
        or r.get("original_validated") is not True
        or not _number(r.get("objective_at_budget"))
        or not _number(r.get("objective"))
        or r.get("solution") is None
        or not _number(r.get("budget_s"))
        or r["budget_s"] <= 0
        or type(r.get("workers")) is not int
        or not 1 <= r["workers"] <= 128
        or not isinstance(r.get("trace"), list)
        for r in selected
    ):
        return dict(status="invalid_or_failed", qualified=False)
    if any(
        not isinstance(r.get("sha256"), str)
        or len(r["sha256"]) != 64
        or any(c not in "0123456789abcdef" for c in r["sha256"])
        for r in selected
    ):
        return dict(status="invalid_input_hash", qualified=False)
    direction = selected[0]["direction"]
    if direction not in ("minimize", "maximize"):
        return dict(status="invalid_direction", qualified=False)
    sign = 1 if direction == "minimize" else -1
    for row in selected:
        events = [
            e for e in row["trace"] if _number(e.get("seconds")) and 0 <= e["seconds"] <= row["budget_s"]
        ]
        if (
            not events
            or any(not _number(e.get("objective")) for e in events)
            or not math.isclose(events[-1]["objective"], row["objective_at_budget"], rel_tol=0, abs_tol=1e-7)
        ):
            return dict(status="invalid_cutoff_trace", qualified=False)
    for m in methods:
        grouped[m].sort(key=lambda r: r["seed"])
    medians = {m: statistics.median(r["objective_at_budget"] for r in group) for m, group in grouped.items()}
    target = min(medians.values(), key=lambda v: sign * v)
    quality = {
        m: _lower_ci(
            [
                sign * (b["objective_at_budget"] - a["objective_at_budget"])
                for a, b in zip(grouped["PATH native"], grouped[m])
            ]
        )
        for m in methods[1:]
    }
    hits = {m: [_hit(r, target, sign) for r in group] for m, group in grouped.items()}
    strict_quality = all(value is not None and value > 1e-7 for value in quality.values())
    result = dict(
        status="no_joint_win",
        qualified=False,
        medians=medians,
        input_sha256=selected[0]["sha256"],
        target=target,
        strict_joint_score_win=strict_quality,
        paired_score_improvement_ci_lower=quality,
        median_target_time_s={
            m: statistics.median(values) if all(v is not None for v in values) else None
            for m, values in hits.items()
        },
    )
    proven = [r["objective"] for r in selected if r.get("proof_scope") == "global"]
    if reference is not None:
        if (
            not isinstance(reference, dict)
            or reference.get("input_sha256") != selected[0]["sha256"]
            or reference.get("verified_mapping") is not True
            or reference.get("status") != "publisher_reports_optimal"
            or not _number(reference.get("value"))
            or not isinstance(reference.get("source_url"), str)
            or not reference["source_url"].startswith("https://")
            or not isinstance(reference.get("source_sha256"), str)
            or len(reference["source_sha256"]) != 64
        ):
            return {**result, "status": "invalid_published_reference", "qualified": False}
        proven.append(reference["value"])
        result["published_reference"] = reference

    if proven and any(not math.isclose(v, proven[0], rel_tol=0, abs_tol=1e-7) for v in proven):
        return {**result, "status": "conflicting_original_optima", "qualified": False}
    if proven and any(sign * (r["objective"] - proven[0]) < -1e-7 for r in selected):
        return {**result, "status": "original_proof_vs_valid_solution_conflict", "qualified": False}
    # When both opponents fail to reach PATH's target, speed is right-censored.
    # Do not invent an exact speedup factor from their missing observations.
    if (
        strict_quality
        and all(v is not None and v <= selected[0]["budget_s"] / speed_margin for v in hits["PATH native"])
        and all(all(v is None for v in hits[m]) for m in methods[1:])
    ):
        result.update(
            status="joint_score_and_censored_speed",
            qualified=True,
            speed_evidence="Both baseline target times exceed the cutoff; no exact speedup claimed",
        )
        return result
    if proven and all(
        math.isclose(r["objective_at_budget"], proven[0], rel_tol=0, abs_tol=1e-7) for r in selected
    ):
        optimum = proven[0]
        # Receiving the optimum as a common seed is not a search convergence win.
        if any(
            any(
                e.get("source") == "common_seed"
                and _number(e.get("objective"))
                and math.isclose(e["objective"], optimum, rel_tol=0, abs_tol=1e-7)
                for e in r["trace"]
            )
            for r in selected
        ):
            return {**result, "status": "common_seed_already_optimal"}
        optimal_hits = {m: [_hit(r, optimum, sign) for r in group] for m, group in grouped.items()}
        if all(all(t is not None for t in ts) for ts in optimal_hits.values()):
            ratios = {
                m: _lower_ci(
                    [b / a for a, b in zip(optimal_hits["PATH native"], optimal_hits[m])], logarithmic=True
                )
                for m in methods[1:]
            }
            result.update(reference_optimum=optimum, paired_speed_ratio_ci_lower=ratios)
            if all(ratio > speed_margin for ratio in ratios.values()):
                result.update(status="equal_optimum_speed", qualified=True)
            else:
                result["status"] = "equal_optimum_no_joint_speed_gate"
    if strict_quality and not result["qualified"]:
        result["status"] = "strict_score_only"
    return result


def scorecard(documents, *, minimum_seeds=5, minimum_heldout_cases=2, speed_margin=1.1):
    records = {
        entry["id"]: dict(
            id=entry["id"],
            title=entry["title"],
            supported=entry["id"] in RUNNERS,
            qualified_win=False,
            status="no_qualified_comparison",
            campaigns=[],
        )
        for entry in catalog()["templates"]
    }
    for document in documents:
        config = document["configuration"]
        rows = document["trials"]
        cases = config["cases"]
        seeds = config["seeds"]
        for name in sorted({case["id"] for case in cases}):
            if name not in records:
                raise ValueError("unknown catalogue entry")
            results = []
            for case in [c for c in cases if c["id"] == name]:
                basename = Path(case["path"]).name
                chosen = [r for r in rows if r.get("catalogue_id") == name and r.get("instance") == basename]
                result = compare_case(
                    chosen,
                    seeds,
                    minimum_seeds=minimum_seeds,
                    speed_margin=speed_margin,
                    baseline_methods=case.get("baseline_methods"),
                    reference=document.get("reference_optima", {}).get(
                        next(iter({r.get("sha256") for r in chosen}), "")
                    ),
                )
                results.append(dict(instance=basename, role=case.get("role", "development"), **result))
            heldout = [r for r in results if r["role"] == "heldout"]
            distinct = (
                len({r["instance"] for r in heldout}) == len(heldout)
                and len({r.get("input_sha256") for r in heldout}) == len(heldout)
                and all(r.get("input_sha256") for r in heldout)
            )
            qualified = (
                distinct and len(heldout) >= minimum_heldout_cases and all(r["qualified"] for r in heldout)
            )
            records[name]["campaigns"].append(
                dict(id=config["campaign_id"], qualified=qualified, cases=results)
            )
            if qualified:
                records[name].update(qualified_win=True, status="qualified_on_predeclared_heldouts")
            elif records[name]["supported"]:
                records[name]["status"] = "supported_competitive_gate_pending"
    return dict(
        schema_version="1",
        target=30,
        total=76,
        supported=sum(r["supported"] for r in records.values()),
        qualified_catalogue_wins=sum(r["qualified_win"] for r in records.values()),
        criteria=dict(
            minimum_seeds=minimum_seeds,
            minimum_heldout_cases=minimum_heldout_cases,
            speed_margin=speed_margin,
            speed_interval="descriptive paired bootstrap 95% lower bound; shared-host replication remains necessary",
        ),
        scope="Catalogue benchmark gates on declared held-outs, not universal family superiority; coverage and individual-case wins are separate",
        entries=list(records.values()),
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("inputs", nargs="+", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    documents = [json.loads(path.read_text()) for path in args.inputs]
    result = scorecard(documents)
    result["evidence_sha256"] = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in args.inputs
    }
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(
        result["qualified_catalogue_wins"],
        "/",
        result["total"],
        "qualified;",
        result["supported"],
        "supported",
    )


if __name__ == "__main__":
    main()
