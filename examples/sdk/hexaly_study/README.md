# Public-instance PATH / CP-SAT / SCIP pilot

This directory contains original formulations and validators for the data linked by these Hexaly templates:

- [Advertising campaign](https://www.hexaly.com/templates/advertising-campaign-problem)
- [Aircraft landing](https://www.hexaly.com/templates/aircraft-landing-problem-2)
- [Batch scheduling](https://www.hexaly.com/templates/batch-scheduling-problem)

Only the public instance files were extracted from the linked ZIP downloads. No Hexaly optimizer was used and no
Hexaly template implementation code was copied into these models. Downloaded instances and run outputs stay outside
the repository. The checked-in tests use synthetic inputs only. This is an initial implementation comparison,
not a performance claim about every formulation or a comparison with Hexaly itself.

## Reproduce

From the repository root, with the SDK environment activated:

```bash
python -m examples.sdk.hexaly_study.run \
  --data-dir /absolute/path/to/data \
  --output /absolute/path/to/results \
  --seconds 5 --seeds 3
```

Expected input layout: `advertising_campaign/*.txt`, `aircraft_landing/*.txt`, `batch_scheduling/*.nfb`.
The template downloads contain 3, 13 and 1 instances respectively. The batch file `5_2-000.nfb` actually contains
10 tasks and 2 resources; dimensions are taken from its contents. Batch columns are interpreted as task type,
resource, duration, successor count and successor IDs. Grouped tasks must have equal duration as well as equal
resource and type. The narrative bullet ordering on the source page is ambiguous; the file format used by its
published reader resolves that ordering.

## Compared methods

**CP-SAT:** a standalone full-space model. Aircraft have integer landing times, all pairwise directed separations,
landing windows and exact scaled earliness/tardiness costs. Appearance and freeze times are ignored for the static
problem, as specified by the source. Batch scheduling uses assignment to ordered resource batches, simultaneous
starts, common batch type/duration, capacity, inter-task precedence and makespan.

Advertising maximizes the original profit `sum(value[a] * (1 - product(1 - p[s,a])))` over the slots assigned to each
ad. CP-SAT cannot represent these arbitrary real products directly. It uses integer survival recurrences at
scale S=1,000,000, with conditional floor operations and rounded multipliers. For any assignment, the absolute
profit encoding error is bounded by `1.5 * number_of_slots * max_ad_value / S`. A proof for that quantized model
is not an exact original-objective proof; a conservative true optimum-loss bound would be twice that value.

**SCIP:** standalone MILP models. Advertising uses binary-continuous product linearization of the original
survival recurrence, algebraically exact with the input probabilities, subject to normal floating-point solver
tolerances. Scheduling uses explicit big-M assignment/order constraints. No unrequested licensed solver is needed.
SCIP is accessed through the installed OR-Tools MPSolver build.

**Direct local search:** full-solution multistart coordinate search for advertising, landing-order neighborhood
search with feasible timing repair for aircraft, and randomized resource grouping/order search for batches.
Advertising uses the same types of greedy coordinate/perturbation operators as the PATH generator, without
banking and recombination. This is a transparent domain heuristic, not a claim to be the best known local search.

**PATH:** the actual SDK engine, with domain adapters and native restricted-bank CP-SAT masters. Advertising paths
are the slots assigned to one ad, with additive exact nonlinear per-ad profit and exact slot coverage across the
bank. The master rounds each column's profit at scale S; its score-error bound is number_of_ads/(2*S). It does not
claim exact original-objective optimality. Aircraft paths specify one plane's landing time; the master retains all
pairwise separation rules and the retained time domains. Batch paths are one resource's complete ordered batches;
the master retains global task precedence and optimizes their shared timing. These decompositions are deliberately
explicit and versioned in the example code; they are not generic automatic template inference.

## Timing, scoring and interpretation

- All methods receive the same declared one-worker wall-clock cap. Runs execute sequentially, and method order
  rotates by seed. Model construction, common seed generation, PATH admission/master work and validation count.
- Parsing files and interpreter imports are outside the timed interval. Environment metadata and input hashes
  accompany results. Small cleanup overhead can exceed the cap slightly; elapsed time is recorded, not hidden.
- Every method starts with the same independently validated constructive seed, generated separately inside its
  own budget. A solver timing out can therefore retain this feasible seed. Do not interpret that fallback score
  as an improvement discovered by the mathematical solver.
- PATH uses an uncalibrated alpha cap `max(100, 8*partitions)` and SDK deadline reserve. No Optuna/search-parameter
  tuning on these instances is performed. The full allocated cap is available to all methods; actual used time
  is reported separately. PATH can end before the cap because it reserves time for validation.
- Every stored objective is recomputed using the original objective and independently checked constraints.
  Advertising rounded internal objectives are never compared directly with exact profit from other methods.
- CP-SAT and local search have incumbent traces. PATH traces contain independently validated bank snapshots.
  SCIP's Python MPSolver interface provides final return observations here, not exact incumbent-discovery times;
  its observation timestamp is an upper bound on discovery time and must be labelled that way.
- A true speed ratio needs the same objective target. If a competitor never reaches the target within the cap,
  the result is censored, not an exact speedup. Time spent running to the cap is not time-to-solution.
- Restricted-bank proofs are not full-problem optimality proofs. A five-second, three-seed pilot on one machine
  does not establish asymptotic scaling, production performance or an optimizer-independent superiority claim.
- The single tiny batch example cannot establish performance on a large batch-scheduling benchmark suite.

## Correctness gates

`tests/sdk/test_hexaly_pilot.py` compares standalone CP-SAT and SCIP with tiny exhaustive oracles, exercises the
PATH pipeline on all three families, checks nonadjacent aircraft separations and rejects mixed-duration batches.
Tests use only synthetic inputs, plus malformed synthetic parser fixtures.

## Additional advertising formulations

After the initial exploratory models, `ad_log_models.py` adds CP-SAT and SCIP log-exposure/concave-envelope
alternatives. Both are reported separately, rather than replacing an unfavorable result from the first formulation.
The original reach profit is still recomputed for every returned assignment. They use fixed log scale 10,000,
profit scale 10,000, tail 12 and an adaptive tangent grid with base step 0.02. The numerical envelope-error bound
includes log rounding, the tail, tangent interpolation and coefficient rounding; each run records that bound.
A globally optimal envelope solution is not an exact nonlinear optimum certificate. This is exploratory model
engineering on the downloaded data, with no held-out generalization claim.

```bash
python -m examples.sdk.hexaly_study.run_ad_log --data-dir /absolute/path/to/data \
  --output /absolute/path/to/results --seconds 5 --seeds 3
python -m examples.sdk.hexaly_study.summarize /absolute/path/to/results
```

The summary includes medians, original-score winners and a separate equal-target timing file. SCIP return-time
observations are not used to manufacture first-incumbent speedups.

SCIP uses backend-default randomization in this pilot. Its three trial labels denote repeated runs; they are not
three different SCIP RNG seeds. CP-SAT, PATH and direct local search use the recorded trial index as their seed.
Do not interpret variation over three trials as a statistical significance estimate.
