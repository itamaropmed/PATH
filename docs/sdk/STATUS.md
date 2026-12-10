# Release gates and remaining coverage

This is SDK 0.2.19 **release-candidate implementation**, not authorization to replace a production scheduler.

Implemented and automatically tested: standalone engine, objective/constraint primitives, CP-SAT/GA/SA, custom
optimizer isolation, candidate-bank invariants, deterministic small exhaustive comparisons, checkpoint replan,
plateau diagnostics and real replay confirmation, native-model bridge contracts, numerical black-box search,
CLI and template catalogue packaging.

Outstanding production gate: install the optional bridge in the pinned private runtime, execute approved
synthetic integration inputs and a permitted private offline validation set, compare every native objective term
and every hard rule with the production response/evaluator, then record the verified revision and results.
No production deployment, real-patient benchmark run or Greatmix write is performed by this SDK task.

Template status is explicit: 16 built-in builder ids currently cover bounded examples across multiple families;
76 versioned catalogue entries index the requested problems; public-adapter and finite-reference metadata are separate. `planned` entries do not solve that problem yet.
Complex variants (routing breaks, stochastic scheduling, nonlinear blending, specialized simulation, etc.) need
their own exact adapters/operators and acceptance tests. A generic plugin interface does not establish their
correctness or performance. Rust bank selection and optional packing, renewable-project and permutation-flow generators are implemented; full native orchestration and the remaining domain generators are pending.

## 0.1.1 hardening

Candidate admission is transactional, including eviction scores and counts. Invalid/empty/nonfinite ranking
vectors and inconsistent rank dimensions fail before admission. Protection reserves enough bank capacity for
missing partitions and checks per-partition limits. Candidate validation and scoring may inspect, but cannot
rewrite, candidate values. Callbacks receive owned copies; retained callback references cannot rewrite the bank.

Generators, selectors, snapshot callbacks and reconstruction receive separate incumbent snapshots. The engine
checks selected decisions and metrics against the current bank and detects candidate mutation during final
validation/evaluation. A plugin failure preserves the last independently validated incumbent and clears proof
claims. These are correctness boundaries for plugins, not a sandbox for untrusted Python code.

Explicit `replan=True` starts fresh search state, including when the problem is unchanged and generator/selector
settings change. Ordinary resume still requires compatible search settings and restores checkpoint search state.
Profiles from 0.1.0 require recalibration because runtime compatibility includes the SDK version.

See [the development roadmap](ROADMAP.md) for the remaining release work. Stateful adapter instances must not
be shared between concurrent solves. Cooperative adapter/KPI/callback hooks must obey their budget contracts;
process-isolated generator/selector deadlines do not establish a hard end-to-end deadline for arbitrary hooks.

## 0.2.0 client onboarding and solver extensions

Added reusable strict table/field/reference mapping and configurable decomposition; function-based adapter and
generator hooks; random-restart/tabu generation; coverage-first generation; a checkpointable adaptive portfolio;
public `run_for` and `explore` workflows; and a SCIP-backed MILP bank selector with explicit constraint/global-KPI
encodings and independent numerical checks. See `client-onboarding.md` for examples, scope and operating limits.

GNN, ant-colony, MCTS and general nonlinear backends remain custom integrations, not tested built-ins. No private
BL/Reuth data was committed or live production scheduling run performed in this development batch.

## Native/Hexaly development milestone (2026-11-29)

An opt-in Rust exact restricted-bank selector and independently validated optional licensed Hexaly comparison models are implemented. This is not a full Rust rewrite or all-template certification. See [native scope and build instructions](native-backend.md) and the [licensed comparison protocol](../../examples/sdk/hexaly_study/LICENSED_COMPARISON.md). The template coverage inventory explicitly marks outstanding gates.

## Coordinated scheduling development (2026-11-29)

Complete-solution proposals now support atomic cross-partition incumbent replacement, with
independent validation and owned incumbent callbacks. Experimental job-shop, aircraft and
batch scheduling plugins include coordinated repair, a native Rust critical-path tabu
executable, and a separately named adaptive search variant. The SDK regression suite reports
147 passing cases, with four licensed tests requiring explicit opt-in. Matched Energy1
experiments are in progress; no across-family superiority claim is established.
See [scheduling search and comparison protocol](scheduling-search.md).


## Declarative interval projects and parallel generation (2026-11-29)

Added a public single-mode renewable-resource `ProjectModel`, strict Patterson ingestion, a bounded parallel
generator, custom-generator examples and current-bank interval selection. The complete regression suite has
167 passing tests, with four licensed tests requiring explicit opt-in. Five reproducibly sampled RG300 cases
are running on Energy1 with frozen source/data manifests (60 seconds, eight workers, three seeds, all three
methods). No across-catalog superiority is established. See [project modeling](project-model.md).


## Explicit algebraic model facade (2026-11-29)

Added `Model`: bounded integer/Boolean decisions, fixed-duration intervals, rational weighted expressions,
hard comparisons, explicit soft violation terms, cumulative/no-overlap/all-different rules, user-defined
path blocks and selectable/custom generation methods. The original rules remain in an exact restricted-bank
master. Compilation is budgeted and numeric objective encodings are independently verified. Checkpoint,
cancellation, input-isolation and spawned-function cases are tested. See [the scoped modeling API](modeling.md).
The API is not a complete Hexaly language implementation or a general nonlinear compiler.


Deadline diagnostics distinguish a completed search slice from an algorithm exception. High-level model/project
searches retain valid incumbents and expose per-generator timeout counts; direct parallel configurations remain
strict by default. The frozen Energy1 experiment retains its original strict policy and error records.


## Explicit hypergraph / asynchronous master milestone (2026-11-29)

Candidate nodes now have explicit partition, coverage, incompatibility and weighted-capacity hyperedges.
Unresolved global constraints and non-additive objectives retain exact symbolic/native encodings; standalone
MWIS refuses them. Graph updates have stable IDs, revisions and owned snapshots. `continuous=True` enables
concurrent isolated bank selection while generators continue, with a shared worker allowance. Late solutions
are checked against the submitted snapshot, fully validated and re-admitted atomically after eviction.
Tests include exhaustive tiny weighted selection, multiway capacity, transactional updates, genuine execution
overlap, stale snapshots and forged-node rejection. Native CP models are rebuilt per selection; incremental
solver-tree reuse is not implemented. See [hypergraph contracts](hypergraph.md).

A scalable pattern-packing API covers scalar/vector sizes and pairwise conflicts, with exact item coverage,
diversified first-fit and bounded destroy/repair subproblems. Tiny CP and complete-bank models match independent
exhaustive oracles; the three optional licensed packing checks passed on Energy1. See [packing](packing.md).

The current Hexaly benchmark index contains 21 articles / 18 distinct families in our source inventory.
`examples/sdk/hexaly_study/benchmark_inventory.json` records URLs, source hashes and actual implementation
status. Bounded reference templates are not scalable benchmark adapters. Several families remain unimplemented.
Neither generic modeling nor a plugin extension point certifies those families. There is no all-benchmark
superiority claim: the completed five-case RG300 comparison favors Hexaly overall; one original strict-policy
PATH run failed and is retained. A separate lifecycle verification does not replace that failed observation.


## Native structured-search milestone (2026-11-29)

Added opt-in Rust ejection-chain packing and renewable-project schedule generation, independent full response
validation, warm-start reuse, process deadlines/cancellation, parallel working-memory guards and generator
search diagnostics. Kernels feed the existing explicit bank/master architecture. Random synthetic validation
covers vector/conflict packing and project DAGs; rollback, zero-duration behavior, invalid native responses and
running timeouts are tested. See [competitive research](competitive-research.md). Initial matched development
comparisons show a speed improvement on one vector case, with losses retained on other cases; no all-family
superiority or private-production parity is claimed. Held-out screening is separate from development data.


Checkpointed master slices now distinguish their own timeout from exhaustion of the overall search budget.
An expired master slice preserves the validated incumbent, clears unfinished proof claims and retries with
bounded budget backoff. A regression verifies continued optimization and an increased retry allowance.
Original frozen benchmark campaigns remain unchanged; corrected-runtime confirmation is recorded separately.


## Structured flow search and observed trajectories (2026-11-30)

Seven strict scheduling formats parse 151 supplied public files; all 76 templates have separate discovery and
acceptance records. Optional Rust flow generation adds accelerated insertion, partial-sequence improvement,
parallel neighborhoods and shared incumbents. The comparison runner distinguishes an SDK/solver-returned
solution from a common baseline seed and records bounded observed incumbent trajectories. Native search and
exact master proofs retain separate scopes. Tests cover original-model validation, invalid native responses,
variant refusal and graph visibility when asynchronous master optimization times out. There is no claim of
all-template support or universal superiority. See [competitive research](competitive-research.md).

## 0.2.1 run isolation and solver-product direction

Per-run registration snapshots and adapter factories/clone contracts isolate registered adapter state.
Uncopyable adapters require an explicit factory or clone hook. BL/Reuth adapters rebuild runtime state
and bind their metric and selector to that same run runtime; calibration confirmation uses fresh bindings.
Explicit adapters and callback closures remain application-owned and must not be shared unsafely.
See [solver-product scope](solver-product.md) for acceptance gates and current service limitations.

## 0.2.2 validated-incumbent portfolio feedback

Immutable feedback connects fully validated global improvements to generator allocation, including asynchronous
master improvements. `reward_mode="incumbent"` is opt-in; novelty remains the default pending representative
paired ablations. Attribution is bounded/checkpointable, lexicographic phases stay intact, and observer failures
retain the validated incumbent. The synthetic equal-turn example is a mechanism check, not a benchmark win.
See [the three-stage search plan](three-stage-search.md) for algorithmic targets and remaining acceptance gates.

Checkpointed master search also reuses a completed proof on an unchanged bank and resolves again on any
bank change; unproven results are retried. Bank ID checks avoid copying full payloads. Public licensed
Hexaly probes record official post-solve iteration statistics with raw traces, not inferred hidden moves.

## 0.2.3 native flow-search throughput

The flow kernel reuses insertion labels and permutation buffers and batches deadline polling within bounded
work. Rust correctness tests compare insertion scores and descent moves with naive references. Native protocol
and Python validation stay unchanged; this does not port every domain or the full solver to Rust. See
[native scope and measurement](native-backend.md) for the predeclared synthetic throughput experiment.

## 0.2.4 cross-domain restricted-bank pruning

The Rust selector bounds remaining resource usage across partitions with exact u128 arithmetic. It can reject
impossible capacity/coverage branches before enumerating their completions. Memory is bounded; non-indexed
rows keep all exact original checks, and interrupted bound construction never provides an infeasibility proof.
Selector statistics reach the owned public result diagnostics. Seven tiny domain models agree with an independent
exhaustive selector, in addition to the existing 50 random differential banks. These checks establish reference
correctness, not scalable routing support or production BL/Reuth parity. Unsupported global terms still fail.

A 12-family public-data screening campaign uses frozen configurations, licensed Hexaly and CP-SAT comparisons,
equal declared per-case resources, rotated execution order and original traces. See [the observations and limits](cross-family-screen.md).

## 0.2.5 optional search diversification

Stall-aware CP scheduling repair and feasible tabu restarts are opt-in. Checkpoints preserve the policy and
stagnation counters; policy mismatch fails explicitly. The ordinary engine validates all proposed solutions
and retains its best incumbent. Direction-aware convergence metrics integrate observed step functions and
exclude late/worsening observations. A predeclared matched comparison is retained independently of release
correctness gates; performance regressions are not hidden. See [research and implementation boundaries](founders-research.md).

The completed [convergence study](convergence-study.md) does not justify changing the default search policy.

## Gap-driven repair and separate plateau experiments — 2026-12-02

Added opt-in critical-chain and order-preserving mode-schedule neighborhoods, an explicit gap-audit queue, and a separate stop/repair/restart comparison harness. Defaults remain unchanged: ft10 ablations did not improve reliably. In three equal-total-budget Mk02 intervention trials, PATH repair reduced Hexaly's observed plateau from 29 to 27; restarted Hexaly retained but did not further improve the repaired result. CP-SAT repair also helped. See [the protocol, all results and limitations](plateau-study.md). This is 66 development trials, not new coverage of all catalogue families.

## 0.2.8 native scheduling portfolios and shutdown hardening — 2026-12-03

Opt-in RCPSP diversification and complementary-policy generation preserve the ordinary bank/master and independent validation. In a fresh five-case, three-seed, twenty-second/eight-worker comparison, diversified native PATH strictly beats both tested competitors on all five medians, versus four for the previous native policy. Two individual native-policy regressions remain visible. A separate exploratory three-case portfolio follow-up also beats both competitors on all three medians. These are overlapping development cases, not eight distinct wins or an all-family claim.

The experimental fixed-machine job-shop plugin passed feasibility/integration checks but lost its comparative performance gate; it remains an explicit research plugin with no convenience flag or default promotion. Service shutdown now tolerates concurrent reaping and does not signal an already-killed owned process group twice. See [all 123 full-SDK observations, frozen configurations and limitations](scheduling-upgrade-20261203.md). No new HTTP service family or private production deployment is included.


## 0.2.9 exact native knapsack and service expansion (2026-12-07)

A single-capacity integer `KnapsackModel` uses lazy block candidates, the ordinary capacity master,
and a new optional Rust generator: rational fractional dual bounds, reduced-cost fixing, bounded
capacity DP and an exact branch-and-bound fallback. Global proof is promoted only when the
independently validated retained solution attains the native exact certificate. Public SDK installation
still needs no private solver, license or Rust compiler; the native executable is built separately.

The service now accepts RCPSP and knapsack, with original-problem bounds explicitly scoped and
separate from restricted-bank optimality. Native results that outlive a generation slice are retained
for retry instead of falsely exhausting the generator. Checkpoints restore feasible warm solutions,
never serialized proof claims. See [knapsack scope and evidence](knapsack.md).

The catalogue has 16 executable comparison runners and 60 remaining implementation gaps; this is
not 16 certified family-wide wins. Service jobs remain in memory. Private BL/Reuth production
validation, durable service operations, native packaging and broad held-out evaluation remain gates.


## 0.2.10 optional native job-shop block policy and service endpoint

The Rust job-shop kernel now offers `critical_blocks`: reusable exact DAG scoring, critical-block
insertions, pair-based tabu, bounded elite restarts and active-schedule construction. The old `adjacent`
policy stays the plugin default. The existing Python/CP scheduling default remains unchanged.
[Job-shop development and acceptance](jobshop-search.md) separates its native-only pilot from the
90-trial whole-SDK comparison. No performance promotion is based on the pilot alone.

The service adds fixed-machine `jobshop`, with operator-owned executables, strict strategy/format
selection, independent validation and explicitly scoped original makespan lower bounds. Attaining an
independent original bound is distinguished from a restricted-bank optimum. HTTP now covers five
families; the catalogue still has 16 runnable comparison entries and 60 missing implementations.


## 0.2.11 normal targets and original scheduling bound certificates

`Optimizer.solve(stop_when=...)` provides normal, budgeted stopping on owned validated incumbent
snapshots without creating proof claims. Scheduling wrappers default to independent original-bound
termination, with a full-budget opt-out. Exact bound attainment is checked against owned original
model data; cancellation clears proof/phase/bound claims, active generators close, and asynchronous
masters are reaped before return. [Semantics and targeted ablation](early-stopping.md).

The completed [90-trial job-shop comparison](jobshop-search.md) retains its CP-SAT losses and
tradeoffs against default PATH. Neither that study nor early stopping establishes all-family
competitiveness. Catalogue runner coverage remains 16/76; the HTTP service supports five families.


## 0.2.12 cooperative job-shop search

Run-owned complete-model CP certificates, reusable within-checkpoint generation time, configurable
checkpoint intervals, opt-in Rust boundary moves and a compact original job-shop encoding are
implemented. [Job-shop usage, evidence and limitations](jobshop-cooperative.md) retain the CP-only
ablation and mixed native/compact outcomes. Existing defaults are preserved. This does not change
the sixteen-runner catalogue coverage or close the sixty implementation gaps.


## 0.2.13 allocation lifecycle and durable service recovery

Portfolio cleanup/accounting now survives early close/failure, excludes consumer suspension time and
validates a versioned configuration-bound checkpoint. [Improvement-per-effort allocation](portfolio-effort.md)
is opt-in; its frozen 45-trial ablation has mixed results against unit credit and does not supersede the
stronger cooperative job-shop strategy. Forty-five independently replayed final schedules are retained.

The service adds an optional local SQLite journal: completed results survive restart, interrupted jobs
retain their last committed validated incumbent and are marked failed, and disk failures stop admission.
[Recovery semantics and remaining deployment gates](service.md) explicitly distinguish historical result
recovery from automatic solver resume. No production deployment, private bridge parity or all-76 coverage
is claimed. The catalogue remains sixteen executable runners and sixty implementation gaps.


## 0.2.14 executable coverage: 18/76

BPPC and CBPP now have strict public-input adapters, independent original-rule validation, catalogue
comparison runners and a runnable SDK example. [Packing expansion](packing-variants.md) separates
160 parsed public files, 150 exact two-color SDK optima, and a mixed 48-trial solver screen. The
catalogue has **18 executable comparison entries and 58 implementation gaps**. The sixteen bounded
finite builder IDs remain a separate counter. Two-color matching is a proved special case; general
colored packing and other missing variants do not inherit its guarantees. Seed preservation and
original-bound early stopping also improve the existing packing wrapper. No all-template win or
production deployment is claimed.


## 0.2.15 — seven discrete public-data adapters

Executable catalogue comparison coverage reaches **25/76**, with **51 gaps**. Added strict public-data
FLP, CFLP, QAP, car sequencing, SALBP, steel slabs and social golfer adapters; independent original-rule
validation; domain-seed/swap plus CP-LNS generation; and CP-SAT/licensed Hexaly comparison dispatch.
All 318 supplied files parse, and fourteen preselected public inputs pass model/seed equivalence preflight.
Exact integer lookup expressions retain global hypergraph dependencies; opt-in neutral retention avoids
repeated full-KPI ranking of partial paths. Existing default ranking is preserved.

These are Python/CP-backed additions, not seven new Rust kernels or 25 wins. Service-family and private
BL/Reuth parity gates remain unchanged. See [models, protocol and evidence](discrete-coverage.md).


## 0.2.16 native discrete generation and competitive accounting

Rust exact-delta proposal generators support facility location, car sequencing and social golfer, with independent Python validation, explicit indicator expressions, compact social models and original-bound stopping. Executable coverage remains **25/76**. A 195-trial five-seed confirmation yields strict score improvements on both social-golfer heldouts but **zero new joint speed/score catalogue gates** under the declared protocol. The 30/76 target remains open. See [implementation, complete results and limitations](native-discrete-search.md).


## 0.2.17 compact model generalization

A reusable exact `Model.min_selected` operator and cheaper compiler leaf keys reduce selected-cost representation overhead. Generic custom models retain hard/global rules, hypergraph dependencies, independent evaluation and checkpoint compatibility. Fifty fresh heldout comparisons yield one qualifying strict-score/censored-speed instance; the second ties Hexaly at the published optimum but does not meet the existing uniform gate. No new catalogue gate is claimed; coverage remains 25/76. See [the complete report](compact-models.md).


## 0.2.18 rolling structure and richer search

Added reusable exact rolling-window excess and global-cardinality primitives, compact car/social models, threshold-bitset swap deltas and exact relocation search. Budget-aware native slices retain a fast first observation. The CP-SAT car comparator now includes a separately validated direct one-hot model as well as the algebraic IR. Both frozen confirmation phases remain measured losses against Hexaly, with all 90 original solutions replayed successfully; phase two beats both CP-SAT formulations but adds no joint catalogue gate. Coverage stays 25/76 and 30/76 wins remain an open target. [Complete evidence and scope](rolling-search.md).


## 0.2.19 independent search mechanisms

Added a reusable feasibility-checked adaptive cycle generator for exact-count/all-different models; optional native car/social continuation with validated instance-bound checkpoints; faster original car validation; and public discrete checkpoint/resume/replan/cancel plumbing. Hexaly appears only in the isolated authorized comparison harness, with a runtime import-blocking test for PATH. Exposed development ablations keep continuation opt-in. [Research, behavioral probes, limitations and prospective results](search-mechanisms.md).

The 0.2.19 confirmation completes 60 five-seed trials on two new inputs: default PATH beats both CP-SAT formulations but loses to Hexaly. Continuation ties/worsens the medians and remains opt-in. Structured algebraic generation is implemented and validated but not competitive with native search on these cases. No new catalogue gate is claimed. All 32 isolated black-box probes and every prospective solution/snapshot pass original replay.
