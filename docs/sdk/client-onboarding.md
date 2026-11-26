# New-client onboarding and reusable search

## What the Reuth-to-BL comparison teaches

The read-only research sources describe a shared rehabilitation engine with client policy supplied through input.
Reuth research paths are patient-day decisions with weekly coupling. BL research paths are patient-week columns:
weekly frequency, preferred days, partial-day rules and related per-patient terms are handled within a column.
Shared therapist occupancy, group attendance, equipment and some priorities still couple paths globally.

Sources inspected: `reuth/code/path/core.py`, `reuth/docs/reuth_rules.md`,
`bl/docs/02_bl_problem_and_rules.md`, `bl/docs/07_path_bl.md` and the existing optional bridge. These are versioned
research descriptions, not a fresh audit of every current production rule. The bridge compatibility gate remains
engine 991e9d2 / models 8.1.0; no research or Greatmix source was modified.

A new site should configure mappings, policy parameters and explicit decomposition using shared implementations.
Unknown business rules still require an evaluator and, for a mathematical backend, the corresponding encoding.
Column names cannot establish that a rule is hard, soft, daily, weekly or coupled across patients.

## 1. Normalize without guessing or silently dropping data

`DataContract` maps named source tables and columns into canonical records. `FieldMap` validates types and
required values. `TableMap` declares stable keys, foreign-key references and explicitly ignored columns.
Missing/extra fields, duplicate keys, invalid values and broken references produce structured `DataIssue`s.
`MappingResult.require_valid()` blocks downstream solving until all issues are resolved.

Source values are not included in issue messages. Mapping diagnostics retain valid transformed records for
inspection, but the presence of issues still blocks `require_valid()`. Accepted/rejected counts describe structural
row conversion; reference failures are reported separately. Do not pass partial mapped tables directly to a solver.
Boolean conversions and noncanonical numeric text need explicit upstream transforms rather than inferred meaning.
Dates, units, calendars, CSV encodings and policy versions also need explicit client transforms.

`DecompositionSpec(keys=("patient", "day"))` groups a normalized planning period by patient-day;
`keys=("patient",)` groups each patient over that entire planning period. Include a week key if multiple weeks
are present. Composite keys use canonical JSON to avoid delimiter collisions. This helper groups records; it does
not prove that decomposition is exact. Adapters must account for every cross-partition rule and objective term.

Run `uv run python examples/sdk/client_onboarding.py` for two synthetic client column conventions and both scopes.
Use `problem = contract.bind(problem, decomposition, policy_version="site-policy-1")` to include the mapping, partition keys and policy version in profile compatibility. Changes then require recalibration rather than silently reusing alpha under a different model.

The subsequent knapsack solve demonstrates the APIs separately; it does not claim a complete generic rehab model.

## 2. Reuse client functions instead of writing framework classes

`AdapterFunctions` accepts validation, reconstruction and optional domain operators as Python callables. Register
it with `registry.register("adapter", "client", functions)`. Full-solution validation is mandatory. Define
`random_candidate`, `mutate`, `repair` and optionally `crossover` to enable reusable stochastic searches. Supply
`candidate_score` for a meaningful local heuristic when the assembled objective contains global interactions.
`suggest_generators(functions)` lists compatible built-ins based on available hooks, without claiming performance.

For arbitrary path-generation code:

```python
from pathopt import register_generator_function, PluginSpec

register_generator_function(registry, "my_paths", my_generator, cooperative=True, stateless=True)
config = SolveConfig(generators=(PluginSpec(name="my_paths", parameters={"batch_size": 32}),))
```

The callback signature is `my_generator(context, budget, **settings)` and it yields `PathCandidate`s. Validation,
deduplication, limits and master selection still run in the SDK. Non-cooperative callbacks default to a spawned
worker. Declare `stateless=True` only if no closure/search state needs checkpointing. Otherwise implement the
`PathGenerator` state contract. `AdapterFunctions` instances and native runtimes remain per-run objects; do not
share their mutable state across concurrent solves.

## 3. Suggested generation methods and convergence

Available built-ins are CP-SAT/LNS, MILP, GA, SA, tabu, random restart and an adaptive portfolio. All operator-based
methods use the client's construction/mutation/repair functions; they do not assume a universal chromosome.
Generation prioritizes missing and underrepresented partitions before spending effort on additional alternatives.
This improves early coverage; it is not a measured claim of faster objective convergence on BL/Reuth.

Tabu search keeps a bounded recent-signature list per partition and permits an otherwise tabu move when it
improves the best local lexicographic rank. The portfolio uses UCB to allocate calls across configured generator
plugins, rewards valid candidate novelty, bounds recent-signature memory and checkpoints child search state.
It chooses one child per generation slice and does not multiply the CPU allowance. Novelty is a proxy; it does not
automatically tune business weights or establish which search best improves the global objective.

```python
config = SolveConfig(
    alpha=5000,
    generators=(PluginSpec(name="portfolio", parameters={"strategies": [
        {"name": "cpsat_lns"}, {"name": "ga"}, {"name": "sa"}, {"name": "tabu"},
    ]}),),
)
```

Only include methods supported by the adapter. A native rehab runtime needs CP-SAT/LNS harvesting before pool-based
GA/SA initialization. Separate realistic multi-seed benchmarks are required before changing production defaults.

## 4. Choose timed solving or alpha exploration

```python
from pathopt import CalibrationConfig, explore, run_for

result = run_for(problem, 60, config=config, optimizer=optimizer)
calibration = explore(
    training_instances, config=config, optimizer=optimizer,
    exploration=CalibrationConfig(time_limit_s=600),
    validation_problems=held_out_instances,
)
```

`run_for` spends one requested budget generating and selecting, subject to cancellation/failure. The supplied alpha
is a bank cap. Checkpoints, incumbent validation and progress hooks use the usual `solve` contracts.

`explore` exposes full-budget calibration: snapshots, sustained-plateau detection, later-improvement checks,
comparable-budget bank replay and separate holdouts. It returns inconclusive when evidence is insufficient.
It never adjusts lambda or compares configurations with different objectives. A calibration profile is reusable
only when its schema/rules/objective/search/runtime/data-family checks pass. See `calibration.md`.

## 5. Solver encodings and extension scope

`PluginSpec(name="milp", parameters={"backend": "SCIP"})` enables a real OR-Tools MPSolver-backed MILP master.
SCIP is exercised against exhaustive oracles. `PluginSpec(name="milp")` also selects a MILP generator: it harvests finite-domain alternatives or delegates to the adapter's `generate_milp_local(context, budget)` callback. This permits custom native local MILP models without rewriting the SDK. Built-in encodings cover capacity and activation usage, exact/interval
coverage, incompatibility, conditional groups, precedence, active-resource limits, soft violations and the six
built-in global KPI plugins. Custom plugins implement `encode_milp(compilation, spec_or_parameters)` as well as
an independent evaluator. Missing encodings fail explicitly. Numerical objective values are checked after solving.
Earlier objective phases retain their achieved value within configurable floating-point `phase_tolerance`
(default 1e-7); proofs describe the current bank under solver numerical tolerances, never the original whole space.

Backend availability depends on the installed solver build and licenses. The runtime must expose the requested
MILP backend and honor the worker count. A backend labelled HiGHS but reporting another implementation is rejected.
HiGHS, Gurobi, CPLEX or a native nonlinear solver can instead use a registered custom selector/generator or the
function bridge; this release does not claim tested wrappers or full nonlinear encodings for them.

References: [OR-Tools MIP interface](https://developers.google.com/optimization/mip/mip_example),
[MPSolver](https://developers.google.com/optimization/lp/mpsolver), [HiGHS](https://highs.dev/).

Ant-colony, tree search and GNN construction can use the same generator interface. A useful ACO needs domain-specific
construction choices/pheromones; MCTS needs states/actions/rollouts; a GNN needs graph features, training data,
feasibility-aware decoding and held-out evaluation. These remain user plugins, not implemented built-ins. Existing
black-box numerical references handle explicit deterministic/fixed-seed evaluators without a CP-SAT expression;
they do not provide a universal global nonconvex optimality guarantee.
