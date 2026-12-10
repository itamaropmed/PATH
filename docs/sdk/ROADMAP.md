# PATH SDK development roadmap

The current artifact is 0.2.15, a standalone release candidate. Each step below has an acceptance gate; broad
problem coverage will come from independently verified adapters, not a claim that one decomposition fits all.

## 1. Execution isolation and checkpoint compatibility

Introduce per-run adapter factories or a documented clone contract, eliminating shared caches and budget bindings.
Test simultaneous solves with distinct problems, cancellation and plugin failures. Extend checkpoint manifests
with explicit runtime/component compatibility and corruption diagnostics. Require restart/replan whenever saved
search state is incompatible. Measure validation and callback costs; define which hooks can be isolated and which
must be cooperative, without promising arbitrary Python callbacks can be forcibly stopped in-process.

Acceptance: concurrent runs cannot share mutable solver state; interrupted/corrupt checkpoints never replace a
valid incumbent; compatible resumes reproduce seeded search behavior within documented solver limits.

## 2. BL/Reuth production bridge parity

Run approved synthetic cases inside the pinned private environment (engine 991e9d2, models 8.1.0), then a permitted
offline validation set. Compare every objective contribution, constant, priority phase, capacity, group rule and
weekly coupling against a fresh full model. Record revisions and discrepancy reports. Greatmix remains read-only.

Acceptance: independently recomputed objectives and all hard rules agree; unsupported native terms fail clearly.

## 3. Domain adapters and realistic benchmark harness

Extend scheduling, routing/time windows, assignment and packing beyond bounded reference builders. Use lazy domain
operators and compact payloads rather than materializing entire solution spaces. Keep training, hyperparameter
calibration and held-out comparisons separate. Record feasibility, objective, wall time, CPU allowance, seeds,
solver versions and restricted-bank proof scope. Never relabel historical research results as SDK results.

Acceptance per template: tiny exhaustive oracle, infeasible and boundary cases, independent final validation,
a runnable documented example, and multi-seed comparisons at equal resource budgets on representative instances.

## 4. Calibration and replanning at scale

Exercise late improvements, partition imbalance, changed resource availability, rule drift and incomplete searches.
Measure memory and checkpoint growth as alpha increases. Include candidate provenance and invalidation reasons.
Profiles require independent holdouts before being labelled validated; unsupported plateaus remain inconclusive.

Acceptance: bank limits preserve incumbent/coverage; new data triggers the documented refresh rules; calibration
and replay fit a single campaign budget and preserve the user's objective and fixed normalization.

## 5. Distribution and service readiness

Add clean-install and supported-platform CI, dependency/security maintenance, API compatibility policy, structured
progress/failure telemetry and performance regression gates. Profile first; accelerate hot paths in Rust only
when measurements justify it. Keep business data and optional private dependencies out of core distributions.

Acceptance: reproducible builds and documented operating limits; no production-ready label until parity,
isolation and representative-scale acceptance gates have evidence.

## Delivered in 0.2.0

Client field mapping and day/week grouping, function-based extension helpers, tabu/random restart, adaptive
portfolios, explicit timed solving and alpha exploration, and a tested SCIP MILP bank selector now form the
reusable onboarding/search layer. Next, measure convergence on approved synthetic BL/Reuth variants and improve
portfolio feedback using measured global incumbent improvements. Native HiGHS wrappers, constructive ACO,
MCTS and GNN policies need separate backend/domain implementations and acceptance evidence.

## Delivered in 0.2.1

Registered adapters are run-owned through factories, clone hooks or defensive copies; solves snapshot
registrations. Native production-bridge components retain one coherent runtime per solve, and calibration
replay binds a fresh runtime budget. Concurrency and shared-state regressions accompany this increment.
The broader execution, parity and representative-scale release gates above remain in force.

## Delivered in 0.2.2

Opt-in generator allocation based on independently validated global incumbent improvements now closes a
feedback loop from bank optimization to generation. Novelty allocation remains the default. Attribution,
checkpoint compatibility, non-additive objectives, numerical phase tolerance and asynchronous master events
have regression coverage. See [the three-stage search plan](three-stage-search.md) for the remaining
algorithmic experiments and the representative paired-ablation gate.

## Delivered in 0.2.3

Optional native flow search reuses per-worker insertion workspaces and local buffers, with bounded-work
deadline polling. Exact recurrence and move-sequence regression checks accompany the change. Performance
claims remain scoped to measured cases; the 76-template audit does not become all-template solver support.


## Next measured scheduling speed gap (2026-12-07)

The job-shop acceptance study reaches instances whose makespan equals an independent machine-work
lower bound, while `ModeScheduleModel.solve(full_budget=True)` still consumes the whole budget and
returns bank-scoped proof. Native block search already stops its internal loop at that bound, so
faster kernel search alone cannot fix the public API's unnecessary remaining time.

Next experiment: a budgeted, owned-snapshot **normal early-stop predicate** in the engine, distinct
from cancellation/failure and carrying no proof authority itself. Built-in scheduling wrappers can
supply original precedence/resource-energy lower bounds, independently validate the retained whole
solution, and promote global proof only on equality. User predicates may terminate search but must
never create proof claims. Include seed/checkpoint incumbents, asynchronous master cleanup, caller
cancellation precedence, invalid/mutating callbacks and unchanged multi-phase/global objective semantics
in the gate. Preserve the frozen 0.2.10 study as its baseline; do not patch a running campaign or pool
post-upgrade best outcomes. This was planned in 0.2.10 and is implemented/tested in 0.2.11; see [normal targets and certified scheduling termination](early-stopping.md).


## Delivered in 0.2.13 and next acceptance gates

Closed: portfolio iterator cleanup/accounting on early stop, pending-state checkpoint round trips, strict
portfolio-state/configuration validation, and opt-in local service job/result recovery. Added improvement
magnitude/charged-effort allocation; mixed development evidence keeps it opt-in.

Next algorithmic work: master coverage/resource pressure signals; persistent native workers with bounded
state; exact incremental neighborhood evaluation; representative held-out paired comparisons. LP pricing
requires an explicit relaxation/pricing contract and must not inherit original-problem proof claims from
a heuristic pricing run or a restricted-bank optimum.

Next service delivery gates: deployment supervisor/orphan cleanup, retention/quotas/deletion, schema
migrations/backups and authenticated tenant isolation. Production BL/Reuth bridge parity remains unverified.
The job journal does not close those gates or add benchmark-family coverage.


## Delivered in 0.2.14: two public packing adapters

Executable comparison coverage is 18/76 (58 gaps), separate from sixteen bounded finite builder IDs.
BPPC/CBPP public records have independent validators and matching PATH/CP-SAT/Hexaly dispatch.
The two-color CBPP special case is solved exactly and independently cross-checked on all supplied
inputs; the general multi-color problem retains the general model and pending performance gates.
Cutting stock remains pending because the supplied catalogue entry is a two-dimensional band model.
Next batches must similarly preserve actual template semantics rather than inflate coverage with
loosely related scalar/reference models.


## Delivered in 0.2.15

Seven new independently validated discrete public-data adapters raise executable comparison dispatch to
25/76 (51 gaps). Exact table lookups extend the algebraic model and hypergraph dependencies, with an
opt-in cheap retention policy for coupled objectives. Readers and tiny exhaustive oracles are separate
from the matched public-data performance screen. Next gates are specialized domain/native generation,
held-out quality and convergence tuning, remaining catalogue adapters and unchanged production parity.
See [the seven-family report](discrete-coverage.md); no aggregate superiority claim follows from coverage.


## Delivered in 0.2.16 / next performance gates

Three optional native discrete proposal kernels, indicator expressions, compact social symmetry, original-bound stopping and auditable 76-entry competitive accounting are delivered. Coverage remains 25/76; the five-seed confirmation yields no new joint performance catalogue gate. Next priorities are setup/admission latency before native search, persistent bounded native car search, new heldouts and controlled-host convergence replication. Do not select configurations retrospectively from the confirmation seeds or conflate coverage with wins. See [native discrete study](native-discrete-search.md).


## Delivered in 0.2.17

Compact selected-cost expressions remove a major startup bottleneck without dropping original rules. One fresh FLP instance passes the existing strict-score/censored-speed gate; a second yields optimum ties and descriptive timing improvements, without passing the current all-comparator gate. The target remains 30/76 and executable coverage 25/76. Next work: additional verified structural traits, persistent bounded search state, richer repair neighborhoods and separately predeclared mixed-outcome competitive evaluation. [Evidence](compact-models.md).


## Delivered in 0.2.18

Reusable rolling penalties and exact label counts reduce model expansion; native car search has exact bitset swap deltas and relocation neighborhoods. Adaptive slices address underused generation budgets while keeping a short first observation. The benchmark harness includes a stronger direct one-hot CP-SAT comparator and retains its algebraic alternative. Both sets of fresh heldouts still favor Hexaly; the second phase includes stronger CP-SAT baselines and different inputs, so it cannot estimate a paired improvement from the budget change. No catalogue gate or family coverage is inferred from throughput or development improvement alone. Next gaps include persistent native worker state, richer coupled repair, additional exact domain adapters and private production parity. [Report](rolling-search.md).


## Delivered in 0.2.19

Structured cycle generation makes recognized feasibility-preserving assignment/count moves available to client models. Native continuation retains trajectories across car/social slices, with safe checkpoint and CPU-budget handling; mixed development results keep it opt-in. Isolated restart probes constrain what can be inferred about Hexaly; they do not disclose its private algorithm. Remaining work includes faster generic incremental objective evaluation, richer coupled repair/pricing, additional problem adapters and independently validated competitive gains. [Evidence](search-mechanisms.md).
