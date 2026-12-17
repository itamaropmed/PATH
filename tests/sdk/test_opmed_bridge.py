"""Native CP-SAT contract tests, NOT a claim of validation against private patient inputs."""

from collections import defaultdict
from types import SimpleNamespace

import pytest
from ortools.sat.python import cp_model

from pathopt import Optimizer, PluginSpec, SolveConfig, default_registry
from pathopt.budget import Budget
from pathopt.integrations.opmed import GreatmixRuntime, register_rehab, rehab_problem
from pathopt.errors import ConfigurationError


class SyntheticNativeRuntime(GreatmixRuntime):
    def __init__(self):
        self.budget = Budget.seconds(0)
        self.pool = defaultdict(list)
        self._problem = None
        self._built = None
        self._costs = {}
        self._valid_paths = set()

    def partition_keys(self, raw, scope):
        return sorted(
            {
                p if scope == "patient-week" else p + "@" + str(d)
                for p in raw["patients"]
                for d in range(raw["days"])
            }
        )

    def prepare(self, problem, budget):
        if self._built is not None:
            return
        budget.check()
        m = cp_model.CpModel()
        sessions = {}
        intervals = []
        self.scope = problem.data["partition_scope"]
        self.ids = defaultdict(list)
        for patient in problem.data["input"]["patients"]:
            for day in range(problem.data["input"]["days"]):
                cid = patient + "-" + str(day)
                cand = SimpleNamespace(patient_id=patient, day=day)
                present = m.new_bool_var("present_" + cid)
                start = m.new_int_var(0, 2, "start_" + cid)
                end = m.new_int_var(1, 3, "end_" + cid)
                duration = m.new_int_var(1, 1, "duration_" + cid)
                interval = m.new_optional_interval_var(start, duration, end, present, "interval_" + cid)
                sv = SimpleNamespace(
                    candidate=cand,
                    present=present,
                    start=start,
                    end=end,
                    duration=duration,
                    provider=None,
                    group_provider=None,
                    required_attendance={},
                    optional_attendance={},
                    group_optional_attendance={},
                    discipline_attendees={},
                )
                sessions[cid] = sv
                intervals.append(interval)
                self.ids[self.key(cand, self.scope)].append(cid)
        m.add_no_overlap(intervals)
        # Conditional group membership: both members attend or neither does.
        m.add(sessions["a-0"].present == sessions["b-0"].present)
        both = m.new_bool_var("both")
        m.add(both == sessions["a-0"].present)
        cost = 10 * sum(1 - x.present for x in sessions.values()) + 7 * both + 3
        m.minimize(cost)
        self._built = SimpleNamespace(model=m, session_vars=sessions, weighted_objective=cost)
        self.priority_proven = True


@pytest.mark.parametrize("site,partitions", [("reuth", 4), ("bl", 2)])
def test_native_bridge_preserves_full_model_and_global_cost(site, partitions):
    runtime = SyntheticNativeRuntime()
    registry = default_registry()
    register_rehab(registry, runtime, site)
    p = rehab_problem({"patients": ["a", "b"], "days": 2}, site, runtime)
    result = Optimizer(registry).solve(
        p,
        SolveConfig(
            time_limit_s=2,
            alpha=20,
            checkpoint_interval_s=0.5,
            selector=PluginSpec(name="rehab_" + site + "_cpsat"),
        ),
    )
    assert result.selected and not result.errors, result.errors
    assert len(result.selected) == partitions
    sessions = result.solution["sessions"]
    present = sum(s["present"] for s in sessions.values())
    independent = 10 * (4 - present) + 7 * sessions["a-0"]["present"] + 3
    assert result.objective.raw["production_cost"] == independent == 20
    assert sessions["a-0"]["present"] == sessions["b-0"]["present"]
    assert result.proof_scope in ("none", "bank")
    # The registered prototype must not receive this run's model, budget or candidate cache.
    assert runtime._built is None and runtime._problem is None
    assert runtime.budget.expired and not runtime.pool


def test_private_runtime_is_optional():
    try:
        import rehabilitation_allocation  # noqa: F401
    except ImportError:
        with pytest.raises(ConfigurationError, match="runtime is absent"):
            GreatmixRuntime()


def test_greatmix_runtime_logs_each_strict_improvement_and_rising_bound(caplog):
    runtime = GreatmixRuntime.__new__(GreatmixRuntime)
    with caplog.at_level("INFO", logger="pathopt.integrations.opmed"):
        runtime._log_bound(5208.4)
        runtime._log_best(6000, "full")
        runtime._log_best(6100, "lns")
        runtime._log_best(5700, "select")
        runtime._log_bound(5100)

    lines = [r.getMessage() for r in caplog.records]
    assert len(lines) == 3
    assert lines[0].endswith("best:None bound:5208")
    assert "best:6000 bound:5208 move:full" in lines[1]
    assert "best:5700 bound:5208 move:select" in lines[2]
