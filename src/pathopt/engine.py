from __future__ import annotations

import json
import random
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import cloudpickle

from .bank import PathBank
from .budget import Budget
from .errors import BudgetExpired, CheckpointError, ConfigurationError, ValidationError, WorkerTimeout
from .evaluation import better, evaluate, validate_candidate, validate_capabilities, validate_selection
from .isolation import isolated_call
from .models import ProblemSpec, ProgressEvent, SolutionProposal, SolveConfig, SolveResult, Status, canonical
from .persistence import load_checkpoint, save_checkpoint, tuples
from .protocols import IncumbentFeedback, SearchContext
from .registry import default_registry


class _TargetReached(Exception):
    """Internal normal termination, separate from cancellation and plugin failures."""


class Optimizer:
    def __init__(self, registry=None):
        self.registry = registry or default_registry()

    def solve(
        self,
        problem: ProblemSpec,
        config: SolveConfig | None = None,
        *,
        adapter=None,
        cancel: threading.Event | None = None,
        on_progress=None,
        on_snapshot=None,
        on_incumbent=None,
        resume_from=None,
        replan=False,
        codec=None,
        profile=None,
        full_budget=False,
        stop_when=None,
    ):
        if stop_when is not None and not callable(stop_when):
            raise ConfigurationError("stop_when must be callable or None")
        # Freeze registrations for this run; later registrations affect only later solves.
        registry = self.registry.fork()
        config = config or SolveConfig()
        config = SolveConfig.model_validate(config.model_dump(mode="json"))
        if profile is not None:
            profile.check(problem, config)
            config = config.model_copy(update={"alpha": profile.alpha_for(problem)})
        started = time.monotonic()
        budget = Budget.seconds(config.time_limit_s, config.workers, cancel)
        # Own a deep snapshot: external edits to the caller's input cannot change a running problem.
        problem = ProblemSpec.model_validate(problem.model_dump(mode="json"))
        identity = problem.fingerprint
        original_problem = problem.model_copy(deep=True)
        adapter = adapter if adapter is not None else registry.adapter_for_run(problem.adapter)
        configure = getattr(adapter, "configure_run", None)
        if callable(configure):
            configure(registry)
        binder = getattr(adapter, "bind_budget", None)
        if binder:
            binder(budget)
        adapter.validate_problem(problem)
        validate_capabilities(problem, registry)
        selector = registry.create("selector", config.selector)
        selector.validate_capabilities(problem, registry)
        generators = [registry.create("generator", s) for s in config.generators]
        bank = PathBank(problem.partitions, config.alpha, config.per_partition_limit)
        rng = random.Random(config.seed)
        context = SearchContext(problem, adapter, registry, rng)
        incumbent, report, trace, errors = (), None, deque(maxlen=config.max_trace_events), []
        last_snapshot_s = -float("inf")
        last = None
        last_bank = ()
        stop_reason = "deadline"
        search_budget = budget.child(budget.remaining * (1 - config.validation_reserve_fraction))

        def snapshot(paths):
            return tuple(p.model_copy(deep=True) for p in paths)

        def valid(p):
            before = p.model_dump(mode="json")
            violations = validate_candidate(problem, p, adapter, registry)
            if p.model_dump(mode="json") != before:
                raise ValidationError("validator mutated a candidate")
            return not violations

        def score(p):
            scorer = getattr(adapter, "candidate_score", None)
            if scorer:
                return scorer(problem, p)
            return evaluate(problem, (p,), registry).phase_values

        def validated_report(paths, *, allow_infeasible=False):
            before = tuple(p.model_dump(mode="json") for p in paths)
            violations = validate_selection(problem, paths, adapter, registry, budget)
            if tuple(p.model_dump(mode="json") for p in paths) != before:
                raise ValidationError("solution validation mutated candidates")
            if violations:
                if allow_infeasible:
                    return None
                raise ValidationError("selector returned a solution violating the original problem")
            value = evaluate(problem, paths, registry)
            if tuple(p.model_dump(mode="json") for p in paths) != before:
                raise ValidationError("solution validation or evaluation mutated candidates")
            if problem.fingerprint != identity:
                raise ValidationError("solution evaluation mutated the running problem")
            budget.check()
            return value

        def check_target():
            if stop_when is None or not incumbent or report is None:
                return
            budget.check()
            if problem.fingerprint != identity:
                raise ValidationError("callback mutated the running problem")
            state_check = getattr(adapter, "validate_search_state", None)
            if callable(state_check):
                state_check(problem)
            reached = stop_when(time.monotonic() - started, snapshot(incumbent), report.model_copy(deep=True))
            if type(reached) is not bool:
                raise ValidationError("stop_when must return a boolean")
            budget.check()  # Cancellation/deadline takes precedence over a callback's request.
            if problem.fingerprint != identity:
                raise ValidationError("stop_when mutated the running problem")
            if reached:
                raise _TargetReached

        def accept_incumbent(selected, value):
            nonlocal incumbent, report
            previous_ids = tuple(p.id for p in incumbent)
            previous_values = report.phase_values if report else ()
            incumbent, report = snapshot(selected), value
            bank.protect(incumbent)
            feedback = IncumbentFeedback(
                elapsed_s=time.monotonic() - started,
                selected_ids=tuple(p.id for p in incumbent),
                previous_ids=previous_ids,
                phase_values=tuple(report.phase_values),
                previous_phase_values=tuple(previous_values),
            )
            for generator in generators:
                observe = getattr(generator, "observe_incumbent", None)
                if callable(observe):
                    observe(feedback)
            if on_incumbent:
                on_incumbent(feedback.elapsed_s, snapshot(incumbent), report.model_copy(deep=True))
            check_target()

        asynchronous = config.scheduler == "asynchronous"
        master_workers = (config.master_workers or max(1, config.workers // 3)) if asynchronous else 0
        generation_workers = config.workers - master_workers - 1 if asynchronous else config.workers
        if asynchronous:
            try:
                cloudpickle.dumps((selector, context))
            except Exception as exc:
                raise ConfigurationError(
                    "asynchronous master needs serializable adapter/plugin state"
                ) from exc
        master_executor = ThreadPoolExecutor(max_workers=1) if asynchronous else None
        pending_master = None
        master_cancel = None
        submitted_bank = ()
        submitted_paths = {}
        async_stats = {
            "mode": config.scheduler,
            "generation_workers": generation_workers,
            "master_workers": master_workers,
            "orchestration_workers": 1 if asynchronous else 0,
            "submitted": 0,
            "completed": 0,
            "timeouts": 0,
            "reinserted_solutions": 0,
            "cancelled_on_shutdown": 0,
        }

        selection_timeouts = 0
        unchanged_bank_skips = 0
        selection_timeout_streak = 0
        attempted_generators = set()

        def take_master():
            nonlocal pending_master, selector, last, last_bank, incumbent, report
            if pending_master is None or not pending_master.done():
                return
            future = pending_master
            pending_master = None
            try:
                selector, result = future.result()
            except WorkerTimeout, BudgetExpired:
                async_stats["timeouts"] += 1
                return
            async_stats["completed"] += 1
            last, last_bank = result, submitted_bank
            if result.selected:
                selected = snapshot(result.selected)
                if any(
                    submitted_paths.get(p.id) != p.model_dump(exclude={"source", "revision"})
                    for p in selected
                ):
                    raise ValidationError("asynchronous selector returned paths outside its submitted bank")
                value = validated_report(selected)
                live_ids = {p.id for p in bank.candidates}
                if better(value, report) and bank.admit_solution(selected, valid, score):
                    if any(p.id not in live_ids for p in selected):
                        async_stats["reinserted_solutions"] += 1
                    accept_incumbent(selected, value)

        def submit_master():
            nonlocal pending_master, submitted_bank, submitted_paths, master_cancel
            if not asynchronous or pending_master is not None or search_budget.remaining < 1.5:
                return
            candidates = bank.candidates
            if {p.partition for p in candidates} != set(problem.partitions):
                return
            if (
                last is not None
                and tuple(p.id for p in candidates) == last_bank
                and (last.proof_scope == "bank" or last.status == "INFEASIBLE_RESTRICTED_BANK")
            ):
                return
            if binder:
                binder(budget)
            master_context = replace(
                context,
                incumbent=snapshot(incumbent),
                bank=candidates,
                rng=random.Random(rng.getrandbits(64)),
            )
            prepare_graph = getattr(selector, "prepare_hypergraph", None)
            if prepare_graph and getattr(selector, "prepare_hypergraph_in_parent", True):
                prepare_graph(master_context, candidates, search_budget)
            try:
                owned_selector, owned_context = cloudpickle.loads(
                    cloudpickle.dumps((selector, master_context))
                )
            except Exception as exc:
                raise ConfigurationError(
                    "asynchronous master needs serializable adapter/plugin state"
                ) from exc
            master_cancel = threading.Event()
            master_budget = Budget(
                min(search_budget.deadline, time.monotonic() + max(1.5, config.checkpoint_interval_s)),
                master_workers,
                master_cancel,
            )
            submitted_bank = tuple(p.id for p in candidates)
            submitted_paths = {p.id: p.model_dump(exclude={"source", "revision"}) for p in candidates}
            pending_master = master_executor.submit(
                isolated_call,
                owned_selector,
                owned_context,
                master_budget,
                "selector",
                candidates,
                snapshot(incumbent),
            )
            async_stats["submitted"] += 1

        if resume_from:
            saved = load_checkpoint(resume_from, codec)
            same = saved["problem_fingerprint"] == identity
            if not same and not replan:
                raise CheckpointError("problem changed; use replan=True to revalidate cached paths")
            if same and not replan:
                if (
                    saved["search"] != [s.model_dump(mode="json") for s in config.generators]
                    or saved["selector"] != config.selector.model_dump(mode="json")
                    or saved.get("scheduler", "checkpointed") != config.scheduler
                    or saved.get("master_workers") != config.master_workers
                ):
                    raise CheckpointError(
                        "search configuration changed; replan from validated candidates instead"
                    )
                rng.setstate(tuples(saved["rng"]))
                if len(saved["states"]) != len(generators):
                    raise CheckpointError("generator-state count mismatch")
                for g, state in zip(generators, saved["states"]):
                    if state is not None:
                        restore = getattr(g, "restore_state", None)
                        if not restore:
                            raise CheckpointError("generator cannot restore its state")
                        restore(state)
            refresh = getattr(adapter, "refresh_candidate", None) or (lambda p, x: x)
            refreshed_inc = [refresh(problem, p) if not same else p for p in saved["incumbent"]]
            refreshed_inc = tuple(p for p in refreshed_inc if p is not None and valid(p))
            if len(refreshed_inc) == len(problem.partitions):
                try:
                    value = validated_report(refreshed_inc, allow_infeasible=True)
                    if value is not None:
                        incumbent, report = snapshot(refreshed_inc), value
                except BudgetExpired:
                    pass
                except ValidationError as exc:
                    raise CheckpointError(str(exc)) from exc
            bank.protect(incumbent)
            for p in [*incumbent, *saved["candidates"]]:
                if budget.expired:
                    break
                p = p if same else refresh(problem, p)
                if p is not None:
                    bank.admit(p, valid, score)
        try:
            check_target()  # A resumed validated incumbent may already satisfy the new target.
            while not search_budget.expired:
                if asynchronous:
                    take_master()
                    submit_master()
                if problem.fingerprint != identity:
                    raise ValidationError("plugin mutated the running problem")
                tick = search_budget.child(config.checkpoint_interval_s)
                generation_seconds = tick.remaining * (1 - config.selection_fraction)
                generation_deadline = time.monotonic() + generation_seconds
                active_generators = [
                    (gi, generator)
                    for gi, generator in enumerate(generators)
                    if gi not in attempted_generators or getattr(generator, "exhausted", False) is not True
                ]
                for position, (gi, generator) in enumerate(active_generators):
                    remaining_generation = max(0.0, generation_deadline - time.monotonic())
                    if tick.expired or remaining_generation <= 0:
                        break
                    child = tick.child(remaining_generation / (len(active_generators) - position))
                    child.workers = generation_workers
                    attempted_generators.add(gi)
                    state = dict(context.state)
                    graph = getattr(selector, "hypergraph", None)
                    if graph is not None:
                        state["hypergraph_summary"] = graph.stats()
                        if config.capture_hypergraph:
                            state["hypergraph"] = graph.snapshot()
                    context = replace(
                        context, incumbent=snapshot(incumbent), bank=bank.candidates, state=state
                    )
                    if binder:
                        binder(child)
                    spec = config.generators[gi]
                    isolated = spec.execution == "process" or (
                        spec.execution == "auto" and not getattr(generator, "cooperative", False)
                    )
                    if isolated:
                        generators[gi], batch = isolated_call(generator, context, child, "generator")
                    else:
                        batch = generator.generate(context, child)
                    buffered = isinstance(batch, (list, tuple))
                    try:
                        for path in batch:
                            # Generation has already produced this value. A slice
                            # ending must not lose a candidate committed to plugin
                            # state. Admission is charged to the original budget.
                            budget.check()
                            if isinstance(path, SolutionProposal):
                                proposed = snapshot(path.paths)
                                value = validated_report(proposed, allow_infeasible=True)
                                if value is None:
                                    bank.counts["generated"] += len(proposed)
                                    bank.counts["rejected"] += len(proposed)
                                    if child.expired and not buffered:
                                        break
                                    continue
                                if better(value, report):
                                    if bank.admit_solution(proposed, valid, score):
                                        accept_incumbent(proposed, value)
                                else:
                                    for candidate in proposed:
                                        budget.check()
                                        bank.admit(candidate, valid, score)
                            else:
                                bank.admit(path, valid, score)
                            if asynchronous:
                                take_master()
                                submit_master()
                            if child.expired and not buffered:
                                break
                    finally:
                        close = getattr(batch, "close", None)
                        if callable(close):
                            close()
                if problem.fingerprint != identity:
                    raise ValidationError("plugin mutated the running problem")
                state_check = getattr(adapter, "validate_search_state", None)
                if callable(state_check):
                    state_check(problem)
                check_target()  # A complete-model proof can arrive without a new incumbent value.
                if binder:
                    binder(budget)
                context = replace(context, incumbent=snapshot(incumbent), bank=bank.candidates)
                if asynchronous:
                    take_master()
                    submit_master()
                current_bank_ids = bank.candidate_ids if not asynchronous else ()
                cached_selection = (
                    last is not None
                    and last_bank == current_bank_ids
                    and (last.proof_scope == "bank" or last.status == "INFEASIBLE_RESTRICTED_BANK")
                )
                if bank.active and not asynchronous and cached_selection:
                    unchanged_bank_skips += 1
                if bank.active and not asynchronous and not cached_selection:
                    try:
                        selection_budget = search_budget.child(
                            max(0.001, config.checkpoint_interval_s * config.selection_fraction)
                            * (2 ** min(3, selection_timeout_streak))
                        )
                        if not selection_budget.expired:
                            spec = config.selector
                            isolated = spec.execution == "process" or (
                                spec.execution == "auto" and not getattr(selector, "cooperative", False)
                            )
                            if isolated:
                                selector, last = isolated_call(
                                    selector,
                                    context,
                                    selection_budget,
                                    "selector",
                                    bank.candidates,
                                    snapshot(incumbent),
                                )
                            else:
                                last = selector.solve(
                                    context, bank.candidates, selection_budget, snapshot(incumbent)
                                )
                            last_bank = bank.candidate_ids
                            if problem.fingerprint != identity:
                                raise ValidationError("selector mutated the running problem")
                            if last.selected:
                                selected = snapshot(last.selected)
                                current = {
                                    p.id: p.model_dump(exclude={"source", "revision"})
                                    for p in bank.candidates
                                }
                                if any(
                                    current.get(p.id) != p.model_dump(exclude={"source", "revision"})
                                    for p in selected
                                ):
                                    raise ValidationError("selector returned paths outside the current bank")
                                value = validated_report(selected)
                                if better(value, report):
                                    accept_incumbent(selected, value)
                        selection_timeout_streak = 0
                    except BudgetExpired, WorkerTimeout:
                        if search_budget.expired:
                            raise BudgetExpired("overall search budget exhausted")
                        selection_timeouts += 1
                        selection_timeout_streak += 1
                        # An unfinished slice cannot retain an older proof claim.
                        last, last_bank = None, ()
                event = ProgressEvent(
                    elapsed_s=time.monotonic() - started,
                    active_alpha=bank.active,
                    generated=bank.counts["generated"],
                    objective=report.value if report else None,
                    phase_values=report.phase_values if report else (),
                    selector_status=last.status if last else "UNKNOWN",
                    phase_optimal=last.phase_optimal if last else (),
                )
                trace.append(event)
                if on_progress:
                    on_progress(event)
                if on_snapshot and event.elapsed_s - last_snapshot_s >= getattr(on_snapshot, "interval_s", 0):
                    on_snapshot(event, bank.candidates, snapshot(incumbent))
                    last_snapshot_s = event.elapsed_s
                if config.checkpoint_path and not budget.expired:
                    save_checkpoint(
                        config.checkpoint_path, problem, config, bank, incumbent, generators, rng, codec
                    )
                if (
                    not full_budget
                    and all(getattr(g, "exhausted", False) for g in generators)
                    and last
                    and (not asynchronous or pending_master is None and last_bank == bank.candidate_ids)
                    and (last.proof_scope == "bank" or last.status == "INFEASIBLE_RESTRICTED_BANK")
                ):
                    stop_reason = "generator_exhausted"
                    break
            if asynchronous:
                take_master()
        except _TargetReached:
            stop_reason = "target_reached"
            trace.append(
                ProgressEvent(
                    elapsed_s=time.monotonic() - started,
                    active_alpha=bank.active,
                    generated=bank.counts["generated"],
                    objective=report.value,
                    phase_values=report.phase_values,
                    selector_status="TARGET_REACHED",
                    phase_optimal=(),
                )
            )
            if on_progress:
                try:
                    on_progress(trace[-1])
                except Exception as exc:
                    errors.append(f"terminal progress failed: {type(exc).__name__}: {exc}")
                    stop_reason = "error"
            if config.checkpoint_path and not budget.expired:
                try:
                    save_checkpoint(
                        config.checkpoint_path, problem, config, bank, incumbent, generators, rng, codec
                    )
                except Exception as exc:
                    errors.append(f"checkpoint failed: {type(exc).__name__}: {exc}")
                    stop_reason = "error"
        except BudgetExpired:
            pass
        except ConfigurationError:
            raise
        except Exception as e:
            errors.append(f"{type(e).__name__}: {e}")
            stop_reason = "error"
        finally:
            if master_executor is not None:
                if pending_master is not None and not pending_master.done():
                    async_stats["cancelled_on_shutdown"] += 1
                if master_cancel is not None:
                    master_cancel.set()
                master_executor.shutdown(wait=True, cancel_futures=True)
        if stop_reason == "target_reached" and config.capture_hypergraph and not budget.expired:
            prepare_graph = getattr(selector, "prepare_hypergraph", None)
            if callable(prepare_graph):
                try:
                    if binder:
                        binder(budget)
                    prepare_graph(
                        replace(
                            context,
                            problem=problem.model_copy(deep=True),
                            incumbent=snapshot(incumbent),
                            bank=bank.candidates,
                        ),
                        bank.candidates,
                        budget,
                    )
                except BudgetExpired:
                    pass
                except Exception as exc:
                    errors.append(f"hypergraph preparation failed: {type(exc).__name__}: {exc}")
                    stop_reason = "error"
        if on_snapshot and trace:
            final_event = ProgressEvent(
                elapsed_s=time.monotonic() - started,
                active_alpha=bank.active,
                generated=bank.counts["generated"],
                objective=report.value if report else None,
                phase_values=report.phase_values if report else (),
                selector_status=last.status if last else "UNKNOWN",
                phase_optimal=last.phase_optimal if last else (),
            )
            try:
                on_snapshot(final_event, bank.candidates, snapshot(incumbent))
            except Exception as e:
                errors.append(f"final snapshot failed: {type(e).__name__}: {e}")
                stop_reason = "error"
        if budget.cancelled.is_set():
            status, stop_reason = Status.CANCELLED, "cancelled"
        elif errors:
            status = Status.ERROR
        elif incumbent:
            status = Status.FEASIBLE
        elif last and last.status == "INFEASIBLE_RESTRICTED_BANK":
            status = Status.INFEASIBLE_RESTRICTED_BANK
        else:
            status = Status.NO_FEASIBLE_SOLUTION
        proof = "none"
        phase_optimal, bound = (), None
        if (
            last
            and last.selected
            and {p.id for p in last.selected} == {p.id for p in incumbent}
            and last_bank == bank.candidate_ids
            and not errors
            and status == Status.FEASIBLE
        ):
            proof, phase_optimal, bound = last.proof_scope, last.phase_optimal, last.bound
        solution = None
        if incumbent:
            try:
                solution = adapter.reconstruct(original_problem, snapshot(incumbent))
            except Exception as e:
                errors.append(f"reconstruction failed: {type(e).__name__}: {e}")
                status, stop_reason, proof = Status.ERROR, "error", "none"
                phase_optimal, bound = (), None
        diagnostics = {
            "scheduler": async_stats,
            "selection_slice_timeouts": selection_timeouts,
            "unchanged_bank_selection_skips": unchanged_bank_skips,
        }
        for i, generator in enumerate(generators):
            try:
                details = getattr(generator, "diagnostics", None)
                if isinstance(details, dict) and details:
                    diagnostics[str(i)] = json.loads(canonical(details))
            except Exception as exc:
                diagnostics[str(i)] = {"diagnostic_error": type(exc).__name__ + ": " + str(exc)}
        try:
            details = getattr(selector, "diagnostics", None)
            if isinstance(details, dict) and details:
                diagnostics["selector"] = {"backend": json.loads(canonical(details))}
        except Exception as exc:
            diagnostics["selector"] = {"diagnostic_error": type(exc).__name__ + ": " + str(exc)}
        graph = getattr(selector, "hypergraph", None)
        graph_snapshot = None
        if graph is not None:
            diagnostics.setdefault("selector", {})["hypergraph"] = graph.stats()
            if config.capture_hypergraph:
                graph_snapshot = graph.snapshot()
                graph_snapshot["scope"] = "latest_master_graph"
                graph_snapshot["solve_completed_for_revision"] = graph.solved_revision == graph.revision
                graph_snapshot["matches_final_bank"] = set(graph.nodes) == {p.id for p in bank.candidates}
        if budget.cancelled.is_set():
            status, stop_reason, proof = Status.CANCELLED, "cancelled", "none"
            phase_optimal, bound = (), None
        # Only publish an incumbent which completed independent validation while time remained.
        return SolveResult(
            status=status,
            selected=incumbent,
            solution=solution,
            objective=report,
            elapsed_s=time.monotonic() - started,
            bank_counts=bank.report(),
            trace=tuple(trace),
            errors=tuple(errors),
            phase_optimal=phase_optimal,
            proof_scope=proof,
            bound=bound,
            stop_reason=stop_reason,
            fingerprint=identity,
            diagnostics=diagnostics,
            hypergraph=graph_snapshot,
        )


def solve(problem, config=None, **kwargs):
    return Optimizer().solve(problem, config, **kwargs)
