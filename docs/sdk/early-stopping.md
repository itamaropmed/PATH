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


## Release confirmation — 54 trials after the slice-boundary fix

[Release confirmation evidence](evidence/scheduling-stop-confirmation-20261207.json) retains all 54
records, timings, hashes, cutoff distinctions and final-solution replay checks. The [initial 54-trial
ablation](evidence/scheduling-stop-20261207.json) remains separate; no phase minima are pooled.
All 108 follow-up final schedules passed independent original-model feasibility, makespan and
input-hash checks. Every PATH global certificate was also checked against the original analytic
bound; globally proven values agree across solvers. All trials completed without recorded errors.
The earlier 90-trial block study is another distinct phase. Total replayed full-SDK finals: 198.

The first CI attempt failed an existing 250 ms alias-safety test before any incumbent reached its
selector. Its fixture now supplies deterministic staged candidates, verifies at least two selector
calls, and still checks alias protection against independently recomputed objectives. Investigation
also found a general slice handoff issue: a generator can commit an emitted candidate to its state
just as its slice expires. The engine now admits that already-produced value while the original
budget remains live, closes an expired streaming generator without requesting further work, and
admits already-buffered values under the same original budget. Deterministic expired-slice regression
cases cover a full proposal and a buffered multi-partition bank. This does not extend the solve's
overall deadline or accept unvalidated data. The release confirmation includes this production fix.

Median end-to-end API seconds, including setup/serialization, cleanup and final validation.
Every method returns and certifies the optimum in all three trials (926 for la06, 951 for la09).

| Case | PATH default | Blocks, full budget | Blocks, early stop | Blocks, checkpointed | CP-SAT | Hexaly structured |
|---|---:|---:|---:|---:|---:|---:|
| la06 | 0.2652 | 11.4183 | 0.1623 | 0.1010 | 0.0506 | 0.3141 |
| la09 | 0.3332 | 11.4068 | 0.1621 | 0.1126 | 0.0775 | 0.3099 |

The like-for-like asynchronous block policy improves median API time by about 70x when bound
stopping is enabled. The checkpointed comparison additionally changes orchestration/worker
allocation within the same four-worker ceiling; do not attribute its entire 101x/113x improvement
to stopping alone. It is about 2.8x/3.1x faster than this Hexaly formulation on these selected cases.
CP-SAT remains about 1.5x/2.0x faster than checkpointed PATH. Default PATH's CP portfolio still has
more orchestration overhead than the dedicated block generator.

Proof strength is the same across these easy-case methods, including the full-budget PATH control
at return. The change avoids unnecessary remaining search rather than accepting worse quality or
replacing the objective. The initial ablation observed the same behavior, with different timings.

For ft10, the original lower bound is only 655 while the independently proven optimum is 930.
No PATH run fabricates a global proof. Release-confirmation medians:

| Method | Makespan | API seconds |
|---|---:|---:|
| PATH default | 937 | 11.4160 |
| Blocks, early stop | 944 | 11.4104 |
| Blocks, full budget | 945 | 11.4259 |
| Blocks, checkpointed | 938 | 11.4183 |
| CP-SAT | 930 | 4.1723 |
| Hexaly structured | 940 | 12.0352 |

PATH correctly keeps searching on ft10, and CP-SAT still wins. Scores vary across wall-time-limited
runs; neither the initial ablation's 951-versus-938 block medians nor confirmation's 944-versus-945
medians establish a quality effect from stopping. No baseline/ablation/confirmation best outcomes
are pooled. This is a necessary speed/correctness improvement, not closure of the hard-case gap.

These timings are on shared Energy1 (256 logical CPUs, uncontrolled load recorded in evidence),
three repeated seeds and cases selected for the observed mechanism. They are not confidence
intervals, vendor benchmark reproductions, or generalization to all scheduling/76 templates.
Critical release-source hashes match the frozen confirmation. The native Rust algorithm is the
same in both ablation phases; its reused binary hash and matching source are recorded.
