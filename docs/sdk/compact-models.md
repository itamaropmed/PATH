# Compact allocation expressions — SDK 0.2.17

This release reduces the representation and setup cost of selected-cost models, rather than changing
business weights or substituting a weaker optimization problem. Executable catalogue coverage remains
25/76. Generalization here means a reusable exact modeling primitive and unchanged original-rule validation;
it does not certify every problem class or establish new performance wins by itself.

## Reusable selected minimum

`Model.min_selected(costs, selectors, default=None)` returns the smallest integer cost whose Boolean
selector is active. If every selector is zero it returns `default`, which defaults to the largest cost.
An explicit default must be at least every supplied cost. Integer costs can be negative. Selectors must
be Boolean variables owned by the same model, with matching nonempty lengths. Rational coefficients can
weight the returned expression, but this first operator's cost table contains integers.

```python
from pathopt import Model

m = Model("service_locations", cp_presolve=False)
active = [m.bool_var(name=f"location_{i}") for i in range(3)]
m.constraint(m.sum(active) >= 1)
m.constraint(m.sum(active) <= 2)

# Each row is one demand location's cost to the three service locations.
costs = [(8, 2, 5), (1, 9, 3), (4, 6, 2), (3, 7, 4)]
opening = [2, 4, 3]
quality_cost = m.sum(m.min_selected(row, active) for row in costs)
activation_cost = m.sum(c * x for c, x in zip(opening, active))
m.minimize(quality_cost + activation_cost)
result = m.solve(seconds=5, workers=4, generators=["cpsat_lns"])
print(result.values, result.objective)
```

This supports rectangular cost tables, shared location decisions and additional global/soft rules in
ordinary `Model` code. It can express best active supplier/service/backup choices. It does **not** create
capacity-constrained assignment decisions: such requirements need explicit assignment variables and
capacity rules. Custom generators still use the existing `SolutionProposal`/decision-block contracts.
The high-level square `FacilityLocation` adapter uses the native FLP generator when requested; the generic
operator alone does not automatically dispatch every custom model to that native kernel.

## Exact representation and backend behavior

The IR stores a cost vector, Boolean variable indices and the empty-selection default. The independent
Python evaluator computes the selected minimum directly. CP-SAT receives an exact minimum of affine
Boolean expressions. Hypergraph dependency extraction includes every selector, so global objectives and
cross-block interactions remain in the restricted-bank master. JSON and checkpoints preserve the operator;
changed costs invalidate an ordinary resume. Unsupported expressions continue to fail explicitly.

The built-in FLP model previously expanded every cost into nested additions, products and negations. It
now uses this operator, preserving the original objective on every feasible open-site set. CP-SAT IR uses
the same improved representation in comparisons. The separate assignment formulation and compact Hexaly
set formulation remain competitors; neither is replaced with an intentionally weaker baseline.

A small compiler improvement also uses exact tuple keys for variable/constant leaves, avoiding repeated
JSON serialization for those nodes. This is local compilation caching, not a persistent native solver,
an incremental CP-SAT search tree, or a whole-expression DAG rewrite.

## Public research and independently implemented ideas

The reviewed [OR-Tools presolver source](https://or-tools.github.io/docs/cpp/cp__model__presolve_8cc_source.html)
explicitly canonicalizes linear expressions and reasons about affine structure. The implementation here
is original PATH code; no vendor code is copied. The operator makes relevant structure explicit before
PATH pays for generic expression copying and compilation.

[Hexaly's published assembly-line work](https://www.hexaly.com/wp-content/uploads/2022/04/solving-the-assembly-line-balancing-problem-with-localSolver.pdf)
describes generic ordering/packing-aware initialization, destroy/repair and ejection chains. [Fred Gardi's
research account](https://www.fredgardi.com/) emphasizes diverse neighborhoods and incremental evaluation.
These motivate the next work: detect only verified structural traits, propose appropriate bounded generators,
and revalidate every proposal against the original model. This release does not claim to implement the
paper's ejection chains or reproduce Hexaly's internal solver. Proprietary internals were not inspected.

## Development observation and fresh confirmation

On the already-used development input `pmed14.in`, serialized model size falls from 30,360,787 to 657,181
bytes (about 46 times smaller). A single local, non-isolated run of each version shows model construction
falling from about 0.385 to 0.016 seconds. The previous version makes no native call in its five-second
budget; the new version makes seven and first validates the published optimum at about 2.48 seconds.
This is development evidence, not a matched multi-seed competitor speed win. The old call also overruns
its deadline during non-preemptible setup; compacting this model does not prove a universal hard deadline.

A frozen Energy1 confirmation uses two fresh, hash-selected inputs (`pmed15.in`, `pmed5.in`), five seeds,
five seconds, four workers, and rotated method order. It excludes all FLP inputs from both previous discrete
campaigns. Methods are PATH native, PATH algebraic, CP-SAT assignment, CP-SAT IR and Hexaly. Source/input
hashes and all outcomes are retained. Published optimum references are matched to the original graph with
last-edge overwrite and Floyd-Warshall and are used only in post-run analysis, never as optimizer targets.

## Completed confirmation

All **50 trials** complete without errors. Independent local replay checks every original solution,
input SHA, final objective, monotone trace and budget-cutoff reconstruction. Costs below are medians
of five seeds at five seconds with four workers; smaller is better.

| Heldout | PATH native | PATH algebraic | CP-SAT assignment | CP-SAT IR | Hexaly |
|---|---:|---:|---:|---:|---:|
| pmed15.in | **1730** | 2958 | 3124 | 2447 | 1761 |
| pmed5.in | **1355** | 1414 | 1535 | 1460 | **1355** |

* **pmed15:** qualifies for the predeclared instance-level strict-score/censored-speed gate against
  all three comparators. PATH reaches the median target 1730 in median 1.135 seconds, and every PATH
  seed reaches it before the required margin. No baseline reaches that target before the five-second
  cutoff. Their target times are censored; no exact speedup factor is asserted. The published optimum
  is 1729, attained by PATH in two of five seeds. All five PATH scores are better than their matched
  Hexaly scores. The descriptive paired-bootstrap lower score-improvement bound is 24.2 against Hexaly.
* **pmed5:** PATH and Hexaly reach the published optimum 1355 in all five seeds. Median first validated
  optimum observations are 0.319 seconds for PATH and 0.484 seconds for Hexaly. PATH beats both CP-SAT
  cutoff scores. This is a mixed comparison (strict score against CP-SAT, equal optimum against Hexaly).
  PATH is faster than Hexaly in four of five seeds, but slower in one. The descriptive paired-bootstrap
  95% lower speed-ratio bound is 0.906, below the required 1.10; the data do not establish a consistent
  equal-optimum speed win. The existing predeclared gate also requires either strict score against every
  comparator or all methods reaching the same optimum; consequently it does **not** qualify this case. Median timing alone must
  not be relabeled a predeclared joint win. A future mixed-outcome protocol must be frozen before new
  confirmation data, rather than changed retrospectively to raise the count.

Thus there is **one qualifying individual heldout and zero new catalogue gates** under the existing
requirement of two qualifying heldouts per entry. Coverage remains **25/76**, and the **30/76 target
is still unachieved**. This is not a retrospective reclassification of other historical studies.
Shared-host timing and only five seeds limit broad speed claims. Native generation actually starts
on every new heldout seed (3–4 calls on pmed15 and 10 on pmed5), unlike the starved development model.

[All trials](evidence/compact-model-trials-20261210.json), [full scorecard](evidence/compact-model-scorecard-20261210.json),
[independent replay](evidence/compact-model-replay-20261210.json), [source hashes](evidence/compact-model-source-20261210.json),
[environment](evidence/compact-model-environment-20261210.json), [reference audit](evidence/compact-model-references-20261210.json).
The reference audit is analysis-only; add its records keyed by input SHA as `reference_optima` to a
copy of the trials document to reproduce reference-aware scorecard analysis. No reference value was
supplied to any optimizer.

## Verification and next work

The full local Python suite passes 641 cases (17 licensed opt-in skips); an additional checkpoint test
is included in the final six-test selected-minimum suite, which also passes. Ruff lint and format pass.
No Rust source changes in this release; the native binary is the frozen 0.1.9 implementation from the
previous release, with its existing 42-test Rust gate. The 0.2.17 wheel imports independently of the
editable checkout and passes a compact-expression solve. Wheel SHA-256: `4b2e543d36df58b399e1c574ee43a53a3fec0e902b3247a28a437cfd627db6dd`.

Next work should preserve and infer useful structure for additional operators, add bounded persistent
search state, and improve generic repair neighborhoods with independent original-rule checks. The
compact operator does not close service deployment/tenant isolation or private BL/Reuth parity gates.

Both GitHub workflows pass for code commit `98ebd55`: **642 Python tests (17 licensed opt-in skips), 42 Rust tests (one manual profile ignored)**, lint, format, Clippy, examples and installation checks. [Push CI](https://github.com/itamaropmed/PATH/actions/runs/48512858498), [PR CI](https://github.com/itamaropmed/PATH/actions/runs/48512850280). [Timing variability audit](evidence/compact-model-timing-20261210.json). The final follow-up changes documentation/evidence only.
