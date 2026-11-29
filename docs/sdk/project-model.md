# Declarative projects and parallel search

`ProjectModel` is a scalable single-mode RCPSP entry point. Declare activities, renewable-resource
capacities and finish-to-start precedence; the SDK supplies a default generation and selection portfolio.
Zero-duration source/sink activities are supported. Unknown fields, cycles, invalid demands and missing
references fail before solving. This model does not infer multimode rules, calendars, nonrenewable resources
or arbitrary custom objectives. The general `ProblemSpec`/plugin interfaces remain available for those domains.

```python
from pathopt import Activity, ProjectModel

model = ProjectModel(
    activities=(
        Activity(id="prepare", duration=2, demands={"team": 1}),
        Activity(id="inspect", duration=3, demands={"team": 1}),
        Activity(id="assemble", duration=4, demands={"team": 2}),
    ),
    capacities={"team": 2},
    precedence=(("prepare", "assemble"), ("inspect", "assemble")),
)

if __name__ == "__main__":
    result = model.solve(seconds=60, workers=8, seed=42)
    print(result.objective.raw)  # raw makespan; SDK objective value is its negative
```

The default search combines precedence-feasible serial scheduling, randomized priorities, bidirectional
schedule justification and CP-SAT interval/cumulative repair. Short budgets use cooperative inline operators.
Longer runs use process-isolated parallel generation, followed by exact selection over the current bank.
The default worker weights allocate one worker to the single-threaded schedule generator and seven to CP
repair when the total allowance is eight. Child code must honor its allowance; the SDK does not impose an
OS CPU quota on arbitrary user code. Process startup, IPC, model construction and validation consume runtime.

A candidate records an activity's start/end decision. At checkpoints the master selects one candidate per
activity, enforcing precedence and cumulative resource constraints exactly. Capacities greater than one are
not replaced by pairwise conflicts: three jointly incompatible paths can remain pairwise compatible. The
master uses compact cumulative constraints rather than enumerating all conflicting subsets. Selection defaults to checkpointed. Set `continuous=True` for concurrent isolated bank optimization; see
[hypergraph and worker contracts](hypergraph.md).

## Bring your own generator

Call `problem, adapter = model.problem(registry)` on an application-owned registry, then register a generator
class or `register_generator_function`. A generator can use CP, MILP, tabu, GA, SA, ACO or another algorithm.
It receives the same problem, bank/incumbent snapshots, seeded RNG and `Budget` contract, and yields candidates
or a complete `SolutionProposal`. The SDK independently validates proposals before admission. Unsupported
objective/constraint encodings fail clearly; a Python numerical evaluator is not an arbitrary CP encoding.

```python
from pathopt import (
    Optimizer, PluginSpec, SolutionProposal, SolveConfig,
    default_registry, register_generator_function,
)
from pathopt.project import serial_schedule

def my_search(context, budget):
    project = context.adapter.project
    priorities = [context.rng.random() for _ in project.activities]
    starts = serial_schedule(project, priorities, budget)
    yield SolutionProposal(paths=context.adapter.split(starts))

if __name__ == "__main__":
    registry = default_registry()
    problem, _ = model.problem(registry)
    register_generator_function(registry, "mine", my_search, stateless=True)
    config = SolveConfig(
        time_limit_s=60, workers=8, alpha=200,
        checkpoint_interval_s=12,
        selector=PluginSpec(name="project_master"),
        generators=(PluginSpec(name="parallel", parameters={
            "strategies": [{"name": "mine"}, {"name": "project_lns"}],
            "worker_weights": [1, 7],
        }),),
    )
    result = Optimizer(registry).solve(problem, config)
```

Set alpha to at least the number of partitions; an undersized protected bank fails clearly. Use `explore`
with the same registry, project selector and generator configuration for separately budgeted alpha calibration;
an inconclusive plateau remains inconclusive. Stateful user generators implement `checkpoint_state` and
`restore_state`; only genuinely stateless functions should declare `stateless=True`. Parallel child RNG and
optimizer state are checkpointed. Parallel completion order and timing are not bitwise reproducible.

Worker failures are reported after any successful sibling outputs. Default project generation records
expired search slices in `result.diagnostics` and continues with the last validated incumbent. Directly
configured parallel generators retain a strict error policy unless explicitly configured otherwise. Previously validated incumbents survive
later failures. Separate processes isolate Python state and enforce worker deadlines; this is not a security
sandbox for untrusted code. Small leftover wave budgets are skipped rather than used for another spawn.
Default serial SGS currently caps dense resource-profile allocation at 20 million entries; use an explicitly
implemented sparse generator for larger horizons. Interval CP models do not enumerate all possible start times.

## Validation and coverage

The release test suite includes exhaustive tiny scheduling oracles, joint-capacity conflicts, dummy tasks,
malformed/wrapped Patterson inputs, independent event-sweep validation, real worker isolation, total and
weighted CPU accounting, RNG replay, custom functions, worker failures and short budgets. A source-frozen
five-case RG300 screening uses three seeds, 60 seconds and eight workers per method. File hashes and the
sampling seed precede all solver outcomes. It is distinct from tuning on the development instance.

The existing catalog contains 76 blueprints: 14 bounded references and 62 planned entries, with 16 builder
IDs across the reference families. This new project API is additional support; neither the catalog nor a
five-instance screening establishes correctness, speed or solution quality on every Hexaly benchmark.


## Optional Rust schedule generation

Build `native/pathopt-core`, set `PATHOPT_PROJECT_BIN`, then use `model.solve(native=True, workers=8)`.
`native_executable="/absolute/path/to/pathopt-project"` selects an explicit binary; `initial=` supplies a
validated warm schedule. Native serial scheduling, incremental resource profiles, bidirectional justification
and diversified priority search produce complete proposals for the same independently validated hypergraph
master. Existing non-native generators remain the default. Explicit pair materialization is capped, while
original precedence and cumulative rules remain encoded exactly. See [native scope](native-backend.md) and
[research sources and comparison rules](competitive-research.md).
