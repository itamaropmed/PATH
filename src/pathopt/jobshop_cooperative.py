"""Optional Rust warm search followed by a complete original CP improvement model."""

from __future__ import annotations

import math
from dataclasses import replace

from ortools.sat.python import cp_model

from .errors import BudgetExpired, CheckpointError, ConfigurationError, ValidationError
from .jobshop_native import JobShopNativeGenerator, structure
from .models import SolutionProposal
from .selectors import solve_cp


class JobShopCooperativeGenerator:
    cooperative = True

    def __init__(
        self,
        executable=None,
        native_fraction=0.2,
        native_max_s=0.6,
        strict_improvement=False,
        native_policy="critical_blocks",
        compact_model=False,
    ):
        if (
            type(compact_model) is not bool
            or native_policy not in ("adjacent", "critical_blocks", "critical_boundary")
            or type(strict_improvement) is not bool
            or type(native_fraction) not in (int, float)
            or not math.isfinite(native_fraction)
            or not 0 <= native_fraction < 1
            or type(native_max_s) not in (int, float)
            or not math.isfinite(native_max_s)
            or native_max_s <= 0
        ):
            raise ConfigurationError(
                "compact_model/strict_improvement must be boolean; native_policy must be supported; "
                "native_fraction in [0,1); native_max_s finite and positive"
            )
        self.compact_model = compact_model
        self.native_policy = native_policy
        self.strict_improvement = strict_improvement
        self.native_fraction = native_fraction
        self.native_max_s = native_max_s
        self.native = (
            JobShopNativeGenerator(executable=executable, warmup_seconds=native_max_s, policy=native_policy)
            if native_fraction
            else None
        )
        self.problem_fingerprint = None
        self.best = None
        self.proven = None
        self.original_infeasible = False
        self.proof_status = None
        self.cp_rounds = 0
        self.cp_statuses = {}

    @property
    def exhausted(self):
        return self.proven is not None or self.original_infeasible

    def certified_makespan(self, problem_fingerprint):
        """Only a live full-model proof for this exact problem; checkpoint claims are never restored."""
        return self.proven if problem_fingerprint == self.problem_fingerprint else None

    @property
    def diagnostics(self):
        return {
            "compact_model": self.compact_model,
            "native_policy": self.native_policy,
            "strict_improvement": self.strict_improvement,
            "native_fraction": self.native_fraction,
            "native_max_s": self.native_max_s,
            "native": self.native.diagnostics if self.native is not None else None,
            "cp_rounds": self.cp_rounds,
            "cp_statuses": dict(self.cp_statuses),
            "certified_makespan": self.proven,
            "proof_status": self.proof_status,
            "original_infeasible": self.original_infeasible,
            "proof_backend": "cpsat_complete_improvement_model",
        }

    def checkpoint_state(self):
        return {
            "compact_model": self.compact_model,
            "native_policy": self.native_policy,
            "strict_improvement": self.strict_improvement,
            "native_fraction": self.native_fraction,
            "native_max_s": self.native_max_s,
            "native": self.native.checkpoint_state() if self.native is not None else None,
            "problem_fingerprint": self.problem_fingerprint,
            "best": None if self.best is None else [list(point) for point in self.best],
            "cp_rounds": self.cp_rounds,
            "cp_statuses": dict(self.cp_statuses),
        }

    def restore_state(self, state):
        if (
            state.get("compact_model", False) != self.compact_model
            or state.get("native_policy", "critical_blocks") != self.native_policy
            or state.get("strict_improvement", False) != self.strict_improvement
            or state.get("native_fraction") != self.native_fraction
            or state.get("native_max_s") != self.native_max_s
            or type(state.get("cp_rounds")) is not int
            or state["cp_rounds"] < 0
        ):
            raise CheckpointError("cooperative job-shop policy/state changed")
        identity, best, statuses = (
            state.get("problem_fingerprint"),
            state.get("best"),
            state.get("cp_statuses"),
        )
        if (
            identity is not None
            and (not isinstance(identity, str) or len(identity) != 64)
            or not isinstance(statuses, dict)
            or any(not isinstance(k, str) or type(v) is not int or v < 0 for k, v in statuses.items())
            or best is not None
            and (
                not isinstance(best, list)
                or not 1 <= len(best) <= 10000
                or any(
                    not isinstance(p, (list, tuple))
                    or len(p) != 2
                    or type(p[0]) is not int
                    or p[0] != 0
                    or type(p[1]) is not int
                    or p[1] < 0
                    for p in best
                )
            )
            or identity is None
            and best is not None
            or sum(statuses.values()) > state["cp_rounds"]
        ):
            raise CheckpointError("invalid cooperative job-shop checkpoint")
        # Validate nested state before changing this object; restore is transactional.
        if self.native is None:
            if state.get("native") is not None:
                raise CheckpointError("unexpected native state for CP-only policy")
            native = None
        else:
            native = JobShopNativeGenerator(
                executable=self.native.executable, warmup_seconds=self.native_max_s, policy=self.native_policy
            )
            native.restore_state(state.get("native", {}))
        self.native = native
        self.problem_fingerprint = identity
        self.best = None if best is None else [tuple(p) for p in best]
        self.cp_rounds, self.cp_statuses = state["cp_rounds"], dict(statuses)
        self.proven = self.proof_status = None
        self.original_infeasible = False

    def _keep(self, data, points):
        value = data.evaluate(points)
        if self.best is None or value < data.evaluate(self.best):
            self.best = [tuple(p) for p in points]
        return value

    def generate(self, ctx, budget):
        from .mode_schedule import ModeSelector, mode_cp_model

        ModeSelector().validate_capabilities(ctx.problem, ctx.registry)
        ctx.adapter.validate_problem(ctx.problem)
        data, adapter = ctx.adapter.data, ctx.adapter
        structure(data)  # No flexible machines, releases or other unencoded native variants.
        identity = ctx.problem.fingerprint
        if self.problem_fingerprint is not None and self.problem_fingerprint != identity:
            raise CheckpointError("cooperative job-shop cached paths belong to another problem")
        if self.best is not None:
            try:
                data.evaluate(self.best)  # Never accept checkpoint feasibility on trust.
            except (ValueError, TypeError) as exc:
                raise CheckpointError("invalid cached cooperative schedule") from exc
        warm = adapter.reconstruct(ctx.problem, ctx.incumbent) if ctx.incumbent else data.construct(budget)
        if warm is not None:
            self._keep(data, warm)
        self.problem_fingerprint = identity
        if self.best is not None:
            yield SolutionProposal(paths=adapter.split(self.best))
        if self.exhausted:
            return
        native_s = min(self.native_max_s, budget.remaining * self.native_fraction)
        if self.best is not None and native_s >= 0.05:
            native_ctx = replace(ctx, incumbent=adapter.split(self.best))
            proposals = self.native.generate(native_ctx, budget.child(native_s))
            try:
                for proposal in proposals:
                    points = adapter.reconstruct(ctx.problem, proposal.paths)
                    self._keep(data, points)
                    yield SolutionProposal(paths=adapter.split(self.best))
            finally:
                proposals.close()
        if budget.remaining < 0.02:
            return
        work = budget.child(budget.remaining * 0.85)
        before = data.evaluate(self.best) if self.best is not None else None
        try:
            # Complete original encoding; no incumbent start/order/mode fixings.
            # The only extra row preserves the incumbent ceiling or asks
            # whether a strict improvement exists.
            model, starts, modes, makespan = (
                mode_cp_model(data, work, self.best, compact_jobshop=True)
                if self.compact_model
                else mode_cp_model(data, work, self.best)
            )
            if before is not None:
                model.add(makespan < before if self.strict_improvement else makespan <= before)
            self.cp_rounds += 1
            solver, status = solve_cp(model, work, ctx.rng.randrange(2**30))
            name = solver.status_name(status)
            self.cp_statuses[name] = self.cp_statuses.get(name, 0) + 1
            if status in (cp_model.FEASIBLE, cp_model.OPTIMAL):
                points = [(solver.value(k), solver.value(s)) for k, s in zip(modes, starts)]
                value = data.evaluate(points)
                if (
                    before is not None
                    and (value > before or self.strict_improvement and value == before)
                    or value != round(solver.objective_value)
                ):
                    raise ValidationError("complete job-shop repair objective mismatch")
                self._keep(data, points)
                if status == cp_model.OPTIMAL:
                    self.proven, self.proof_status = value, name
            elif status == cp_model.MODEL_INVALID:
                raise ValidationError("invalid complete job-shop CP model")
            elif status == cp_model.INFEASIBLE:
                if before is None:
                    self.original_infeasible = True
                    self.proof_status = name
                    return
                if not self.strict_improvement:
                    raise ValidationError("complete CP model contradicts independently feasible incumbent")
                # The incumbent is already independently feasible; all original
                # solutions of smaller makespan were considered by this model.
                self.proven, self.proof_status = before, name
            else:
                return
            yield SolutionProposal(paths=adapter.split(self.best))
        except BudgetExpired:
            return
