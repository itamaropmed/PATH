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
