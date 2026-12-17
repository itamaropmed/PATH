"""Read-only bridge to a pinned Greatmix runtime.

The native master retains the FULL production model and binds bank choices to its session decisions.
It therefore does not assume additivity of patient costs or discard newly added coupling constraints.
"""

from __future__ import annotations

import importlib.metadata
import logging
import subprocess
import time
from collections import defaultdict
from pathlib import Path
from typing import Protocol

from ortools.sat.python import cp_model

from ..budget import Budget
from ..errors import BudgetExpired, ConfigurationError, UnsupportedFeature, ValidationError
from ..models import KPISpec, ObjectiveSpec, PathCandidate, ProblemSpec, SelectionResult, fingerprint
from ..selectors import solve_cp

ENGINE_REVISION = "991e9d27c002f56c2dcf35bc0dc4aecc080299c3"
MODELS_VERSION = "8.1.0"


logger = logging.getLogger(__name__)


class ProductionRuntime(Protocol):
    def reset(self, problem): ...
    def bind_budget(self, budget): ...
    def partition_keys(self, raw, scope): ...
    def validate_path(self, problem, path): ...
    def generate(self, context, budget): ...
    def select(self, context, bank, budget, warm_start): ...
    def check(self, problem, selected, budget): ...
    def cost(self, problem, selected): ...
    def reconstruct(self, problem, selected): ...


class RehabAdapter:
    version = "1"

    def __init__(self, runtime, site):
        if site not in ("bl", "reuth"):
            raise ConfigurationError("rehab site must be bl or reuth")
        self.runtime, self.site = runtime, site
        self.scope = "patient-week" if site == "bl" else "patient-day"

    def clone_for_run(self):
        clone = getattr(self.runtime, "clone_for_run", None)
        if not callable(clone):
            raise ConfigurationError("production runtime must implement clone_for_run")
        runtime = clone()
        if runtime is self.runtime:
            raise ConfigurationError("production runtime clone must be independent")
        return RehabAdapter(runtime, self.site)

    def configure_run(self, registry):
        # KPI evaluation, generation and bank selection must use the SAME run-owned full model.
        name = "rehab_" + self.site
        registry.replace("metric", name + "_cost", NativeCost(self.runtime))
        registry.replace("selector", name + "_cpsat", lambda: NativeSelector(self.runtime))

    def bind_budget(self, budget):
        self.runtime.bind_budget(budget)

    def validate_problem(self, problem):
        if problem.adapter_version != self.version or problem.data.get("partition_scope") != self.scope:
            raise ConfigurationError("rehab adapter/decomposition version mismatch")
        if problem.constraints:
            raise UnsupportedFeature(
                "native bridge constraints belong in the production input/runtime; none are ignored"
            )
        if [k.id for k in problem.objective.kpis] != ["production_cost"] or problem.objective.phases:
            raise UnsupportedFeature(
                "this bridge version exposes native production_cost; custom KPIs need a runtime extension"
            )
        self.runtime.reset(problem)

    def validate_candidate(self, problem, path):
        return self.runtime.validate_path(problem, path)

    def validate_solution(self, problem, selected, budget):
        return self.runtime.check(problem, selected, budget)

    def candidate_score(self, problem, path):
        return float(sum(x.get("present", 0) for x in path.payload.get("sessions", {}).values()))

    def generate_local(self, context, budget):
        yield from self.runtime.generate(context, budget)

    def reconstruct(self, problem, selected):
        return self.runtime.reconstruct(problem, selected)

    def refresh_candidate(self, problem, path):
        return (
            path
            if path.partition in problem.partitions and not self.validate_candidate(problem, path)
            else None
        )

    def random_candidate(self, problem, partition, rng):
        values = self.runtime.pool.get(partition, [])
        if not values:
            raise ConfigurationError(
                "seed the native bridge with CP-SAT/LNS before using its GA/SA operators"
            )
        return rng.choice(values)

    def mutate(self, problem, path, rng):
        return self.runtime.mutate(problem, path, rng)

    def crossover(self, problem, a, b, rng):
        sessions = {key: rng.choice((a, b)).payload["sessions"][key] for key in a.payload["sessions"]}
        return PathCandidate(partition=a.partition, payload={"sessions": sessions}, source="crossover")

    def repair(self, problem, path, rng):
        return path if not self.validate_candidate(problem, path) else None


class NativeCost:
    def __init__(self, runtime):
        self.runtime = runtime

    def evaluate(self, problem, selected, parameters):
        return self.runtime.cost(problem, selected)

    def encode(self, compilation, parameters):
        raise UnsupportedFeature("use the registered opmed selector to retain the full production model")


class NativeSelector:
    cooperative = True

    def __init__(self, runtime):
        self.runtime = runtime

    def validate_capabilities(self, problem, registry):
        if problem.constraints or any(k.id != "production_cost" for k in problem.objective.kpis):
            raise UnsupportedFeature("unsupported native-bridge extension; supply an extended runtime")

    def solve(self, context, bank, budget, warm_start=()):
        return self.runtime.select(context, bank, budget, warm_start)


def register_rehab(registry, runtime, site):
    adapter = RehabAdapter(runtime, site)
    name = "rehab_" + site
    registry.register("adapter", name, adapter)
    registry.register("metric", name + "_cost", NativeCost(runtime))
    registry.register("selector", name + "_cpsat", lambda: NativeSelector(runtime))
    return adapter


def rehab_problem(raw, site, runtime):
    scope = "patient-week" if site == "bl" else "patient-day"
    return ProblemSpec(
        id="rehab:" + site + ":" + fingerprint(raw)[:12],
        family="rehab:" + site,
        adapter="rehab_" + site,
        partitions=tuple(runtime.partition_keys(raw, scope)),
        objective=ObjectiveSpec(
            kpis=(
                KPISpec(
                    id="production_cost", role="penalty", scope="global", plugin="rehab_" + site + "_cost"
                ),
            )
        ),
        data={"input": raw, "partition_scope": scope},
        features={},
    )


class GreatmixRuntime:
    """Actual lazy binding to the inspected engine. Does not modify or vendor Greatmix code.

    Instantiate only inside a compatible existing production image/environment. Integration tests
    outside that environment use a CP-SAT contract runtime, never claim live production parity.
    """

    cooperative = True
    _started = None
    _best_logged = None
    _bound_logged = None
    _improvements = 0

    def __init__(self, engine_revision=None):
        try:
            from models.rehab.algo_input import RehabilitationInput
            from rehabilitation_allocation.rehab_cpsat import handler
            from rehabilitation_allocation.rehab_cpsat.candidates import build_scheduling_model
            from rehabilitation_allocation.rehab_cpsat.model.objective import ObjectiveWeights
        except ImportError as e:
            raise ConfigurationError(
                "optional production runtime is absent; run inside the pinned Greatmix environment"
            ) from e
        if importlib.metadata.version("models") != MODELS_VERSION:
            raise ConfigurationError("production models version mismatch; expected " + MODELS_VERSION)
        if engine_revision is None:
            path = Path(handler.__file__).resolve()
            root = next((p for p in path.parents if (p / ".git").exists()), None)
            if root:
                engine_revision = subprocess.check_output(
                    ["git", "-C", str(root), "rev-parse", "HEAD"], text=True
                ).strip()
        if engine_revision != ENGINE_REVISION:
            raise ConfigurationError("production engine revision is unverified or incompatible")
        self.Input, self.handler, self.build_sched, self.Weights = (
            RehabilitationInput,
            handler,
            build_scheduling_model,
            ObjectiveWeights,
        )
        self.budget = Budget.seconds(0)
        self.pool = defaultdict(list)
        self._problem = None
        self._built = None
        self._ready = False
        self._costs = {}
        self._valid_paths = set()
        self._started = time.monotonic()

    def clone_for_run(self):
        """Rebuild model/cache state; subclasses with constructor settings must override this hook."""
        if type(self) is GreatmixRuntime:
            return GreatmixRuntime(engine_revision=ENGINE_REVISION)
        return type(self)()

    def bind_budget(self, budget):
        self.budget = budget

    def partition_keys(self, raw, scope):
        sched = self.build_sched(self.Input.model_validate(raw))
        return sorted({self.key(c, scope) for c in sched.candidates})

    @staticmethod
    def key(candidate, scope):
        return (
            str(candidate.patient_id)
            if scope == "patient-week"
            else str(candidate.patient_id) + "@" + str(candidate.day)
        )

    def reset(self, problem):
        if self._problem != problem.fingerprint:
            self._problem = problem.fingerprint
            self._built = None
            self._ready = False
            self._costs = {}
            self._valid_paths = set()
            self.pool = defaultdict(list)
        self.problem = problem

    def prepare(self, problem, budget):
        if self._ready:
            return
        budget.check()
        inp = self.Input.model_validate(problem.data["input"])
        self.sched = self.build_sched(inp)
        self.weights = self.Weights.from_input(inp)
        self._built = self.handler.build_solver_model(self.sched, self.weights)
        budget.check()
        if self._built.replan is not None:
            raise UnsupportedFeature("native baseline/replan phases require an extended bridge runtime")
        self.scope = problem.data["partition_scope"]
        self.ids = defaultdict(list)
        for cid, sv in self._built.session_vars.items():
            self.ids[self.key(sv.candidate, self.scope)].append(cid)
        if set(self.ids) != set(problem.partitions):
            raise ConfigurationError("production candidate decomposition changed")
        # Preserve achieved native priority tiers, including a best-found unproven last tier.
        solver = cp_model.CpSolver()
        solver.parameters.num_search_workers = budget.workers
        allocation = budget.remaining * 0.45
        deadline = __import__("time").monotonic() + allocation
        expr, proven = self.handler._run_initial_presolve(self._built, solver, allocation, deadline, None)
        if not proven:
            if not solver.response_proto.solution:
                raise BudgetExpired("native priority search did not establish a feasible incumbent")
            self._built.model.add(expr <= solver.value(expr))
        if self.sched.soft_time_windows_by_candidate_id:
            priority_objective = self.handler._prepare_priority_phases(
                self._built.model,
                solver,
                self.sched,
                self._built.session_vars,
                None,
                self._built.objective_parts[0],
                self._built.objective_parts[1],
                self._built.weighted_objective,
                __import__("time").monotonic() + budget.remaining * 0.2,
                None,
            )
            if solver.response_proto.solution:
                self._built.model.add(priority_objective <= solver.value(priority_objective))
        self._built.model.minimize(self._built.weighted_objective)
        self.priority_proven = proven
        budget.check()
        self._ready = True

    def _variables(self, sv):
        out = {"present": sv.present, "start": sv.start, "duration": sv.duration, "end": sv.end}
        for name in ("provider", "group_provider"):
            value = getattr(sv, name, None)
            if value is not None:
                out[name] = value
        for name in (
            "required_attendance",
            "optional_attendance",
            "group_optional_attendance",
            "discipline_attendees",
        ):
            for key, var in getattr(sv, name, {}).items():
                out[name + ":" + str(key)] = var
        return out

    def _extract(self, solver):
        paths = []
        for partition, cids in self.ids.items():
            sessions = {}
            for cid in cids:
                sv = self._built.session_vars[cid]
                values = self._variables(sv)
                if not solver.value(sv.present):
                    sessions[cid] = {"present": 0}
                else:
                    sessions[cid] = {key: int(solver.value(var)) for key, var in values.items()}
            p = PathCandidate(partition=partition, payload={"sessions": sessions}, source="production_cpsat")
            self._valid_paths.add(p.id)
            if all(x.id != p.id for x in self.pool[partition]):
                self.pool[partition].append(p)
            paths.append(p)
        return tuple(paths)

    def _fix(self, model, path, literal=None):
        for cid, values in path.payload["sessions"].items():
            variables = self._variables(self._built.session_vars[cid])
            for key, value in values.items():
                constraint = model.add(variables[key] == value)
                if literal is not None:
                    constraint.only_enforce_if(literal)

    def validate_path(self, problem, path):
        self.prepare(problem, self.budget)
        if path.partition not in self.ids or set(path.payload.get("sessions", {})) != set(
            self.ids[path.partition]
        ):
            return ["path does not contain all and only the partition's candidate decisions"]
        for cid, values in path.payload["sessions"].items():
            variables = self._variables(self._built.session_vars[cid])
            expected = set(variables) if values.get("present") == 1 else {"present"}
            if set(values) != expected or any(not isinstance(v, int) for v in values.values()):
                return ["incomplete or unsupported production session decisions"]
        if path.id in self._valid_paths:
            return []
        m = self._built.model.clone()
        self._fix(m, path)
        solver, status = solve_cp(m, self.budget.child(min(1, self.budget.remaining)), 0)
        if status not in (cp_model.FEASIBLE, cp_model.OPTIMAL):
            return ["path was not verified feasible by the full model"]
        self._valid_paths.add(path.id)
        return []

    def generate(self, context, budget):
        self.prepare(context.problem, budget)
        m = self._built.model.clone()
        if context.incumbent:
            free = set(
                context.rng.sample(list(context.problem.partitions), min(3, len(context.problem.partitions)))
            )
            for path in context.incumbent:
                if path.partition not in free:
                    self._fix(m, path)
            for path in context.incumbent:
                if path.partition in free:
                    variables = []
                    values = []
                    for cid, decisions in path.payload["sessions"].items():
                        mapping = self._variables(self._built.session_vars[cid])
                        for key, value in decisions.items():
                            if key in ("present", "start"):
                                variables.append(mapping[key])
                                values.append(value)
                    if variables:
                        m.add_forbidden_assignments(variables, [values])
                    break
        solver, status = solve_cp(m, budget.child(budget.remaining * 0.9), context.rng.randrange(2**30))
        if not context.incumbent:
            self._log_bound(solver.best_objective_bound)
        if status in (cp_model.FEASIBLE, cp_model.OPTIMAL):
            self._log_best(
                solver.value(self._built.weighted_objective), "lns" if context.incumbent else "full"
            )
            yield from self._extract(solver)

    def select(self, context, bank, budget, warm_start):
        self.prepare(context.problem, budget)
        m = self._built.model.clone()
        choices = []
        for i, path in enumerate(bank):
            v = m.new_bool_var("pathopt_" + str(i))
            choices.append(v)
            self._fix(m, path, v)
        for partition in context.problem.partitions:
            vs = [v for p, v in zip(bank, choices) if p.partition == partition]
            if not vs:
                return SelectionResult(status="INFEASIBLE_RESTRICTED_BANK")
            m.add_exactly_one(vs)
        solver, status = solve_cp(m, budget, context.rng.randrange(2**30))
        if status not in (cp_model.FEASIBLE, cp_model.OPTIMAL):
            return SelectionResult(
                status="INFEASIBLE_RESTRICTED_BANK" if status == cp_model.INFEASIBLE else "UNKNOWN"
            )
        selected = tuple(p for p, v in zip(bank, choices) if solver.value(v))
        self._costs[tuple(sorted(p.id for p in selected))] = float(
            solver.value(self._built.weighted_objective)
        )
        self._log_best(solver.value(self._built.weighted_objective), "select")
        return SelectionResult(
            selected=selected,
            status=solver.status_name(status),
            phase_optimal=(status == cp_model.OPTIMAL,),
            proof_scope="bank" if status == cp_model.OPTIMAL else "none",
            bound=-solver.best_objective_bound
            * context.problem.objective.weights.get("production_cost", 0)
            / context.problem.objective.kpis[0].scale
            + context.problem.objective.constant,
        )

    def _elapsed(self):
        if self._started is None:
            self._started = time.monotonic()
        return time.monotonic() - self._started

    def _log_bound(self, bound):
        """Log the global lower bound; only a solve with no fixed incumbent proves one."""
        bound = round(bound)
        if self._bound_logged is None or bound > self._bound_logged:
            self._bound_logged = bound
            logger.info(
                "#PATH Bound %.2fs best:%s bound:%s",
                self._elapsed(),
                self._best_logged,
                bound,
            )

    def _log_best(self, cost, move):
        """Log a new best production cost, CP-SAT style, once per strict improvement."""
        cost = round(cost)
        if self._best_logged is not None and cost >= self._best_logged:
            return
        self._best_logged = cost
        self._improvements += 1
        logger.info(
            "#PATH %d %.2fs best:%s bound:%s move:%s",
            self._improvements,
            self._elapsed(),
            cost,
            self._bound_logged,
            move,
        )

    def check(self, problem, selected, budget):
        self.prepare(problem, budget)
        m = self._built.model.clone()
        for path in selected:
            self._fix(m, path)
        solver, status = solve_cp(m, budget.child(min(2, budget.remaining) * 0.9), 0)
        if status not in (cp_model.FEASIBLE, cp_model.OPTIMAL):
            return ["fresh full-model verification did not establish feasibility"]
        self._costs[tuple(sorted(p.id for p in selected))] = float(
            solver.value(self._built.weighted_objective)
        )
        return []

    def cost(self, problem, selected):
        key = tuple(sorted(p.id for p in selected))
        if key not in self._costs:
            raise ValidationError("production cost requires a verified assembled solution")
        return self._costs[key]

    def reconstruct(self, problem, selected):
        return {
            "partition_scope": problem.data["partition_scope"],
            "sessions": {cid: value for p in selected for cid, value in p.payload["sessions"].items()},
            "engine_revision": ENGINE_REVISION,
            "models_version": MODELS_VERSION,
        }

    def mutate(self, problem, path, rng):
        # Search operators can draw alternate feasible native columns already harvested by LNS.
        return rng.choice(self.pool.get(path.partition, [path]))
