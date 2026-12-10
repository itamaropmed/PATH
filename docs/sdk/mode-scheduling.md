# Mode-aware scheduling

`ModeScheduleModel` represents integer-time, nonpreemptive activities with alternative execution modes, renewable capacities, nonrenewable budgets, precedence, release dates and latest completion times. It minimizes makespan. Explicit blocks keep related activities together as bank candidates. Permutation groups impose a common order on corresponding jobs across stages.

```python
from pathopt import ExecutionMode, ModeTask, ModeScheduleModel

problem = ModeScheduleModel(
    tasks=(
        ModeTask(id="prepare", modes=(
            ExecutionMode(duration=3, demands={"machine": 1}, consumption={"material": 2}),
            ExecutionMode(duration=5, demands={"machine": 1}, consumption={"material": 1}),
        )),
        ModeTask(id="finish", modes=(ExecutionMode(duration=2, demands={"machine": 1}),)),
    ),
    capacities={"machine": 1},
    budgets={"material": 2},
    precedence=(("prepare", "finish"),),
)
result = problem.solve(seconds=10, workers=4, continuous=True, capture_hypergraph=True)
print(result.status, result.objective)
```

The SDK alternates construction and bounded CP-SAT/LNS generation with exact selection over retained paths. Exact permutation flow shops also use a processing-time insertion initializer and iterated remove/reinsert search. This specialization requires matching machine resources, job chains and permutation groups; additional horizon restrictions disable it. Its candidates pass the same original validator, bank admission and master selection as other generators. The dynamic candidate hypergraph records partition hyperedges and explicit symbolic scheduling relations. Those relations are encoded in the master: general capacities and precedence cannot be reduced to pairwise conflicts without losing meaning. Bank optimality is not original-problem optimality.

The independent validator checks the reconstructed original schedule, including simultaneous starts/ends and zero-duration activities. A zero-duration activity consumes no renewable capacity; its nonrenewable consumption still counts. All optional modes are preserved. An infeasible greedy seed does not prove the original problem infeasible.

## Seven public format readers

`pathopt.schedule_templates.READERS` exposes strict readers for:

- Taillard job shop (`read_job_shop`): ordered operations on fixed machines.
- Patterson RCPSP (`read_patterson`): single-mode renewable-resource project precedence.
- Brandimarte flexible job shop (`read_fjsp`): alternative machines and job precedence.
- Identical parallel machines (`read_parallel`): compact assignment/load formulation when exact structure permits it.
- Taillard permutation flow shop (`read_flow_shop`): common job order across machines.
- Taillard open shop (`read_open_shop`): exclusivity on both machines and jobs.
- Single-project PSPLIB multi-mode RCPSP (`read_psplib_mm`): renewable, nonrenewable and doubly constrained resources.

In the 2026-11-30 archive snapshot these readers parsed all 151 supplied files across those seven templates. Parsing is distinct from solving all files, and tiny correctness tests do not establish competitive performance.

Calendars, sequence-dependent setups, state transitions, preemption, arbitrary nonlinear objectives and stochastic recourse require separate model features. The readers do not approximate them or infer them from unrelated fields. PSPLIB due-date metadata and open-shop reference-value trailers are not silently treated as makespan constraints or proven optima.

## Reproducible comparison

Run `python -m examples.sdk.hexaly_study.mode_campaign manifest.json results.json` in an environment with the optional licensed Hexaly package. A manifest lists explicit file paths, template identifiers, seeds, seconds and workers. Every method is independently validated. Parsing/imports are excluded; seed construction, model construction and validation are charged. PATH receives the same validated seed through the public `initial` API; its extra admission and validation costs remain charged. Methods rotate by seed; failures and late incumbents remain in the output. Use `objective_at_budget` for comparisons, not an improvement returned after the deadline.

The first campaign is a development integration study on small examples, not a held-out superiority test. Representative, disjoint instances and repeated seeds remain required before publishing family-wide performance claims.

## Client-defined search and initial solutions

```python
from pathopt import PluginSpec, SolutionProposal, load_schedule
from pathopt.registry import default_registry

class MyGenerator:
    cooperative = True
    stateless = True

    def generate(self, ctx, budget):
        # Replace this constructor with a domain-specific tabu, ACO, external-solver,
        # learned or other search. Check the deadline/cancellation during your work.
        points = ctx.adapter.data.construct(budget, ctx.rng)
        if points is not None:
            yield SolutionProposal(paths=ctx.adapter.split(points))

registry = default_registry()
registry.register("generator", "my_search", MyGenerator)
problem = load_schedule("flexible-job-shop-problem-fjsp", "Mk01.fjs")
result = problem.solve(
    seconds=30, workers=8, continuous=True, registry=registry,
    generators=(PluginSpec(name="my_search"), PluginSpec(name="mode_schedule_cp")),
)
```

`registry` registrations are forked per solve, so the same client registry can be reused for new problems. Registered factory/object identities remain shared; register factories when instances need independent mutable state. A custom selector can be supplied with `selector=PluginSpec(...)`; its returned solutions still pass original-model validation.

Pass `initial=[(mode_index, start), ...]` in task order to reuse a feasible schedule. The SDK owns a copy, validates it and admits it through the normal bank. It is not silently repaired. An explicit empty generator tuple together with `initial` runs selection over that seed only and can establish at most bank optimality. Supply `cancel=threading.Event()` for cancellation; `master_workers` can set the asynchronous master allowance within the total worker budget.

Insertion search uses prefix/suffix completion labels to evaluate every insertion position in linear work in jobs times machines, replacing a quadratic sweep. Scores are checked against independent schedule reconstruction, including zero processing times. This improves the search kernel; end-to-end speed and quality must still be measured separately.

## Optional native permutation flow generation

```sh
cargo build --release --locked --manifest-path native/pathopt-core/Cargo.toml
export PATHOPT_FLOW_BIN="$PWD/native/pathopt-core/target/release/pathopt-flow"
```

```python
result = problem.solve(seconds=20, workers=8, continuous=True, native_flow=True)
```

This opt-in replaces the default generation portfolio with native flow search, while retaining CP-SAT bank
selection, original feasibility checks and independently validated complete-solution proposals. To combine it
with application generators, register/select `mode_schedule_flow_native` explicitly instead of setting the flag.
`native_executable` can supply the binary path. A missing binary or an incompatible variant fails clearly.
The default Python installation and default Python generation remain available without a Rust compiler.

The versioned native request contains integer processing times, a feasible warm permutation, seed, worker
allowance and deadline. Up to 5,000 jobs and 128 machines are allowed, subject to a four-million job/machine/worker
cell envelope and bounded aggregate durations. These limits are validation envelopes, not scalability guarantees.
Workers share improvements but use different neighborhood sizes and acceptance settings. Search reports no
original-problem proof; any bank proof remains scoped to the bank. Native observations are published only after
Python objective checks and original-schedule validation.

For asynchronous scheduling, an optional selector preparation hook builds the current graph before isolated
master optimization. Graph output can therefore remain populated when that optimization times out;
`solve_completed_for_revision` and `matches_final_bank` distinguish completed, stale and unsolved snapshots.

## Optional native fixed-machine job-shop generation

```bash
cargo build --release --locked --manifest-path native/pathopt-core/Cargo.toml
export PATHOPT_JOBSHOP_BIN="$PWD/native/pathopt-core/target/release/pathopt-jobshop"
```

```python
from pathopt import PluginSpec

result = model.solve(seconds=30, workers=8, continuous=True,
                     generators=(PluginSpec(name="mode_schedule_jobshop_native"),))
```

This generator is experimental. The completed three-instance development comparison did not improve on the default CP-based PATH portfolio; it is not promoted to a convenience flag or default policy.

Each operation must have one positive-duration mode using one unary machine. Releases, deadlines, nonrenewable consumption and common-permutation rules need another generator; they are refused before search. Independent decoding checks the exact machine partition, original precedences, cycles, capacities and objective. Returned machine orders become earliest feasible schedules and then ordinary job-block PATH candidates. The existing CP-SAT master enforces the original rules across bank selections; this is not a plain additive MWIS model.

Each native subprocess is single-threaded. The generator divides its worker allowance across independent seeds, starts with a short batch, and subsequently reuses the latest validated global incumbent. All subprocess deadlines share the parent cancellation signal. Native search provides no original-problem proof. The Python scheduling generators remain the default.
