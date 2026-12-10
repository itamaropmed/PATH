# Exact integer knapsack with PATH

This domain solves single-capacity, nonnegative integer 0/1 knapsack. Multidimensional capacities,
conflict/precedence rules, fractional items and nonlinear gains require their own adapters/backends;
unknown model fields are rejected. The older small `templates.build("knapsack", ...)` remains available.

```sh
cargo build --release --locked --manifest-path native/pathopt-core/Cargo.toml
export PATHOPT_KNAPSACK_BIN="$PWD/native/pathopt-core/target/release/pathopt-knapsack"
python examples/sdk/knapsack.py
```

```python
from pathopt import KnapsackModel

model = KnapsackModel(weights=(3, 4, 5), values=(4, 5, 10), capacity=7)
result = model.solve(seconds=5, workers=1, seed=0)
print(result.solution, model.evaluate(result.solution))  # [2], 10
print(result.proof_scope, result.bound)
```

`read_knapsack(path)` reads exactly: item count n, n weights, n profits, capacity.
The public comparison inputs are linked by the [Hexaly knapsack template](https://www.hexaly.com/templates/knapsack-problem).
Only public input data are used; PATH and baseline formulations are independently implemented.
No proprietary implementation or license contents are embedded in PATH.

## Paths, bounds and exactness

A path is a selected subset of an item block (default 256 items). There is exactly one path per block,
including an empty choice, and one global capacity row. The generator proposes whole feasible solutions;
PATH validates and splits them into block candidates and reoptimizes their combinations in its normal bank.
It never enumerates every subset. The immutable model is bound to its run-owned adapter; `ProblemSpec.data`
contains its SHA-256 reference and dimensions. A serialized problem requires the same model/adapter,
not a reconstructed model inferred from dimensions. This avoids repeatedly copying large item arrays.

For a nonnegative rational price lambda, the generator computes the Lagrangian upper bound

    D(lambda) = lambda * capacity + sum(max(0, value[i] - lambda * weight[i])).

The fractional relaxation's break-item ratio supplies lambda. Reduced costs identify decisions that every
strictly improving solution must share. The remaining core uses GCD-scaled capacity DP when its table fits
(4 million capacity entries and 128 million item/capacity cells), otherwise iterative exact branch-and-bound.
Arithmetic uses checked u64 aggregates and u128 cross-products; no rounded floating bounds drive pruning.

`proof_scope="global"` means completed exact search and the independently validated retained solution
agree on the original optimum. A bank optimum remains `"bank"` when that condition is absent, even if a
native slice reports completion. A valid original upper bound can still be returned without an exact proof.
This is trusted-backend certification, supported by differential exhaustive tests, not a machine-checkable proof log.

Limits: 100,000 items; capacity and each weight at most 2^50; nonnegative values summing to at most 2^50;
32 MiB native JSON request. The native backend currently uses **one thread** within the requested worker
ceiling. Python model/bank/master overhead is included in public solve time. Arbitrary user callbacks obey
cooperative budgets; hard real-time deadlines are not promised. The job service adds process isolation.

## Checkpoints and proposals

Use `problem(registry)` plus `Optimizer` for custom generators, calibration and checkpoint workflows.
The registered native generator stores a model fingerprint, validated warm selection and call count.
Resuming restarts native search; it does not serialize DP tables or accept stored proof claims.
A completed proposal dropped at a slice deadline remains pending and is retried in the next slice.
The last validated incumbent survives a later search failure. Always inspect `result.errors`.

## Comparison protocol

The dated Energy1 experiment uses all eight non-toy inputs in the public archive, seeds 0/1/2,
10 seconds per trial and a four-worker ceiling. Methods rotate order and receive the same timed
Python greedy seed. Full original-model CP-SAT, a presolve-disabled CP-SAT variant, licensed Hexaly,
and the entire PATH SDK are timed, including model construction, serialization and independent validation.
The native PATH kernel uses one actual thread; competitors may use the four-worker ceiling.
Own licensed trials are serialized outside timing. Unrelated server load is not controlled.

Quality uses validated objective **at the deadline**. Late improvements and proofs are retained but do not
count as in-budget results. Proof speed uses whole API return/validation time, not the internal native
certificate timestamp. Seed-only incumbents, ties, losses and failed proposals remain in the evidence.
The initial source-v2 run exposed a dropped-proposal bug; the source-v3 confirmation is reported separately.
Neither run establishes all-distribution performance for knapsack or all 76 catalogue entries.

Reproduce with `python -m examples.sdk.hexaly_study.knapsack_campaign manifest.json results.json`.
The manifest supplies `paths`, `seeds`, `seconds`, `workers` and optional `methods`.
Set `HX_LICENSE_PATH` to a valid server-local license path when including Hexaly.

## Recorded results

See [the December 7 confirmation](knapsack-study-20261207.md) and its full compact evidence.
