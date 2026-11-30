# Competitive research and native search development

The research inputs here are public documentation, public algorithm papers and measurements through licensed
solver APIs. Timings do not reveal a proprietary solver's exact implementation. This is an independent PATH
implementation of published ideas, not recovered Hexaly source or a claim to reproduce every current internal.

## What is established versus inferred

Hexaly documents structured [set/list decisions](https://www.hexaly.com/docs/last/mathematicaloperators/collectionvariables.html)
and packing models over partitions. Blaise, Benoist and Artigues describe packing-structure detection,
destroy/repair and ejection-chain moves in [their LocalSolver paper](https://www.hexaly.com/wp-content/uploads/2022/04/solving-the-assembly-line-balancing-problem-with-localSolver.pdf).
That paper describes a historical version, not a complete specification of current Hexaly. It suggests a
concrete competitive direction: cheap, structure-aware moves rather than rebuilding a full solver model
for each local change. The claim that this helps PATH must come from PATH's own matched experiments.

For RCPSP, forward/backward justification is established separately in
[Valls, Ballestin and Quintanilla (2005)](https://doi.org/10.1016/j.ejor.2004.04.008).
PATH's new native project kernel implements serial schedule generation, justification and a randomized search
portfolio. This is not a claim that Hexaly uses the same RCPSP algorithm.

## Independent implementation

- `native/pathopt-core/src/packing.rs`: exact integer loads, item ownership/position indexing, feasible
  multi-step ejection chains, transactional rollback, conflict checks and a shared-incumbent thread portfolio.
  A normalized weight guides search; feasibility still checks every dimension and declared conflict exactly.
- `native/pathopt-core/src/project.rs`: precedence-ready scheduling, dense renewable-resource profiles,
  earliest-insertion search, forward/backward justification and diversified parallel priority search.
- Python drivers run each native executable with a deadline and cancellation checks. Results pass the
  original independent domain validator before becoming `SolutionProposal` objects.
- PATH still admits/deduplicates candidates, maintains the explicit hypergraph, optimizes the current bank
  and validates reconstructed solutions. Native generation does not bypass that architecture.
- Direct execution avoids a redundant spawned Python worker around an already isolated native executable.
  The native process receives the same total worker ceiling; the default non-native methods remain available.

The native heuristics report no optimality proof. Bank-selector proofs retain bank scope. A separately
computed analytic lower bound can establish an optimum for a particular packing/project score, but it does
not turn heuristic termination or a plateau into a global proof.

## Verification and comparison policy

Tiny exact cases, random vector/conflict packings and random project DAGs are checked by independent
validators. Tests cover rollback, malformed requests, missing coverage, cancellation, a running native timeout,
zero-duration semantics, native integration and exact global constraints after capping explicit pair rows.
Rust test/Clippy/build checks are part of SDK CI.

Benchmarks freeze source and binary hashes, reuse identical independently validated seeds, charge construction
and validation, rotate method order, keep worker ceilings equal and retain raw traces. Late observations
cannot improve at-budget scores. Misses and errors are retained. Shared-host short-budget studies are
screening evidence, not universal performance certification. Known development cases and unseen cases have
separate manifests; no losing case is removed from the final comparison.

The 18-family inventory remains explicit. These kernels improve packing and single-mode renewable RCPSP;
they do not establish scalable support for every routing, clustering, assignment, stochastic or continuous
benchmark. Extending structured representations and validated operators across those families is remaining
work. The production BL/Reuth bridge still requires its independent private-runtime parity gate.

## LocalSolver papers and observed search behavior (2026-11-30)

The supplied [Scholar profile](https://scholar.google.com/citations?user=JcNUF0kAAAAJ) is linked from
[Fred Gardi's own publication page](https://fredgardi.com/). Scholar itself rate-limited access during this
review; the author-hosted original [LocalSolver 1.x paper](https://www.fredgardi.com/downloads/LocalSolver_4OR_2010.pdf)
was available. Its useful engineering principles are feasibility-preserving structured moves and incremental
updates of affected expressions, with commit/rollback for trial moves. Its constrained-sum paths and cycles
suggest richer neighborhoods than isolated variable flips. This historical paper does not specify current
Hexaly internals.

The [2017 flow-shop study](https://doi.org/10.1016/j.cor.2016.12.021) motivates improving partial sequences during
iterated-greedy destruction/reconstruction. PATH's independent flow kernel combines this direction with
prefix/suffix insertion labels, randomized insertion descent, multiple destruction sizes and parallel search.
The [2025 invariant-propagation study](https://www.hexaly.com/wp-content/uploads/2026/01/2025-Invariant-Graph-Propagation-in-Constraint-Based-Local-Search.pdf),
by Knutar Lewander, Flener and Pearson, separately motivates measuring evaluation throughput rather than
attributing every performance difference to a search heuristic.

Implemented here: optional `pathopt-flow`, unchanged original-schedule validation, native process deadlines,
working-memory bounds and per-generator iteration diagnostics. The search retains validated warm solutions.
An integration test forces master timeouts and verifies that the SDK retains both its incumbent and an
explicitly unsolved hypergraph snapshot. Preserving a graph is not claiming that its optimization completed.

The comparison runner now records solver-returned feasibility separately from a wrapper's common seed.
`observed_incumbents` contains at most 64 best-so-far observations, including permutation changes and a
normalized Kendall distance. `trajectory.describe` reports improvements, observed stalls and target-hit times.
A target is the best observed comparison value unless independently proven; it is never silently called an
optimum. Callbacks have different sampling cadences across backends: these data describe observed incumbents,
not rejected moves, all visited states, hidden temperatures or Hexaly's full internal diversity.

Next generalization targets are reusable structure-aware operators and incremental evaluators for more exact
model classes, followed by their independent validation and held-out measurements. A catalogue entry or
extension interface alone remains insufficient to mark a template supported or competitive.

The invariant/evaluation DAG discussed in the papers is distinct from PATH's selection hypergraph: one updates
values after a move, while the other represents candidate compatibility and global selection. The current
native kernel is a specialized evaluator, not a general incremental-DAG compiler for every user expression.

The native bridge reserves response-validation time using the measured cost of validating its warm schedule.
It avoids redundant validation and repeated warm proposals; completed seed generators stop consuming future
search allowances. Diagnostics separate requests attempted, responses validated, budget timeouts and recorded
iterations. A zero recorded iteration count after validation timeouts is not evidence that no CPU search occurred.
These lifecycle changes are tested independently of any benchmark win.

Gardi's author-hosted [2013 habilitation thesis](https://fredgardi.com/downloads/HDR_Gardi.pdf), especially its
methodology and core-algorithm sections, also stresses neutral moves, diverse structured neighborhoods,
operator success rates and independent recomputation checks. The current flow kernel accepts neutral moves
and diversifies neighborhoods across workers; it does not yet implement the thesis's general automatic move
synthesis or a complete adaptive incremental-expression engine. Differential tests compare accelerated
insertion and common-order validation against separate brute/pairwise oracles, including zero-duration ties.

## Global improvement feedback and further behavior probes (2026-11-30)

The new opt-in portfolio connects validated assembled-solution improvements to bounded candidate-origin
credit. Novel candidates alone do not earn improvement credit. The existing novelty policy remains the
default pending matched, held-out evidence. See [three-stage search](three-stage-search.md).

The supplied Scholar profile returned HTTP 429 during this follow-up. Gardi's [author page](https://fredgardi.com/)
and [author-hosted synthesis](https://fredgardi.com/downloads/HDR_Gardi.pdf) were accessible. They motivate
multiple structured neighborhoods, incremental evaluation with commit/rollback and occasional larger moves
when cheaper search stalls. These are historical public research inputs, not recovered current Hexaly code.

The comparison runner now accepts explicit `PATH novelty` and `PATH feedback` methods with the same domain
model and generator list. It records the selected reward policy, attribution diagnostics, observed best-so-far
changes and independent feasibility. A separate licensed replay retains a failed license-configuration attempt
rather than counting its common seed as a Hexaly result.

After the licensed solve stops, the runner records `HxStatistics.nb_iterations` and `running_time`, following
[the official API contract](https://www.hexaly.com/docs/last/pythonapi/optimizer/hxstatistics.html). These
statistics do not expose rejected moves or establish equivalent units of work across solvers. The current
callback recorder retains improving incumbent samples, not every candidate/current solution visited internally.
Public API measurements can test hypotheses but cannot identify a proprietary implementation uniquely.
