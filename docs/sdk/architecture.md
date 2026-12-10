# Architecture and API contracts

A `ProblemSpec` is an immutable top-level, versioned description. Its input is copied at solve entry.
Core installation depends only on public packages. Registry instances are application-owned; there is no
process-global plugin discovery or implicit execution of strings from configuration.

## Model and objective

`ObjectiveSpec(kpis=..., weights=...)` maximizes gain contributions minus penalty contributions, plus an explicit
constant. Lambda can be one scalar for one priced KPI or a mapping of KPI identifiers to finite nonnegative
weights. Each KPI declares units, role, a strictly positive fixed scale and path/global scope. Reporting-only
KPIs cannot have objective weights. Penalty values must be nonnegative; a signed function can be expressed as a
gain with a declared sign convention. Exact CP-SAT coefficient conversion rejects excessive decimal precision
rather than silently rounding. An enumeration/custom selector can handle arbitrary numerical evaluators.

`phases=(ObjectivePhase(...), ...)` runs preceding phases in order; nonempty final `weights` adds the weighted
phase. Achieved earlier values are locked even if unproven. `phase_optimal` distinguishes proof from an achieved
floor. Reports separate raw values, final-phase contributions, constant, total and phase values. Bank eviction
and built-in local search compare the complete lexicographic ranking.

Global KPI plugins implement `evaluate(problem, selected, parameters)` and, for CP-SAT, `encode(compilation,
parameters)`. Numerical evaluators alone are sufficient for an evaluator-based selector, but never silently
substituted for missing solver expressions. Global interactions are not added up as local path scores.

## Constraints and the hypergraph/master

`ConstraintSpec` declares plugin, hard/soft, scope, parameters, version and (for soft rules) a violation KPI.
One path per declared partition is selected. Capacity rows support arbitrary integer capacities and shared
activation usage. Conditional groups have zero seats or a configured interval. Custom plugins can create
auxiliary master variables through `Compilation.model`, `paths` and `choices`.

Data-bound generated rows declare `parameterization="instance"`; their concrete entity ids are not policy
versions. Policy constraints retain their exact parameters in compatibility fingerprints. Instance properties
must be captured in family features and checked against calibration ranges. Change adapter/plugin versions when
their semantics change. No engine guesses which unknown fields or renamed identifiers are equivalent.

## Search plugins

Register any generator or selector:

```python
registry.register("generator", "my_aco", MyAntColonyGenerator)
registry.register("selector", "my_solver", MyBankSelector)
```

Generators implement `generate(context, budget)`, yielding `PathCandidate` objects or complete `SolutionProposal` objects. Context contains the input,
adapter, bank snapshot, incumbent, seeded RNG and independent feasibility/ranking helpers. Domain adapters supply
random initialization, mutation, crossover and repair. This is intentionally not a universal chromosome model.
The CP-SAT generator delegates to a native adapter's `generate_local` or solves its finite-domain local model.

Selectors implement `validate_capabilities(problem, registry)` and
`solve(context, bank, budget, warm_start=()) -> SelectionResult`. Unsupported features are configuration errors.
Results are reconstructed and independently checked before acceptance. Final numerical objective values are
compared with the CP-SAT encoding. Bounds and optimality always carry a scope; built-in bank proofs have scope
`bank`, never a claim about ungenerated alternatives.

Custom optimizers default to a spawned worker process. Guard application entry points with `if __name__ == "__main__":` when using spawned workers. Startup/serialization consumes their allocated time;
configure a sufficiently large checkpoint interval. A hung/crashed worker is terminated and produces an error
result retaining any previously validated incumbent. Plugins explicitly declaring `cooperative=True`, or
`PluginSpec(execution="inline")`, run inline and must honor budgets themselves. Trusted adapter/KPI/constraint
callbacks are cooperative and must bound expensive external calls; OS/model-build cleanup can incur small
termination overhead. Top-level generation and selection remain checkpointed. The optional `parallel` generator runs process-isolated
children concurrently, dividing the declared total worker allowance between them; child plugins must honor
those allowances. See [declarative projects and parallel search](project-model.md).

Configuration and capability errors raise `ConfigurationError`; runtime worker/validation failures produce an
`ERROR` result. `CANCELLED` can retain an incumbent. Failure to find a solution or bank infeasibility does not
prove the original problem infeasible.

## Persistence and schemas

Checkpoint payloads are JSON by default, atomic, owner-readable/writable, and contain candidate decisions and
optimizer state; keep them outside Git. Stateful plugins implement `checkpoint_state/restore_state`; stateless
plugins explicitly declare `stateless=True`. A custom codec can encode optimizer state; candidate payloads must
remain canonical JSON in v1. Exact unchanged-input resume restores built-in RNG/search state. Timing-based runs
are not claimed bit-for-bit reproducible across machines.

For changed inputs use `replan=True`; adapters refresh decisions by stable ids, revalidate all reused paths,
rescore and validate the combined incumbent. Invalid paths are discarded. `Migrations` registers explicit
version-to-version transformations before `ProblemSpec` validation. Unrecognized schemas fail rather than being
best-effort repaired.
