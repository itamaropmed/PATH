# Native knapsack confirmation — 2026-12-07

SDK 0.2.9 / native 0.1.6 adds an exact original-problem knapsack backend, block-bank integration,
and RCPSP/knapsack HTTP endpoints. Implementation: `be19fa5` on `codex/path-sdk`.
The service is still a development API with in-memory jobs, not a production hosted deployment.

## Matched comparison

Eight non-toy inputs from the [public knapsack archive](https://www.hexaly.com/examples/knapsack.zip),
linked by the [template page](https://www.hexaly.com/templates/knapsack-problem).
Energy1, 10 seconds, four-worker ceiling, SDK seeds 0/1/2, rotated method order, same timed
Python greedy seed. Native PATH is deterministic and uses one thread; the comparison permits
up to four workers. Repeated seeds are not three independent native randomized searches.
Shared server load was uncontrolled; these timings are observations, not statistical speed guarantees.

PATH uses its new rational dual/core algorithm and ordinary bank/master; no Hexaly call is used
inside PATH. Both CP-SAT variants solve the complete original Boolean model: default presolve,
and presolve disabled (`CP-SAT search`). Hexaly uses an independently implemented original model.
Construction, serialization, validation and full SDK return are timed; license wait is outside the timer.

## Median objective at 10 seconds

Maximize integer profit. Late improvements do not count in this table.

| Instance | PATH | CP-SAT default | CP-SAT search | Hexaly |
|---|---:|---:|---:|---:|
| kp_100000_1.in | 40,686,622 | 40,686,621 | 40,686,622 | 40,686,622 |
| kp_100000_2.in | 40,542,543 | 40,542,538 | 40,542,541 | 40,542,538 |
| kp_10000_1.in | 4,092,641 | 4,092,640 | 4,092,641 | 4,092,641 |
| kp_10000_2.in | 4,085,792 | 4,085,773 | 4,085,792 | 4,085,792 |
| kp_1000_1.in | 396,688 | 396,688 | 396,688 | 396,688 |
| kp_1000_2.in | 407,933 | 407,933 | 407,933 | 407,933 |
| kp_100_1.in | 41,700 | 41,700 | 41,700 | 41,700 |
| kp_100_2.in | 38,400 | 38,400 | 38,400 | 38,400 |

PATH ties the best competing median on seven inputs and has a strictly better median on
`kp_100000_2.in`: +2 versus the stronger CP-SAT variant and +5 versus Hexaly. Those are small
absolute improvements on a roughly 40.5-million-unit objective. This is one strict joint quality
win among these eight inputs, not eight strict quality wins or a family-wide certification.

## End-to-end global proof time

Seconds, median across all three trials. A dash means at least one trial did not return and validate
a global proof within 10 seconds; it does not mean the method never reached that objective.

| Instance | PATH | CP-SAT default | CP-SAT search | Hexaly |
|---|---:|---:|---:|---:|
| kp_100000_1.in | 4.3772 | — | — | — |
| kp_100000_2.in | 4.6847 | — | — | — |
| kp_10000_1.in | 0.3787 | — | 2.2122 | 1.9668 |
| kp_10000_2.in | 0.4244 | — | 2.4728 | 0.8064 |
| kp_1000_1.in | 0.0531 | 6.2176 | 0.4291 | 0.4378 |
| kp_1000_2.in | 0.0612 | 6.3281 | 0.2041 | 0.2991 |
| kp_100_1.in | 0.0138 | 0.0432 | 0.0137 | 0.0640 |
| kp_100_2.in | 0.0394 | 0.0444 | 0.0245 | 0.1006 |

Global proofs returned within budget: PATH 24/24, CP-SAT 12/24, CP-SAT search 18/24, Hexaly 21/24.

PATH's 10,000-item median proof times were about 0.38/0.42 seconds, versus 2.21/2.47 for
CP-SAT search and 1.97/0.81 for Hexaly. PATH proved both 100,000-item instances in all three trials,
with median API times about 4.38 and 4.68 seconds. CP-SAT search reached the first instance's
optimum in all three trials but returned no in-budget global proofs; Hexaly proved it in two trials.

Keep the small-case limitations: CP-SAT search's 100-item medians were 0.0137/0.0245 seconds,
versus PATH's 0.0138/0.0394. The first difference is timing noise at this resolution; the second is
an observed PATH loss. The first 100-item instance is already solved by the common greedy seed,
so its time-to-optimum measures seed construction, not solver search. No universal speed win is claimed.

## Correctness, failures and provenance

[Machine-readable evidence](evidence/knapsack-20261207.json) retains both full 96-trial phases,
traces, cutoff/final distinctions, diagnostics, source/data hashes and replayed-solution hashes.
All 192 final selections were independently reparsed and checked by original integer sums:
unique in-range items, capacity, profit, data SHA and recorded cutoff consistency.
Every globally proven final objective agrees across solvers on its input. No trial errors occurred.
Per-event assignments are not retained in this compact evidence; each event passed its original
independent SDK evaluator during the run. Raw selections and frozen sources remain on Energy1 in
`/home/math/zarniti/studies/path_knapsack_20261207`.

The initial `discovery-v2` phase exposed a completed native proposal dropped at a scheduling-slice
boundary; the seed-2 first 100,000-item PATH run retained the one-unit-worse incumbent.
The generator now retains pending proposals and only exhausts after delivery. All three corresponding
`confirmation-v3` runs return the optimum. Do not pool discovery/confirmation best outcomes.
Release code additionally guards proof promotion after an SDK error and validates campaign manifests;
the exact kernel and successful handoff logic are the frozen v3 versions.

Rust tests compare dual fixing, DP and branch-bound against exhaustive original problems, including
large/scaled weights, zero weights and timeout bounds. Python tests cover whole bank reconstruction,
malformed data, dishonest native objective, checkpoint proof reset and dropped-proposal retry.
Global proof relies on the trusted exact backend, not an independently checked formal proof log.

The catalogue now has 16 executable comparison runners and 60 remaining implementation gaps.
This study adds one public problem family. Earlier RCPSP results and the failed job-shop-native
performance gate remain separate evidence; they are not overwritten by these knapsack wins.
