"""Original-problem makespan certificates; generic stop predicates carry no proof authority."""

from time import monotonic

from .errors import ValidationError
from .models import Status


def current_makespan_bound(bound, source, problem):
    if source is None:
        return bound
    exact = source.certified_makespan(problem.fingerprint)
    if exact is None:
        return bound
    if type(exact) is not int or exact < bound:
        raise ValidationError("complete-model certificate contradicts original makespan bound")
    return exact


def at_makespan_bound(model, adapter, problem, bound, *, source=None):
    def reached(_elapsed, paths, report):
        current = current_makespan_bound(bound, source, problem)
        if report.raw.get("makespan") != current:
            return False
        # A reporting plugin alone cannot establish the original schedule's value.
        actual = model.evaluate(adapter.reconstruct(problem, paths))
        if actual < current:
            raise ValidationError("original makespan lower bound contradicts feasible schedule")
        return actual == current

    return reached


def finish_makespan(result, model, adapter, problem, bound, started, *, cancel=None, source=None):
    analytic = bound
    bound = current_makespan_bound(bound, source, problem)
    diagnostics = dict(result.diagnostics)
    if source is not None:
        diagnostics["cooperative_jobshop"] = source.diagnostics
    diagnostics["original_makespan_bound"] = {"value": bound, "direction": "lower", "scope": "global"}
    diagnostics["original_makespan_bound"]["provider"] = (
        "cpsat_complete_improvement_model" if bound != analytic else "analytic"
    )
    extra = {"diagnostics": diagnostics}
    if result.status == Status.FEASIBLE and not result.errors and result.selected:
        actual = model.evaluate(adapter.reconstruct(problem, result.selected))
        if (
            result.objective is None
            or result.objective.raw != {"makespan": actual}
            or result.objective.value != -actual
            or result.objective.phase_values != (-actual,)
        ):
            raise ValidationError("original makespan disagrees with SDK objective")
        if actual < bound:
            raise ValidationError("original makespan lower bound contradicts feasible schedule")
        if actual == bound:
            extra.update(proof_scope="global", phase_optimal=(True,), bound=-float(bound))
            if result.stop_reason == "target_reached":
                extra["stop_reason"] = "global_bound"
    if cancel is not None and cancel.is_set():
        extra.update(
            status=Status.CANCELLED, stop_reason="cancelled", proof_scope="none", phase_optimal=(), bound=None
        )
    # Report public-API time, including setup, worker cleanup and final certificate checking.
    extra["elapsed_s"] = monotonic() - started
    if extra.get("proof_scope") == "global":
        diagnostics["global_proof_time_s"] = extra["elapsed_s"]
    return result.model_copy(update=extra)
