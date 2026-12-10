# SDK validation — 2026-11-26

Environment: CPython 3.14.9, OR-Tools 9.15.6755, SDK 0.2.0.

- `pytest tests/sdk -q`: **111 passed**.
- Ruff undefined/unused-name checks: passed.
- Ruff format check: passed.
- Dependency lock validation: passed.
- Wheel and source distribution build: passed.
- Independent environment: installed the wheel, solved a knapsack instance (objective 7), loaded the packaged
  76-entry catalogue and instantiated the 16-builder registry successfully.
- Source distribution excludes research directories; wheel contains the packaged catalogue.
- Research files under `bl`, `reuth`, `benchmarks_psplib_mmlib`, `benchmarks_vrptw` and `gui`: unchanged from origin/main.

Tests cover exhaustive small-model comparisons, gain/penalty and lexical objectives, true global interactions,
conditional group capacities, soft violations, all search methods, spawned custom-generator success and timeout,
custom selectors, encoding mismatch detection, plugin versions, checkpoint resume/replan, schema migrations,
profile compatibility and holdout replay, bounded traces, template capability errors and both native bridge
partition scopes. Numerical/simulation references also run without a CP-SAT expression for the black-box function.

Synthetic native bridge tests are not live Greatmix parity. See STATUS.md for that outstanding gate. Catalogue
coverage is 14 linked reference entries and 62 planned blueprints; the runnable registry has 16 builder ids,
including generic assignment, covering and scheduling examples not listed as separate linked references.

## 0.1.1 regression evidence

Added 20 regression cases. Fifteen new cases reproduced failures before the fixes; all now pass. They exercise
snapshot callback mutation, generator/selector aliases, nonfinite/empty ranks, rank dimension drift, mutating
admission callbacks, protected coverage, foreign-bank selections, changed-search replanning and lexicographic
adapter ranks. Additional cases check retained callback aliases, eviction rollback, reconstruction isolation,
solution-validator mutation and old-version profile rejection.

All three documented examples and `pathopt templates --implemented` pass. `uv build --offline` builds the wheel
and source archive. `uv lock --check --offline` validates the unchanged dependency resolution at version 0.1.1.

## 0.2.0 onboarding and search evidence

- Synthetic clients with different column conventions share a canonical contract; day/week grouping is explicit.
- Missing/unknown fields, duplicate IDs, bad references, fractional integers and mapping/policy/decomposition
  profile drift fail clearly. Function-based generators/adapters and changed-input replanning run end to end.
- Tabu, random restart, adaptive portfolios and SCIP generation solve the tiny synthetic objective and resume
  from checkpoints. Portfolio allocation tries its children and bounds its novelty history.
- All six applicable generators cover missing partitions before adding alternatives in the coverage regression.
- SCIP MILP selection matches exhaustive evaluation on 12 discrete template families, lexical objectives,
  non-additive pair penalties and shared group-leader capacity. Missing/wrong custom MILP encodings fail clearly.
- Four runnable examples, CLI, dependency lock, Ruff checks and distribution builds pass locally.
- Three upstream SWIG import deprecation warnings are present; no test failures.

No fast-convergence claim on real BL/Reuth data, native HiGHS validation, learned GNN baseline or production
parity is established by these synthetic tests. Timed callback hooks remain cooperative as documented.


## Explicit hypergraph and asynchronous selection evidence (2026-11-29)

Tiny weighted/capacity hypergraphs match independent exhaustive subset enumeration. Tests distinguish
multiway capacity from pairwise exclusion, preserve non-additive objectives, reject unresolved symbolic
terms, and verify transactional graph revisions and owned snapshots. Asynchronous tests demonstrate real
master/generator overlap, bounded worker allocation, stale-bank solution reinsertion and forged-node rejection.
Packing tests independently enumerate tiny scalar/vector/conflict cases and verify the native full-space
formulation and complete pattern-bank master. Deadline/initializer and iterator-validation cases are covered.
The three optional packing Hexaly tests were separately executed on Energy1 and passed.

Benchmark summaries now use only observations within the specified wall-clock budget. A late final score or
late proof remains in raw artifacts but cannot improve at-budget comparisons. Target misses, missing initial
solutions and failed trials are retained separately. These reporting boundaries have dedicated regression tests.
Shared-host development runs remain screening evidence, not universal solver superiority or production parity.


## Native structured-search evidence (2026-11-29)

The full local suite passes 227 Python tests (seven licensed checks opt-in), plus 13 Rust tests. Rust format,
Clippy with warnings denied, release builds, dependency locking and Python wheel/source builds pass. Native
outputs are checked by independent packing/event-sweep schedule validators. Tests cover malformed coverage,
running process deadlines, rollback, numeric/memory limits, zero-duration activities, exact global precedence
fallback and both CP-SAT packing encodings. See competitive-research.md for source/measurement scope.

## 2026-11-30 — 0.2.1 execution isolation

- Full local Python suite: **283 passed, 16 skipped** (licensed tests require explicit opt-in).
- Seven new regression tests cover concurrent solves, independent budgets, legacy adapter copying,
  uncopyable state diagnostics, clone contracts, registration snapshots and factory validation.
- Existing synthetic BL/Reuth parity tests additionally verify the registered runtime prototype retains
  no run model, candidate cache or active budget. This is not live private-environment parity evidence.
- CI-configured Ruff undefined-name checks and formatting pass across source, tests and examples.
- The concurrent built-in/custom-generator example passes and is included in CI.
- The declared isolated Hatchling build produces `pathopt_sdk-0.2.1-py3-none-any.whl`; importing that wheel
  directly in isolated Python mode and solving the synthetic knapsack gives objective 9.
- No native Rust implementation or benchmark scores changed in this increment. No new server campaign,
  production deployment or patient-data run was started.

## 2026-11-30 — 0.2.2 global improvement feedback

The opt-in incumbent-credit policy has regressions for novelty versus useful contributions, ties and
worsening results, lexicographic priorities and numerical tolerance, split credit, bounded attribution,
checkpoint restore/policy mismatch, real engine feedback, non-additive objectives, asynchronous selection
and preservation of validated incumbents when an observer fails. The novelty default remains unchanged.

The controlled 30-turn example obtains objective 15 with 75 candidates under novelty and objective 26 with
42 candidates under incumbent credit. Generator allocations are 15/15 versus 4/26. This is a synthetic
mechanism check with equal generator turns, not equal CPU work or a Hexaly/CP-SAT performance claim.
No real benchmark score has been replaced by this example.

Restricted-bank solve reuse has regressions for unchanged proven banks (one selection solve), growing banks
(reoptimization on every new bank) and unproven results (no proof caching). Candidate-ID checks avoid copying
payloads. The bounded server probe completed 16 exploratory trials plus four corrected licensed Hexaly replay
trials; the original four license-configuration errors are retained outside Git. These loaded-host, two-seed
observations are not promoted into the main benchmark scorecard or a certified speedup claim.

## 2026-12-01 — 0.2.3 native flow workspace

- Python regression suite: **300 passed, 16 skipped** (licensed tests require explicit local opt-in).
- Rust suite: **19 passed, 1 ignored**. The ignored test is an explicit manual release-mode timing profile,
  not a skipped correctness gate. Rust formatting, Clippy and release build pass.
- New tests compare reused insertion labels across shrinking/growing problem shapes with every direct insertion
  position and compare complete descent moves with a naive reference using the same random seed.
- The isolated workspace profile and a five-seed, alternating-order native-only throughput study are retained
  in the dated workspace artifacts. Median iterations increased from 100 to 118 at a 600ms search budget on
  the predeclared synthetic 200x20 case; median objective tied. This is not an end-to-end SDK speedup claim.
- Two public instances were selected before tuning (`tai50_10`, `tai100_10`) for previous/new native PATH,
  CP-SAT and licensed Hexaly comparisons. A faulty external study wrapper lacked a spawn main guard; its
  process tree was stopped and the attempt preserved/excluded. A guarded exact-instance multiprocessing
  smoke test passed before the corrected campaign started. This wrapper error does not count as a solver win.
- No Greatmix source, production service or patient-data input was modified or benchmarked.

## 2026-12-01 — 0.2.4 cross-domain bounds

- Full Python SDK suite: **308 passed, 16 skipped**. Skips require explicit licensed Hexaly opt-in.
- Native Rust suite: **22 passed, 1 ignored** (manual timing profile). Formatting, Clippy and release build pass.
- Seven tiny domain builders match the independent exhaustive selector; public result diagnostics are tested.
- Resource minimum reachability, unavoidable resource overload and u64 overflow envelopes have native regressions.
- Existing 50 seeded random banks retain exact agreement with exhaustive enumeration for capacity, coverage,
  conflicts and lexicographic objectives.
- A public 12-family screening campaign completed all 36 initial trials. One CP-SAT scalar-packing model is
  explicitly unsupported at that size; its common seed is not a competing CP-SAT result. Two further seeds completed the full **108-trial** campaign
  using identical frozen configurations. Timing comparisons use only validated trace observations by the cutoff,
  retain initial-seed-only outcomes, and record overhead/host load. See [screening protocol](cross-family-screen.md).
- No all-template certification, universal superiority or live private-data parity is established.

## 2026-12-01 — 0.2.5 stagnation recovery

- Full Python suite in GitHub CI: **325 passed, 17 skipped** (licensed opt-in tests). Rust unchanged at native 0.1.2.
- A disconnected-neighborhood test demonstrates that feasible tabu restart can find an otherwise unreachable
  improvement and retains the prior best across later worsening restarts.
- Scheduling tests cover increasing neighborhood size, full release, shrinking after improvement, exact
  checkpoint continuation, policy mismatch and independently validated improvement from a feasible schedule.
- Invalid restart/patience settings fail clearly. Convergence metrics test step integration, maximization,
  negative scores, worsening/late observations, unavailable targets and initial target attainment.
- Full campaign evidence and observed regressions remain separate from correctness tests. No universal
  convergence guarantee or recovered proprietary implementation is claimed.

The additional joint-time repair regression passes independently, including checkpoint mismatch detection
for changed time-fixing policy. The structured licensed comparison's capability guards pass locally and its
tiny independently known optimum passes in the authorized licensed Energy1 runtime.

The final 0.2.5 commit passed both GitHub CI runs, including native checks, installation, all Python tests,
end-to-end examples and wheel build. [Convergence evidence](convergence-study.md) retains experimental
regressions, original versus structured Hexaly encodings and serial replay provenance.

## 2026-12-01 — 0.2.6 catalogue execution and Max-Cut

The full local suite before the campaign-continuation regression reports **330 passed, 17 skipped**;
the additional continuation regression passes separately. Native tests report **24 passed, 1 ignored**.
Max-Cut tests validate incremental gains against full recomputation for every state of a signed multigraph,
check integer envelopes and zero-budget retention, bound tiny heuristic results by exhaustive optima and
validate the end-to-end SDK result. A three-backend licensed tiny optimum gate passes on Energy1.
The catalogue planner retains all 76 entries and cannot label incomplete, mismatched or failed comparisons
as wins. Malformed data is recorded without aborting later campaign cases.

The final local suite reports **333 passed, 17 skipped**. All 22 selected inputs across the 12 runnable
catalogue entries parse after the explicit-family dispatch fix. All 27 original Max-Cut comparisons and nine
separate first-batch timing ablations completed without reported solver errors. Native delta/zero-budget tests,
Clippy, formatting, distribution builds and the runnable graph example pass.

## 2026-12-01 — SDK 0.2.7 / native 0.1.4

Integrated Claude routing/service history through `4205c33`, then hardened routing validation, proof scope, input readers and job isolation. Full local suite: **358 passed, 17 skipped** (licensed solver tests require explicit opt-in). Rust: **27 passed, one ignored**, Clippy with warnings denied, rustfmt, Python undefined/unused-name checks and format checks passed. Dependency lock check and wheel/source-distribution build passed offline. The broad optional Ruff style rules are not this repository's CI gate; its configured `--select F` gate passed.

Routing tests cover fractional IDs, source buffer ownership, priced-subset proof scope, callback mutation, raw Solomon, ATSP sentinels and indexed rows. Service tests include actual POSIX native-descendant termination on cancellation and worker crash, slot release, owned incumbent snapshots and unsupported settings. The [dated extension report](claude-extension.md) retains the complete six-trial energy1 kernel screen, including its losing seed; it does not establish vendor superiority.


## 0.2.9 native knapsack / four-family service (2026-12-07)

33 Rust tests passed (one optional manual profile ignored). The full local Python suite passed
432 tests with 17 licensed opt-in tests skipped; two subsequently added RCPSP bound/setup tests
also passed in the affected 51-test suite. Cargo formatting/Clippy, Python F lint/format, the native
knapsack example and wheel build passed. The wheel includes the new domain module.

The [knapsack confirmation](knapsack-study-20261207.md) records 96 fresh matched trials plus
96 discovery trials, public data/source hashes and independent replay of all final selections.
No private production data or vendor implementation/license contents were committed.

GitHub CI for implementation `be19fa5` subsequently passed the complete suite: **434 Python
passed, 17 licensed skips; 33 Rust passed, one manual profile ignored**, plus formatting, Clippy,
all runnable CI examples (including knapsack), wheel creation and template listing.
[Verified run](https://github.com/itamaropmed/PATH/actions/runs/47802139318).


## 0.2.10 optional job-shop blocks and five-family service

Local complete suite: **440 Python passed, 17 licensed opt-in skips; 36 Rust passed,
one manual profile ignored**. Targeted HTTP/native integration: 34 passed. New Rust tests
compare reused DAG scores and reversible insertions with an independent original-graph oracle;
HTTP tests check both strict JSON and Taillard input, original solution reconstruction, bound
attainment, unknown strategies and refusal of flexible variants. Formatting/F lint/Clippy pass.
The full matched 90-trial performance study is separate and does not gate this optional policy
into a default. See [job-shop policy and study scope](jobshop-search.md).

GitHub CI for job-shop/service implementation `4b4fc3c` passed all integration steps:
[verified run](https://github.com/itamaropmed/PATH/actions/runs/47805872189), including
440 Python tests (17 licensed skips), 36 Rust tests (one manual profile ignored), examples,
lint/format/Clippy, wheel build and template listing.


## 0.2.11 normal stopping and original scheduling certificates

The full local suite passed 453 tests with 17 licensed opt-in skips before two additional target
checks; the final targeted early-stop/async/project suite passed 46 tests. Rust remains unchanged
at 0.1.7 with 36 passing tests and one optional manual profile ignored. Python F lint/format and
Cargo formatting checks passed.

The completed [native block study](jobshop-search.md) contains 90 whole-SDK trials and the
[normal/certified stopping follow-up](early-stopping.md) contains 54. All 144 final schedules
were independently replayed against original public inputs, capacities, precedence and makespan,
with complete input/source hashes and no recorded trial errors. CP-SAT losses, late observations,
control policies and the failed launcher before the first baseline score are retained separately.

Release implementation `d302016` passed [GitHub CI](https://github.com/itamaropmed/PATH/actions/runs/47811573369):
**457 Python passed, 17 licensed opt-in skips; 36 Rust passed, one manual profile ignored**,
plus all examples, lint/format/Clippy, wheel build and template listing. The failed first CI's
timing-dependent ownership fixture and the subsequently fixed expired-slice handoff are documented
in the [release-confirmation report](early-stopping.md); no failing run was silently relabelled.
The final 54-trial confirmation independently replays every original schedule and matches six critical
release-source hashes. Together with the earlier 90+54 studies, 198 final schedules were replayed.


## 0.2.12 cooperative job-shop search and budget reuse

A run-owned complete-model CP source can certify original fixed-machine makespan optima beyond
the analytic bound. The normal PATH bank/master and independent reconstruction/validation remain
in the loop. Checkpoint restores never restore proof authority; unsupported variants and extra
rules fail. User-configurable checkpoint durations and same-tick reuse of a quick seed's unused
generation allowance reduce repeated full-model restarts. CP-SAT is an explicit backend, not a
claimed native-only improvement.

[Job-shop report](jobshop-cooperative.md) and [108-trial evidence](evidence/jobshop-cooperative-20261208.json)
retain all six public development cases, three seeds, twelve-second/four-worker limits, source/input
hashes, traces, independent final schedule checks and the CP-only ablation. All 108 schedules passed
replay; no corrected-phase errors occurred. The license configuration failure and its 22 partial
records remain separately retained on Energy1; they are not wins.

Rust boundary swaps and the compact mandatory-interval CP encoding remain opt-in because their
separate local pilots have mixed results. Tiny exhaustive machine-order tests cross-check general
and compact models with and without incumbents, feasibility/infeasibility and original objectives.
The local full suite passed **486 Python tests, 17 licensed opt-in skips; 36 Rust tests, one manual
profile ignored**. The subsequently added policy/configuration/service tests passed in a focused
**54-test** run. Ruff, rustfmt, Clippy, the runnable cooperative example and wheel construction passed.
The final CI run and frozen-source timing confirmation are recorded separately when complete.


The [54-trial final-source confirmation](evidence/jobshop-cooperative-release-20261208.json) completed
with exact release-critical source hashes, no recorded errors and 54 independent original-input
schedule replays. PATH CP-only and CP-SAT both certified all eighteen optima. Quality outcomes
repeat; ft20 timing reverses and near ties are explicitly retained. Combined corrected phases
contain 162 replayed final schedules, not 162 distinct instances or pooled statistical trials.


Release commit `bf4cbcb` passed both push and pull-request CI runs. The complete final suite
passed **490 Python tests (17 licensed opt-in skips), 36 Rust tests (one manual profile ignored)**,
Ruff, rustfmt, Clippy, all configured runnable examples (including the new cooperative example),
and installation/wheel checks. [Push CI](https://github.com/itamaropmed/PATH/actions/runs/47990082299),
[PR CI](https://github.com/itamaropmed/PATH/actions/runs/47990077053). No production or native
search code changed after that gate; subsequent commits record evidence and validation only.


## 0.2.13 portfolio lifecycle and local journal recovery

Deterministic clocks check active-turn versus suspended-consumer time, charged worker allowances, first
phase improvement magnitude, exploration/cost selection, early-close/failure cleanup and already-produced
slice-expiry handling. Corrupt/mismatched portfolio checkpoints are rejected; pre-first-turn and repeated
restores, owned pending state and legacy modes are covered.

The [45-trial allocation ablation](evidence/portfolio-effort-20261208.json) retains all scores, timings,
traces, source/data hashes and independent final original-input schedule replays. No recorded errors;
rate allocation wins/ties/loses one case each versus unit credit and remains opt-in. This is not a
new native-only result, a speed win, a held-out evaluation or an all-family claim.

Journal tests cover exclusive live ownership, private new-file permissions, abrupt owner exit, completed
HTTP recovery, interrupted jobs, checksum/schema corruption, unrelated databases, write failure, no-solution
responses, failed-bind cleanup and malformed HTTP lengths. Original input text/server tokens are not
persisted. Restored results carry their original SDK provenance and explicit no-revalidation metadata.
The earlier complete suite passed 514 Python tests (17 licensed skips); final additional tests and CI
results are recorded after the release gate completes.


A numeric-hardening CI run retained a failure in the existing stale-master reinsertion test:
[failed run](https://github.com/itamaropmed/PATH/actions/runs/47999959587). Its test generator permanently
left the waiting stage after slice expiry, and the test depended on two process startups completing
inside that slice. The protocol fixture now resumes that waiting stage across slices and runs the
engine-owned copied selector snapshot in the existing executor thread. All original objective, full
validation and actual-eviction/reinsertion assertions remain. Real spawned-process overlap, isolation
and cleanup are covered separately. No solver code or benchmark scores were changed by this test fix.
The original failure is not reclassified as a passing result.


Final release-validation commit `6f07996` passed both workflows: **524 Python tests (17 licensed
opt-in skips), 36 Rust tests (one manual profile ignored)**, lint/format/Clippy, every configured
example including durable HTTP recovery and effort allocation, and clean installation/wheel checks.
[Push CI](https://github.com/itamaropmed/PATH/actions/runs/48001033541),
[PR CI](https://github.com/itamaropmed/PATH/actions/runs/48001023822). The failed intermediate
run remains linked above. All 45 allocation-study final schedules passed original-input replay.

A local Python 3.14 wheel was built from the final production source and loaded independently of
the editable checkout. Its new portfolio/checkpoint and journal APIs passed smoke checks. Wheel
SHA-256: `b9e63310a36e53d6ac3b7faf5e5cc171d53af81d1bb54e300deb277d07674858`.
Native executables remain separately built optional backends. No production deployment, private
BL/Reuth parity, general dual pricing or all-76 superiority is established by this release.


## 0.2.14 BPPC/CBPP public adapters

[Coverage report](packing-variants.md) records 18/76 executable comparison entries, 160 successfully
parsed public files, exhaustive original-rule equivalence with both CP-SAT encodings, twenty tiny
matching oracles, 150 independent max-flow checks and 150 complete SDK global optimum returns.
The matched 48-trial Energy1 screen has no recorded errors; every final packing passed original-input
replay. It retains a CP-SAT loss, one strict joint median quality win, and two already-optimal-seed
colored ties. Return-time differences are not relabelled as discovery-speed wins.

Final source commit `9c74fb9` passed both workflows: **570 Python tests (17 licensed opt-in skips),
36 Rust tests (one manual profile ignored)**, plus the configured lint, format, installation and example
checks. [Push CI](https://github.com/itamaropmed/PATH/actions/runs/48005643976),
[PR CI](https://github.com/itamaropmed/PATH/actions/runs/48005634386).
Native Rust search source is unchanged from 0.1.8.

An intermediate fixture still expected singleton colors to consume capacity dimensions after the
redundant-color presolve removed them. The corrected limit fixture repeats each color and checks the
same two-million-cell guard. The initial failed test is not counted as a successful release gate.

The final Python 3.14 wheel was built locally, imported directly from its archive independently of
the editable checkout, and used to solve and independently validate a two-color packing with global
proof scope. Both default public-adapter examples passed. Wheel SHA-256:
`3fb3cbd56c8eddc98b8efe548a2f0094969ea05cc9d205a44095c72fb7e202e7`.
This validates the standalone package; it does not establish production BL/Reuth parity or all-76 wins.


## 0.2.15 seven discrete public-data adapters

Before the final checkpoint/asynchronous additions, the full local suite passed **601 Python tests**,
with 17 licensed opt-in skips; lint and format
checks pass. Exhaustive domain oracles and original-rule validation cover all seven additions,
including exact lookup compilation, cross-block hypergraph dependencies and neutral retention.
All 318 public input files parse; fourteen preselected public models compile and agree on seed
feasibility and objective. The initial full suite retained one stale 18-runner count assertion;
it was updated to the implemented 25-runner count, and the complete suite then passed.

The Python 3.14 wheel imports directly from its archive independently of the editable checkout,
and a validated social-golfer solve reaches zero objective with a valid original lower-bound
certificate. Wheel SHA-256:
`9a1d9387d49ca11b4cdfc71ac421d065213c4d8e561ff9c2bc9a1d69cfed5a8c`.
Native Rust source is unchanged. The matched server screen and CI gate are reported separately
in [the seven-family report](discrete-coverage.md); coverage does not imply 25 performance wins.


Final source commit `3263968` passes both GitHub workflows: **603 Python tests (17 licensed opt-in
skips), 36 Rust tests (one manual profile ignored)**, lint/format/Clippy, configured examples and
installation/wheel checks. [Push CI](https://github.com/itamaropmed/PATH/actions/runs/48087327777),
[PR CI](https://github.com/itamaropmed/PATH/actions/runs/48087311840). Additional tests exercise
lookup checkpoint/resume, incompatible backend-policy rejection and actual asynchronous selection.

All **126 final comparison trials** complete without errors; every final solution passes local
original-input replay with matching input hashes. Fourteen selected cases yield nine joint quality
ties and zero strict joint quality wins. Failed preliminary trials remain in the provenance record.
The final screen explicitly disables CP-SAT presolve for both CP methods after observed OR-Tools
9.15 inconsistencies; independent objective checks remain mandatory.
[Full comparison evidence](evidence/discrete-screen-20261208.json).


## 0.2.16 native discrete confirmation

636 Python tests pass (17 licensed opt-in skips), with 42 Rust tests passing and one manual profile ignored. All 195 completed server trials pass local original-input replay, SHA verification, objective agreement and cutoff-trace checks. Six heldout inputs across three existing catalogue entries do not establish any new joint performance gate; two social heldouts pass strict score gates. See [full evidence and frozen-source qualifications](native-discrete-search.md).


## 0.2.17 compact models

The full local suite passes 641 tests with 17 licensed skips, followed by six passing focused tests including one added checkpoint-compatibility case. All 50 fresh server trials pass independent original-input replay, SHA matching and cutoff-trace verification. The separately imported wheel passes a selected-cost solve. Rust is unchanged. See [results, scope and verification](compact-models.md).

Final code commit `98ebd55` passes both GitHub workflows: **642 Python tests, 17 licensed opt-in skips; 42 Rust tests, one manual profile ignored**, plus lint, formatting, Clippy, examples and wheel installation. [Push CI](https://github.com/itamaropmed/PATH/actions/runs/48512858498), [PR CI](https://github.com/itamaropmed/PATH/actions/runs/48512850280). The pmed5 median timing advantage does not pass the paired speed-confidence gate; all per-seed times and that uncertainty are retained in the report.


## 0.2.18 rolling and cardinality validation

The local full suite passes 663 cases (17 licensed opt-in skips), followed by 41 passing targeted tests including three new direct-CP exhaustive-oracle cases. The final Rust kernel passes 45 tests, with one manual profile ignored, including repeated swaps/relocations, threshold updates and machine-word boundaries. All 40 phase-one trial solutions pass independent original-domain replay and cutoff checks. The phase-two confirmation, final complete CI suite and rebuilt wheel are reported in [the rolling-search report](rolling-search.md).

Final code commit `fb67539` passes both GitHub workflows: **666 Python tests (17 licensed skips), 45 Rust tests (one manual profile ignored)**, formatting, lint, Clippy, examples and wheel installation. All **90** comparison trials across the two frozen phases pass independent original-input replay; no new joint catalogue win is established. [Push CI](https://github.com/itamaropmed/PATH/actions/runs/48539035518), [PR CI](https://github.com/itamaropmed/PATH/actions/runs/48539047053). Final reporting and all per-phase source qualifications are in [the full report](rolling-search.md).


## 0.2.19 independent generation and behavioral experiments

Final code commit `3dc9fda` passes both GitHub workflows: **684 Python tests (17 licensed opt-in skips), 48 Rust tests (one manual profile ignored)**, lint, format, Clippy, examples and installation. Additional tests cover native protocol-2 state binding/ownership/corruption, checkpoint resume, CPU-allowance changes, explicit cancellation, literal window-score oracles, generic cycle moves under other hard constraints and a Hexaly-import blocker. All 32 isolated black-box final/snapshot observations and all 60 prospective PATH/comparator solutions pass independent original-input replay. Mixed development and held-out continuation outcomes keep that mechanism opt-in. No new catalogue gate is claimed. [Full evidence and limits](search-mechanisms.md). [Push CI](https://github.com/itamaropmed/PATH/actions/runs/48546202061), [PR CI](https://github.com/itamaropmed/PATH/actions/runs/48546214373).
