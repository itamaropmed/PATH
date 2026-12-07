"""Original-problem makespan certificates; generic stop predicates carry no proof authority."""

from time import monotonic

from .errors import ValidationError
from .models import Status


def at_makespan_bound(model, adapter, problem, bound):
    def reached(_elapsed, paths, report):
        if report.raw.get("makespan") != bound:
            return False
        # A reporting plugin alone cannot establish the original schedule's value.
        actual = model.evaluate(adapter.reconstruct(problem, paths))
        if actual < bound:
            raise ValidationError("original makespan lower bound contradicts feasible schedule")
        return actual == bound

    return reached


def finish_makespan(result, model, adapter, problem, bound, started, *, cancel=None):
    diagnostics = dict(result.diagnostics)
    diagnostics["original_makespan_bound"] = {"value": bound, "direction": "lower", "scope": "global"}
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
