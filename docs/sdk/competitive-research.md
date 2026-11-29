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
