# Normal targets and certified scheduling termination — SDK 0.2.11

The generic engine can stop at a client target. The built-in scheduling wrappers separately certify
an original optimum when a validated schedule attains an independent original-problem lower bound.
A user target alone never acquires proof authority.

```python
from pathopt import Optimizer, SolveConfig

result = Optimizer(registry).solve(
    problem, SolveConfig(time_limit_s=30, workers=4),
    stop_when=lambda elapsed, paths, report: report.raw["fulfilled"] >= 25,
)
print(result.status, result.stop_reason, result.proof_scope)
```

`stop_when` receives elapsed time, owned path copies, and an owned `ObjectiveReport`. It runs only
after a new incumbent has passed complete feasibility/objective validation, or on a revalidated
checkpoint incumbent before new generation. It must return exactly `True` or `False`. It does not
change objective weights, normalization, soft penalties, constants, or ordered phase values.
A mutated callback copy cannot rewrite the retained incumbent. Unknown/non-Boolean results and
callback failures preserve the validated incumbent and report an error without an optimality claim.

A satisfied user target returns `stop_reason="target_reached"`; feasibility status remains separate
from proof scope. A previous valid bank proof may remain bank-scoped, but the predicate creates no
proof, bound or globally optimal phase flag. A user could stop at a deliberately suboptimal target.

## Cleanup, cancellation and checkpoint behavior

Normal target termination closes the active generator and cancels/reaps an in-flight asynchronous
master before returning. Generator finalizers and worker cleanup count toward API elapsed time.
Cooperative hooks/finalizers still obey their budget contracts; the SDK does not make arbitrary
Python callbacks hard real-time. Cancellation or deadline expiration during the target callback
wins over its return value. Caller cancellation clears proof/phase/bound claims while preserving
already validated decisions. A terminal progress event and optional final snapshot remain available.

When configured, an early stop saves a checkpoint. A resumed validated incumbent is checked against
the new target before a new generator call; changing the target does not change the objective or
restore an unverified proof. The predicate itself is application code and is not serialized as
optimizer state. Ordinary checkpoint objective/search compatibility checks continue to apply.

## Built-in original scheduling certificates

`ModeScheduleModel.solve` and `ProjectModel.solve` now default to `stop_when_proven=True`.
Their bound is computed from an owned original-model snapshot, independent of the candidate bank:

* minimum-duration precedence/release longest paths (single-mode durations for projects);
* renewable resource-energy minima divided by resource capacity;
* for mode models, the corresponding aggregate renewable-energy bound.

Mode-dependent/nonrenewable/calendar restrictions can make these relaxations weak; they never
justify relaxing hard constraints. Full original-solution validation still checks every modeled
rule. A weaker bound that is not attained leaves search running. A better-looking bank score,
user predicate, native heuristic status, or plain Python KPI cannot substitute for the certificate.

On exact bound attainment, the retained schedule, objective and phase value are independently
checked again against the owned original data. A feasible, error-free result then has
`proof_scope="global"`, `phase_optimal=(True,)`, and `stop_reason="global_bound"` if it stopped early.
The SDK maximizes gains minus penalties: the makespan KPI is positive, but `result.bound` equals
**negative makespan**, matching `result.objective.value`. Diagnostics expose the original positive
bound with `direction="lower"` and `scope="global"`. `global_proof_time_s` and `elapsed_s` include
setup, cleanup and final certificate checking. No `OPTIMAL` feasibility enum is introduced.

If an original bound already proves the admitted incumbent optimal, the SDK need not launch a
restricted-bank solve. With `capture_hypergraph=True`, it prepares the final graph and labels whether
that graph was actually solved; an original certificate does not pretend a master solve occurred.
Ordinary asynchronous project graph preparation stays in its worker to avoid duplicating its cost.

For full-budget exploration, convergence curves or calibration, disable early termination explicitly:

```python
result = model.solve(seconds=30, workers=4, stop_when_proven=False)
```

This continues search until its ordinary budget/exhaustion rules apply. The final retained schedule
may still be certified globally if it attains the original bound. Generic `Optimizer.solve` and
calibration workflows do not acquire an automatic scheduling predicate; the high-level wrappers own
this certificate logic. Business KPIs and user lambda vectors are not automatically tuned or replaced.

## Evidence and scope

The frozen 0.2.10 [six-case study](jobshop-search.md) showed fast primal improvements followed by
unnecessary continued search on la06/la09. The targeted follow-up compares normal PATH, block search
with/without bound stopping, checkpointed block search, CP-SAT and structured Hexaly on la06/la09 plus
ft10 as an unattained-bound counterexample. Twelve seconds, four-worker ceiling, seeds 0/1/2,
rotated methods and separately reported license wait: 54 trials. These cases were selected after
baseline inspection, so this is a mechanism/ablation study, not independent held-out generalization.
The original native search kernel is unchanged. Shared host load is uncontrolled.

Tests exercise target input ownership, original multimode bounds versus an exhaustive oracle,
non-additive/ordered objective preservation, invalid returns, caller cancellation, late callbacks,
checkpoint resume, generator cleanup, in-flight master reaping, captured-but-unsolved graphs,
full-budget opt-out and original-model ownership. The backend remains optional; no Hexaly solver
or license is used by PATH itself. These changes do not certify all 76 catalogue entries.
