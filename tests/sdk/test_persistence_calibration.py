import pytest
from pathopt import Optimizer, PluginSpec, SolveConfig
from pathopt.calibration import (
    CalibrationConfig,
    CalibrationProfile,
    calibrate,
    plateau_index,
    search_fingerprint,
)
from pathopt.errors import CheckpointError, ProfileMismatch
from pathopt.models import ProblemSpec, ProgressEvent


def test_checkpoint_resume_and_changed_inputs(knapsack, tmp_path):
    file = tmp_path / "state.json"
    cfg = SolveConfig(time_limit_s=0.5, alpha=6, checkpoint_path=str(file))
    a = Optimizer().solve(knapsack, cfg)
    assert file.exists()
    b = Optimizer().solve(knapsack, cfg, resume_from=file)
    assert a.objective == b.objective and b.selected
    data = knapsack.model_dump()
    data["constraints"][0]["parameters"]["capacity"] = 2
    changed = ProblemSpec.model_validate(data)
    with pytest.raises(CheckpointError):
        Optimizer().solve(changed, cfg, resume_from=file)
    c = Optimizer().solve(changed, cfg, resume_from=file, replan=True)
    assert c.selected and c.objective.raw["value"] == 4
    assert file.stat().st_mode & 0o777 == 0o600


def events(values):
    return [
        ProgressEvent(elapsed_s=i, active_alpha=i + 1, generated=i + 1, phase_values=(v,))
        for i, v in enumerate(values)
    ]


def test_plateau_late_improvement_and_no_evidence():
    c = CalibrationConfig(time_limit_s=1)
    i, reason = plateau_index(events([0, 3, 7, 9, 9.95, 10, 10, 10, 10, 10]), c)
    assert i == 4
    assert plateau_index(events([0, 3, 7, 9, 9.95, 10, 10, 10, 10, 15]), c)[0] is None
    assert plateau_index(events([2] * 10), c)[0] is None
    assert plateau_index(events([1, 2, 3]), c)[0] is None


def test_profile_drift_and_roundtrip(knapsack, tmp_path):
    cfg = SolveConfig(alpha=6)
    profile = CalibrationProfile(
        family=knapsack.family,
        semantics=knapsack.semantics,
        search_fingerprint=search_fingerprint(cfg),
        paths_per_partition=2,
        feature_ranges=knapsack.features and {k: (v, v) for k, v in knapsack.features.items()},
    )
    profile.check(knapsack, cfg)
    assert profile.alpha_for(knapsack) == 6
    p = tmp_path / "profile.json"
    profile.save(p)
    assert CalibrationProfile.load(p) == profile
    with pytest.raises(ProfileMismatch):
        profile.check(knapsack, cfg.model_copy(update={"seed": 9, "generators": (PluginSpec(name="sa"),)}))
    changed = knapsack.model_copy(update={"family": "different"})
    with pytest.raises(ProfileMismatch):
        profile.check(changed, cfg)


def test_tiny_campaign_is_inconclusive(knapsack):
    result = calibrate([knapsack], SolveConfig(alpha=6), CalibrationConfig(time_limit_s=0.12))
    assert result.status == "inconclusive" and result.profile is None


class ScriptedExploration:
    """Deterministic exploration trace; confirmation still uses the actual CP-SAT selector."""

    def __init__(self):
        from pathopt import default_registry

        self.registry = default_registry()

    def solve(self, problem, config, **kwargs):
        from pathopt import SolveResult, Status
        from pathopt.evaluation import evaluate

        adapter = self.registry.get("adapter", problem.adapter)
        paths = list(adapter.catalog(problem))[: config.alpha]
        for i in range(len(paths)):
            chosen = paths[i]
            report = evaluate(problem, (chosen,), self.registry)
            event = ProgressEvent(
                elapsed_s=i / 100, active_alpha=i + 1, generated=i + 1, phase_values=report.phase_values
            )
            kwargs["on_snapshot"](event, tuple(paths[: i + 1]), (chosen,))
        return SolveResult(status=Status.FEASIBLE, selected=(paths[-1],), objective=report)


def test_calibration_confirms_against_real_replays_and_holdout():
    from pathopt import KPISpec, ObjectiveSpec, PathCandidate

    values = [0, 3, 7, 9, 9.95, 10, 10, 10, 10, 10]
    paths = [
        PathCandidate(partition="p", payload={"option": i}, metrics={"value": v})
        for i, v in enumerate(values)
    ]
    p = ProblemSpec(
        id="train",
        family="plateau",
        partitions=("p",),
        objective=ObjectiveSpec(kpis=(KPISpec(id="value"),)),
        data={"candidates": [x.model_dump() for x in paths]},
    )
    holdout = p.model_copy(update={"id": "holdout"})
    result = calibrate(
        [p],
        SolveConfig(alpha=10),
        CalibrationConfig(time_limit_s=2),
        optimizer=ScriptedExploration(),
        validation_problems=[holdout],
    )
    assert result.status == "validated", result.model_dump()
    assert result.profile.alpha_for(p) == 5
    assert len(result.observations) == 2 and all(x["confirmed"] for x in result.observations)


def test_family_profiles_do_not_depend_on_instance_entity_names(knapsack):
    data = knapsack.model_dump()
    data["id"] = "renamed"
    for p in data["data"]["candidates"]:
        p["partition"] = "new-" + p["partition"]
        p["tasks"] = ["new-" + t for t in p["tasks"]]
    data["partitions"] = ["new-" + x for x in data["partitions"]]
    other = ProblemSpec.model_validate(data)
    assert knapsack.semantics == other.semantics and knapsack.fingerprint != other.fingerprint


def test_migrations_are_explicit_and_validate_target():
    from pathopt import Migrations
    from pathopt.errors import ConfigurationError

    m = Migrations().register("0.9", "1.0", lambda d: {**d, "schema_version": "1.0"})
    source = {"schema_version": "0.9", "data": {"original": True}}
    result = m.migrate(source)
    assert result["schema_version"] == "1.0" and source["schema_version"] == "0.9"
    with pytest.raises(ConfigurationError):
        m.migrate({"schema_version": "unknown"})


def test_trace_storage_is_bounded_but_final_bank_is_captured(knapsack):
    snapshots = []

    def capture(e, b, i):
        snapshots.append((e, b, i))

    capture.interval_s = 100
    result = Optimizer().solve(
        knapsack,
        SolveConfig(time_limit_s=0.15, alpha=6, max_trace_events=2, generators=(PluginSpec(name="sa"),)),
        on_snapshot=capture,
        full_budget=True,
    )
    assert len(result.trace) <= 2
    assert snapshots[-1][0].active_alpha == result.bank_counts["active"]
    assert len(snapshots[-1][1]) == result.bank_counts["active"]
