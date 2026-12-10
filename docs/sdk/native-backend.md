# Native core migration — first working milestone

The Python modeling API remains stable. The optional `pathopt-core` Rust library and
CLI implement exact integer selection from a **restricted candidate bank**. This
is the first native component, not a complete Rust rewrite or CP-SAT replacement.

## Build and use

```sh
cargo build --release --locked --manifest-path native/pathopt-core/Cargo.toml
export PATHOPT_RUST_BIN="$PWD/native/pathopt-core/target/release/pathopt-core"
```

```python
from pathopt import Optimizer, PluginSpec, SolveConfig
from pathopt.templates import build

problem = build("knapsack", {
    "capacity": 5,
    "items": [
        {"id": "a", "weight": 2, "value": 4},
        {"id": "b", "weight": 3, "value": 5},
        {"id": "c", "weight": 4, "value": 6},
    ],
})
result = Optimizer().solve(problem, SolveConfig(
    time_limit_s=2, alpha=6,
    selector=PluginSpec(name="rust"),
))
print(result.status, result.objective)
```

Rust is opt-in; core Python installation still needs no Rust compiler. Source
distributions include the native crate; prebuilt native wheels are not shipped yet.
The process boundary is versioned JSON, making cancellation and crash isolation
explicit. It also has startup/serialization overhead: no speed improvement is claimed.

## Implemented semantics

Select exactly one candidate per partition; hard capacity, task coverage, pair
incompatibility and precedence; exact integer-scaled path-additive gain/penalty
objectives; ordered objective phases; validated warm starts; node/time limits.
Custom hard-rule plugins can implement `encode_rust(compilation, spec)` and add
nonnegative integer rows and pair conflicts without changing SDK code.

No floating-point objective is silently rounded. Unsupported objective precision,
integer-overflow envelopes, non-additive global terms, soft constraints, conditional
activations and unknown rule encodings fail clearly. Other SDK backends remain
available for those models. Rust never silently delegates them to another solver.

The Rust kernel uses deterministic, iterative branch-and-bound with admissible
lexicographic upper bounds. It is an initial reference kernel, without CP-SAT's
large-scale propagation and learning. Its worst-case search is exponential.
`OPTIMAL` proves only the supplied bank, not global optimality of the original
problem. Limits preserve a valid supplied incumbent and never imply infeasibility.
Python independently revalidates selected paths, constraints and objective values.

## Gates and next stages

Current tests: native unit cases; 50 seeded exhaustive differential banks; explicit
custom encoding; warm-start preservation; cancellation of a stalled child process;
unsupported features and precision refusal. CI builds/tests/lints native code and
runs Python integration tests. Proprietary Hexaly/license tests remain local opt-in.

Next stages are native bank admission/conflict indexing, native domain generators,
non-additive/global encoding support, then native orchestration and packaging.
Each transition needs parity against the existing independent validator and held-out
performance/memory measurements before changing a default. Python user-defined
generators, KPI evaluators, adapters and external-solver integrations remain supported.

## Benchmark coverage is an acceptance matrix

The existing catalogue contains 76 discovered Hexaly template blueprints and 16
bounded SDK builder ids. Those are not 76 tested solvers. The licensed pilot covers
17 downloaded instances in advertising, aircraft landing and batch scheduling.
It uses the existing **Python PATH orchestration/CP-SAT bank selector**, full CP-SAT,
and original Hexaly API models. It does not benchmark the Rust kernel on all three
families or establish vendor-tuned Hexaly performance.

Every additional template must obtain its input/provenance, mathematical semantics,
tiny oracle, independent feasibility/objective validator, boundary/infeasible tests,
and representative multi-seed comparisons. An algorithm/plugin interface alone
does not meet that gate. Coverage is recorded explicitly in
`examples/sdk/hexaly_study/coverage.json`.

## Native candidate generators

The same Cargo project also builds `pathopt-packing` and `pathopt-project`. These are heuristic generators,
separate from the existing exact restricted-bank selector. Their versioned JSON requests include the warm
solution, integer problem data, worker allowance, seed and time limit. Independently validated improving
solutions feed the ordinary PATH bank and hypergraph master.

Set `PATHOPT_PACKING_BIN` / `PATHOPT_PROJECT_BIN` to the absolute executable paths, or supply
`native_executable=...`. Call `PackingModel.solve(native=True)` or `ProjectModel.solve(native=True)`.
Both accept `initial=` for a validated warm start. Native support is opt-in; installation does not silently
replace the established methods. A missing executable or unsupported dimensions fails clearly.

Native packing permits up to 100,000 items and 128 dimensions with bounded aggregate integer arithmetic and
parallel working memory. The project kernel permits up to 10,000 activities, 128 renewable resources and a
10-million-unit dense horizon, with a total profile budget of 40 million resource/time/worker cells. These are
implementation limits, not claims of benchmark scalability at every limit. Sparse/calendar/multimode models
need another explicit generator. Native search state is restarted from the retained best solution and parent
RNG stream at each slice; native thread internals are not checkpointed or replayed bit for bit.

See [competitive research](competitive-research.md) for sources, implementation boundaries and comparison rules.

## Native permutation flow search

`pathopt-flow` adds bounded parallel flow-shop candidate generation; see
[mode-aware scheduling](mode-scheduling.md#optional-native-permutation-flow-generation).
It is a heuristic generator, not the exact restricted-bank selector. The Python modeling API, typed constraints,
independent original-schedule validator, bank admission and dynamic master remain in use.

## 0.2.3 reusable flow-search workspace

The optional permutation-flow kernel now owns prefix/suffix insertion labels per worker. It resets all
recurrence boundaries when reusing storage, returns an insertion position rather than constructing an unused
trial permutation, and reuses local permutation/removal buffers. Worker workspaces reserve the validated
maximum request shape. No mutable workspace is shared between threads.

Clock polling in an insertion sweep is batched at 32 rows (at most 128 machines per row under existing input
limits), with an unconditional check on entry and checks at surrounding search boundaries. This bounds work
between polls; it does not promise a hard real-time guarantee under OS preemption. Existing outer process
cancellation, warm-solution retention and independent Python validation remain in force.

The recurrence, earliest-position tie behavior and move sequence under an unexpired deadline are unchanged.
Tests compare every insertion position with brute force across shrinking/growing shapes and compare entire
descent move sequences with a naive reference. A manual ignored release-mode profile measures fresh versus
reused label workspaces without imposing a noisy performance assertion in CI.

A local predeclared synthetic 200-job/20-machine native-only experiment (600 ms, one worker, five seeds,
alternating executable order) observed median 118 versus 100 iterations after these changes. Median objective
quality tied at 11714. This is native-kernel throughput evidence, not a whole-SDK speedup, improved median
objective, or superiority over Hexaly. Raw source/binary hashes, traces and new-instance comparisons are stored
outside Git in the dated `path_rust_workspace_20261201` study artifacts.

## Remaining resource bounds (0.2.4)

For each indexed row, the selector computes the minimum and maximum usage that one candidate from each
remaining partition could contribute. It prunes when even that optimistic range cannot reach the required
minimum or stay below capacity. Pair conflicts only reduce the available choices, so these are conservative
bounds. Aggregates use u128; selected feasibility still uses the original checked integer arithmetic.

Precomputation selects at most 64 rows, prioritizing positive coverage minima, with at most one million cells
per table (32 MiB combined). Unindexed rows remain enforced. A timed-out partial table is discarded. The
response adds `resource_bound_prunes` and `bounded_resource_rows`; older binaries remain readable. Python
exposes these together with `nodes` and `elapsed_ms` in selector backend diagnostics.

A constructed 20-partition coverage case previously exhausts a 100-node limit without a solution; the new
bound finds and proves the bank optimum in 40 nodes. This is a mechanism check. Seven tiny knapsack,
assignment, scheduling, bin-packing, set-cover, CVRP and VRPTW cases also match exhaustive enumeration.
CVRP/VRPTW here use integer distances; this is not public large-instance routing evidence. Non-additive
objectives and unsupported constraint encodings retain the documented capability errors.

## Native scheduling policies (SDK 0.2.8 / native 0.1.5)

The RCPSP kernel reuses its resource profile allocation, and checks the clock during long feasibility scans. `native_adaptive=True` adds an eight-schedule elite pool, sequence insertion, rank recombination, backward scheduling and randomized longest-tail restarts. With multiple workers, one in four retains the earlier policy; the others use the diversified moves. New moves remain opt-in. A shared best incumbent is protected and every returned improvement is revalidated in Python.

`project.solve(seconds=30, workers=8, native=True, native_portfolio=True)` instead splits the declared workers between two native policies, retains both policies' validated progress, and sends the latest shared incumbent to both on the next slice. One-worker runs alternate policies across slices. `native_portfolio` and `native_adaptive` cannot be requested together. Set `PATHOPT_PROJECT_BIN` to the newly built `pathopt-project` executable. This portfolio still feeds the ordinary bank/master and does not call Hexaly.

Checkpoints bind the policy and preserve search counters. The native bound is independently recomputed from precedence and resource work before being used for exhaustion. Exact internal native thread replay is not claimed. An older binary remains usable for the original policy; requesting a new policy against an incompatible binary fails explicitly.

The fixed-machine `pathopt-jobshop` executable now has an SDK generator and domain integration; see [the supported semantics](mode-scheduling.md#optional-native-fixed-machine-job-shop-generation). No HTTP service family is added in this increment.


## 0.2.9 exact single-capacity knapsack generator

`pathopt-knapsack` is a separate exact original-problem backend, unlike the generic restricted-bank
selector. Its rational fractional relaxation fixes decisions only when violating them cannot improve
the incumbent. Remaining items use GCD-scaled capacity DP or deadline-bounded exact branch-and-bound.
It supports up to 100,000 nonnegative integer items, capacity/individual weights at most 2^50, and
aggregate values at most 2^50. It currently runs one native thread. The parent process bounds its
runtime and independently checks every selected item, capacity and objective.

Set `PATHOPT_KNAPSACK_BIN` after the ordinary Cargo release build. See [model, proof scopes and
comparison evidence](knapsack.md). A timeout returns a feasible incumbent and global upper bound,
not an infeasibility claim. Resuming restores the incumbent but rebuilds native search state.
