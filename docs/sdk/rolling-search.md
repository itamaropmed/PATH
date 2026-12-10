# Rolling constraints and richer car search — SDK 0.2.18 / native 0.1.10

This batch targets a measured weakness: car sequencing trailed Hexaly in the previous five-second
comparisons, while generic model setup consumed search time. The changes preserve the original
multiplicities, option/window semantics and objective. They add reusable modeling primitives rather
than a new catalogue entry. Executable coverage remains **25/76**, separate from the **30/76** win target.

## Reusable model structure

`Model.window_excess(demands, window=q, capacity=p)` returns the sum of
`max(0, sum(demands[i:i+q]) - p)` over all contiguous full windows. There is no padding or wraparound.
Demands must compile to nonnegative integer expressions; `q` and `p` are fixed integers. Rational
business weights can multiply the returned penalty. To enforce every window as a hard capacity,
constrain this nonnegative expression to zero. This is useful for rolling workload, staffing or
inventory-consumption penalties as well as option ratios in car sequencing. It is not a general
inventory-balance or continuous-time scheduling model.

The IR stores the demand sequence once. Python independently evaluates it with rolling sums. CP-SAT
receives bounded prefix sums and exact excess terms; dependency extraction retains every contributing
decision in the hypergraph. This replaces repeated expanded copies of overlapping expressions.
Unsupported fractional/negative demand domains fail explicitly instead of changing their meaning.

`Model.global_cardinality(variables, counts)` enforces exact multiplicities for integer labels
`0..len(counts)-1`. Counts are nonnegative integers summing to the number of occurrences. Variables
must belong to the model and have bounds within that label range. Duplicate variable occurrences
are counted separately, and zero-count labels are supported. Construction is bounded to 250,000
variable/label channel cells. CP-SAT uses one-hot channels and column counts; the independent Python
validator counts the original assignments. The typed n-ary hypergraph relation retains the full rule.
Both car sequencing and social golfer now use this compact representation. Their decomposition and
original input evaluators remain unchanged.

```python
from pathopt import Model

m = Model("rolling_workload", cp_presolve=False)
# Four ordered slots, with an exact required mix of 0/1/2 workload labels.
x = [m.int_var(0, 2, name=f"slot_{i}") for i in range(4)]
m.global_cardinality(x, [1, 1, 2])
m.constraint(x[0] != x[1])
penalty = m.window_excess(x, window=2, capacity=2)
m.minimize(3 * penalty + 2 * x[0])
result = m.solve(seconds=5, workers=4, generators=["cpsat_lns"])
print(result.values, result.objective)
```

These operations work with custom generators through the existing decision-block/SolutionProposal
contract. Arbitrary global rules still require supported backend encodings. Adding these primitives
does not imply automatic native dispatch for every user model, general nonlinear support, or certified
performance on an unimplemented template.

## Exact native neighborhood machinery

For binary options, increasing a window load by one changes its excess by one exactly when the old
load is at least its capacity; decreasing it by one reduces excess exactly when it was above capacity.
Two threshold bitsets per option encode these facts. A swap affects windows containing just one
endpoint; their overlap cancels. Popcount range queries replace repeated per-window penalty scans.
Accepted moves update the exact loads and both threshold sets. State initialization is linear in
positions times options, rather than rescanning the contents of every overlapping window.

Swaps alone can stall. The native search now periodically samples relocation moves on plateaus:
remove one car and insert it at another position, shifting the intervening ordered segment. An exact
move delta uses telescoping changes to each affected window; accepted relocations rebuild the caches.
These complement the existing randomized acceptance, reversal/three-position diversification and
restarts. Relocation sampling is a bounded heuristic; it does not prove global optimality or implement
LP dual pricing. Worker allowance, deadlines and candidate admission contracts are unchanged.

Native output still has `proof_scope="none"`. Rust recomputes the final original score; Python then
independently rechecks feasibility, multiplicities, objective and non-regression from the supplied
warm solution before admission. No Hexaly runtime participates in PATH generation or selection.
Search state is still rebuilt per native slice; persistent worker state remains future work.

## Development evidence and frozen confirmation

On the exposed `pb_300_05.in` development case, one local non-isolated five-second run of each SDK
version changes model representation from 1,505,947 to 182,252 bytes, setup from about 0.015 to 0.003
seconds, first validated native improvement from about 0.691 to 0.281 seconds, and final cost from
81 to 79. Native calls rise from 6 to 10. This single-run observation is not a competitive win.

A separate three-seed/500ms native-only development comparison shows why both algorithmic changes
were retained: threshold bitsets alone improve throughput but do not consistently improve score;
adding relocations lowers all six matched development scores against the old kernel. These cases
were already exposed, and none is a new confirmation holdout. Mixed move types make raw move counts
an imperfect comparison of useful work. Results are not selected from the fresh confirmation.

The frozen Energy1 study selects `carseq_300_8_20_78.in` and `pb_300_09.in` by a deterministic input-hash
order, excluding every car input used in both previous discrete campaigns. All methods receive five
seconds, four workers, five seeds and the same feasible seed; order rotates. PATH native, PATH
algebraic, CP-SAT and Hexaly all receive the improved exact model. Source/data/native hashes are retained.
Shared-host timing limits transfer to other hardware. Win accounting remains the existing predeclared
five-seed/two-heldout catalogue gate; it is not adjusted after outcomes are visible.

## Phase-one outcome and the second frozen phase

All 40 phase-one trials finish without errors and pass local independent original-input replay,
SHA verification, final objective agreement, monotone trace and budget-cutoff checks. Median original
costs at five seconds (smaller is better):

| Phase-one heldout | PATH native | PATH algebraic | CP-SAT IR (then named CP-SAT) | Hexaly |
|---|---:|---:|---:|---:|
| carseq_300_8_20_78.in | 43 | 1084 | 1201 | **41** |
| pb_300_09.in | 45 | 845 | 974 | **34** |

There are **zero new qualifying catalogue gates** in this phase. The gap to Hexaly is small on the
first case but substantial on the second; the changes do not establish superiority. These outcomes
are retained, not replaced by a better-looking subset. The native kernel helps much more than
algebraic search, but that observation alone does not prove a quality contribution from recombination
in the bank master. [Trials](evidence/rolling-car-phase1-trials-20261210.json),
[scorecard](evidence/rolling-car-phase1-scorecard-20261210.json),
[replay](evidence/rolling-car-phase1-replay-20261210.json),
[frozen source](evidence/rolling-car-phase1-source-20261210.json).

The phase-one traces motivate a generic budget-allocation change. `native_slice_s=None` is now the
default: the first native call remains capped at 150 ms for a quick validated observation, while
later calls use up to 65% of their supplied generation-child budget, capped at one second. The rest
remains available for exchange, validation and admission; the engine still reserves master time.
An explicit positive `native_slice_s` retains a fixed cap. This changes search effort, not business
weights, constraints or the original solve deadline. Checkpoints bind adaptive/fixed policy and
reject missing policy fields or incompatible caps. This does not preserve a native search tree or
worker state between calls.

A stronger direct CP-SAT car comparator is also included. It has one-hot position/class decisions,
exact row/column counts, direct sliding-window overload variables and a linear objective. Presolve
is enabled for this formulation; the prior algebraic CP-SAT IR remains a separate comparator with
the documented OR-Tools 9.15 presolve workaround. Feasible slack overload values are projected to
the same sequence's independently recomputed true cost; a global claim requires matching the final
full-model objective bound. Tiny exhaustive original-domain oracles verify the new formulation.

Before looking at any new outcomes, phase two freezes these changes and selects **pb_300_10.in** and
**carseq_300_8_20_45.in** from the remaining hash-ordered inputs. Phase-one cases are now development
inputs and cannot count as unseen confirmation again. Phase two uses five seeds and five methods:
PATH native, PATH algebraic, CP-SAT one-hot, CP-SAT IR and Hexaly. Each method appears once in each
order position across the five seeds. A qualifying case must beat both CP-SAT formulations and Hexaly.
The earlier phase and its losses remain separately attributable to its source hashes and fixed slices.

## Completed phase-two result

All 50 phase-two trials finish without errors. Independent local replay checks every original
solution, input SHA, objective, monotone trace and budget-cutoff reconstruction. All 107 frozen
source/package file hashes match the final release source. Five-seed median original costs:

| Phase-two heldout | PATH native | PATH algebraic | CP-SAT one-hot | CP-SAT IR | Hexaly |
|---|---:|---:|---:|---:|---:|
| pb_300_10.in | 49 | 858 | 118 | 985 | **40** |
| carseq_300_8_20_45.in | 27 | 1074 | 138 | 1178 | **25** |

PATH beats both CP-SAT formulations on these inputs, but still trails Hexaly. The new direct CP-SAT
formulation substantially improves that comparator and is retained; it is not discarded to make PATH
look stronger. **Neither case qualifies for the joint win gate. No new catalogue win is established
by either phase.** Coverage stays **25/76** and the **30/76 target remains open**.

Phase one and phase two use different inputs and configurations. Their medians must not be treated
as a paired estimate of the adaptive-slicing effect. The change is supported by its bounded-budget
contract, unit checks and development observations, not by a claim of matched improvement between
these two confirmation tables. The two-point median gap on one case and nine-point gap on the other
remain concrete algorithmic targets. Persistent native worker state, richer chained repair and master
feedback need separate implementation and fresh confirmation, not post-hoc seed/configuration selection.

On already-exposed cross-family development inputs, one five-second seed per version retains final
cost 1729 on pmed15 and cost 1 on h_8_4_8 for both 0.2.17 and 0.2.18. Those are compatibility/development
observations, not new heldouts, generalization certification, or robust speed estimates.

[Phase-two trials](evidence/rolling-car-phase2-trials-20261210.json),
[full scorecard](evidence/rolling-car-phase2-scorecard-20261210.json),
[original replay](evidence/rolling-car-phase2-replay-20261210.json),
[source hashes](evidence/rolling-car-phase2-source-20261210.json),
[environment](evidence/rolling-car-phase2-environment-20261210.json),
[cross-family before](evidence/rolling-cross-family-before-20261210.json),
[cross-family after](evidence/rolling-cross-family-after-20261210.json).

The combined batch retains **90 trials**, all replayed successfully, including every loss. Raw public
input files remain outside Git, consistent with the repository data policy. No private BL/Reuth patient
data, vendor source, license contents or production repository changes are included.

## Release verification

The final 0.2.18 wheel imports independently of the editable checkout and passes both a rolling/count
model solve and a native car solve. SHA-256: `b2761ccb9ab10f170b70d9dc77136f4ea2e5afdafce45d6755fbb238dd822188`.
Code commit `fb67539` passes both GitHub workflows: **666 Python tests (17 licensed opt-in skips),
45 Rust tests (one manual profile ignored)**, Ruff lint/format, Rustfmt, Clippy, examples and wheel
installation. [Push CI](https://github.com/itamaropmed/PATH/actions/runs/48539035518),
[PR CI](https://github.com/itamaropmed/PATH/actions/runs/48539047053). The final follow-up changes only
reporting/evidence; all final-phase frozen source/package hashes match the tested implementation.
