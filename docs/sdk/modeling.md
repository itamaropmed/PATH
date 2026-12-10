# Solver-style PATH modeling

`Model` is the explicit modeling facade. Declare decisions and rules, build an objective expression,
choose candidate generators, and configure current-bank optimization. `ProjectModel` remains a convenience
API for renewable-resource scheduling; clients do not need to use that shortcut.

```python
from pathopt import Model, PluginSpec

model = Model("production")
x = model.int_var(0, 100, name="x")
y = model.int_var(0, 100, name="y")

model.constraint(2*x + y <= 120)
model.constraint(x + 3*y <= 150)
model.constraint(x >= 5)

overtime = model.soft_constraint(x + y <= 60, name="overtime")
model.maximize(8*x + 6*y - 4*overtime)

# A candidate retains the joint assignment for this block.
model.path_block("production_line", [x, y])

if __name__ == "__main__":
    result = model.solve(
        seconds=60, workers=8, alpha=200, seed=42,
        generators=[
            PluginSpec(name="cpsat_lns", parameters={"relax_fraction": 0.5}),
            PluginSpec(name="ga", parameters={"population_size": 16}),
            PluginSpec(name="sa", parameters={"temperature": 2.0}),
        ],
        selection="hypergraph", parallel=True, continuous=True,
        capture_hypergraph=True,
        checkpoint_interval_s=6, selection_fraction=0.2,
    )
    if result.values:
        print(result.value(x), result.value(y), result.objective)
```

## Decisions, rules and objectives

Supported decisions are bounded integer and Boolean variables and fixed-duration intervals:

```python
flag = model.bool_var(name="enabled")
job = model.interval(name="job", duration=3, horizon=20)
model.constraint(job.start >= 2)
model.no_overlap([job, another_job])
model.cumulative([job, another_job], demands=[2, 1], capacity=3)
model.all_different([x, y])
```

Expressions support addition, subtraction, multiplication/division by finite constants, `abs`, `model.sum`,
`model.max` and `model.min`. Use separate `model.constraint` calls for hard relations (`<=`, `>=`, `==`, `!=`,
`<`, `>`). Python truth testing, chained comparisons and Python `and/or` on symbolic rules fail explicitly.
Expressions from different models cannot be combined. Variable names and declared blocks must be unambiguous.

Named gain/penalty coefficients can be assembled as an ordinary expression:

```python
model.maximize(
    model.sum(lam * gain for lam, gain in zip(lambdas, gains))
    - model.sum(mu * penalty for mu, penalty in zip(mus, penalties))
)
```

`soft_constraint(rule, name=...)` returns its nonnegative violation expression. Supported forms are `<=`,
`>=` and `==`. Price the violation in the objective explicitly; registering a soft rule alone does not impose
it as a hard rule or automatically change business weights. Violation expressions can be read with
`result.value(violation)`.

The first compiler targets CP-SAT and bounded integer decisions. Real-valued decisions, variable-by-variable
products, arbitrary nonlinear functions, optional/variable-duration intervals, general logical expressions
and multiple ordered objective phases are not implemented by this facade. The lower-level `ProblemSpec`
API retains its existing custom plugins and lexicographic support. This facade does not claim all Hexaly
modeling constructs or universal performance. Unsupported constructs fail rather than being dropped.

Decimal coefficients are interpreted as exact decimal rationals and encoded with integer scaling. Per-expression
and comparison scaling is bounded to one million, native arithmetic is checked conservatively, and objective
magnitudes are limited so the SDK's numerical incumbent comparisons remain reliable. Unsupported precision or
magnitude raises `ConfigurationError`. Solver objective values are compared with independent exact rational
evaluation before accepting CP generator or master solutions.

## Paths and current-bank optimization

`path_block(name, variables)` declares which decision assignments must stay together inside each candidate.
Blocks are disjoint. Any ungrouped variable receives its own block. A candidate contains a tuple of values for
one block. The master creates one Boolean node per candidate and exactly-one hyperedges per block. Each selected node
channels its complete decision tuple; selection cannot mix values from different candidates inside a block.
Pairwise exclusions, exact coverage, and weighted capacity hyperedges have distinct meanings. N-ary/global
rules and non-additive objectives retain their exact original CP encodings in a generalized selection model.
Cumulative constraints preserve conflicts involving more than two candidates.

Generation can return partial block candidates or a complete `SolutionProposal`. The engine validates complete
solutions and admits coordinated improvements transactionally. Local GA/SA/tabu scores use a lower-bound-filled
reference point for other blocks; they are generation heuristics, not global feasibility or objective proofs.
The selector evaluates full assignments. Hard global rules remain enforced regardless of generator choice.

Default generation is CP-SAT/LNS over the original bounded model, with periodic unrestricted refreshes.
GA, SA and tabu use reusable decision-block operators. The master selects from the retained bank; its optimality
scope is `bank`. Even a generator's successful full-model solve is not exposed as a certified original-problem
optimality claim through this facade yet.

`parallel=True` uses isolated generator processes with CPU allowances summing to the requested worker budget.
Generators must honor their allowances; arbitrary user code is not constrained by an OS CPU quota.
By default generation and selection remain checkpointed. Set `continuous=True` to run the isolated master
concurrently with generation. With eight workers the default allocation is five generation workers, two master
workers and one orchestration worker. `master_workers` can override this split; asynchronous mode requires
at least three workers. The master receives an owned bank snapshot. A late improvement is checked against
that snapshot, independently validated, and its candidates atomically re-admitted if eviction occurred.
Checkpoint resume restarts pending master work from the saved bank; it does not resume a native solver tree.
See [explicit hypergraphs and concurrency](hypergraph.md) for proof scope and diagnostics.
Compilation, construction, process startup, validation and search are charged to the solve budget. Leftover
budgets too small for process startup are skipped. High-level searches use `timeout_policy="continue"`:
expired isolated slices are counted in `result.raw.diagnostics`, while the last validated incumbent remains
available. Algorithm exceptions still produce errors. A directly configured parallel generator defaults to
strict `timeout_policy="error"`; clients can choose either policy explicitly. Very short deadlines need not produce a feasible solution.

## User-owned methods

A custom function receives the same context and deadline contract:

```python
from pathopt import SolutionProposal

def my_generator(context, budget):
    # Implement tabu, ACO, a simulation-guided search, or another method here.
    # point contains one integer value per declared variable, in declaration order.
    budget.check()
    point = [10, 10]
    yield SolutionProposal(paths=context.adapter.split(point))

model.register_generator("mine", my_generator, stateless=True)
result = model.solve(seconds=30, generators=["mine"])
```

Only declare a function stateless when no search state needs checkpointing. Custom functions run in a spawned
process unless explicitly declared cooperative. For a stateful generator class, register its factory on an
application-owned `Registry` and pass that registry to `model.solve`; implement `checkpoint_state/restore_state`
when checkpoints are required. Selector factories can also be supplied through the registry. Native MILP/Rust
selectors do not yet compile this algebraic IR; unsupported selector capabilities fail clearly.

## Results, checkpoints and calibration

`ModelResult.values` contains the declared decision assignments; `value(expr)` reads a solved expression and
`objective` contains the original minimize/maximize value. Accessing a decision without a feasible assignment,
or accessing a new variable declared after that result, raises a clear error. `raw` retains the underlying
`SolveResult`, trace, errors, counts and proof scope. Its utility is sign-adjusted for minimization; it should
not be confused with the facade's original objective value.

Pass `checkpoint_path`, `resume_from`, `replan`, `cancel`, `on_incumbent` and `on_progress` for the existing SDK
lifecycle. `on_incumbent(elapsed_s, values, original_objective)` receives owned values. Changed model data are
validated against checkpoint fingerprints. Callbacks and model-construction hooks remain cooperative.

For alpha exploration, use `problem, adapter = model.problem(registry)` and the existing `explore` workflow
with `Optimizer(registry)`, generator `algebraic_cpsat_lns` and selector `algebraic_master`. Calibration remains
separately budgeted and can be inconclusive; the facade does not silently tune business weights or alpha.

Run `examples/sdk/algebraic_model.py`, or add `--parallel --seconds 8`, for the complete scheduling example.


## Integer lookup and explicit retention/backend policies (0.2.15)

`model.element([5, 2, 9, 7], 2*x+y)` looks up an integer constant table at a bounded integer
expression. Composite indices are supported; fractional or possibly out-of-range indices are
rejected at compilation. The Python evaluator and hypergraph dependency extraction implement the
same semantics. Table constants must be integers; arbitrary executable functions are not compiled.

`Model(candidate_ranking="neutral")` skips expensive counterfactual global-KPI evaluations when
ranking partial bank nodes. The selector, whole-solution evaluation and incumbent comparison still
use the exact declared objective. Existing models default to `candidate_ranking="objective"`.
Neutral ranking is a retention policy and may change search quality; it is not objective rescaling.

`Model(cp_presolve=False)` explicitly disables CP-SAT presolve in the algebraic generator and
generalized master. Existing clients default to `True`. The new public discrete adapters choose
`False` to avoid observed OR-Tools 9.15 presolve/linear-maximum inconsistencies; their direct CP
comparison baseline uses the same policy. Neither declaration changes the original mathematical
constraints or objective. Both policies are part of model data/checkpoint compatibility.

## Compact selected costs (0.2.17)

`model.min_selected(integer_costs, boolean_variables, default=None)` expresses the minimum cost among
active selectors, with an explicit empty-selection fallback at least as large as every cost. It preserves
all selector dependencies in the hypergraph and supports global objective terms, JSON and checkpoints.
It does not implicitly model assignment capacities. See [compact models and examples](compact-models.md)
for exact semantics, scope, independent validation and performance evidence.

## Rolling penalties and exact counts (0.2.18)

`model.window_excess(demands, window=q, capacity=p)` sums overload across every contiguous full window.
Demands must have nonnegative integer bounds. Use the result as a weighted soft penalty or constrain it
to zero for a hard rule. `model.global_cardinality(variables, counts)` enforces exact label multiplicities,
including zero-count labels. Both preserve global hypergraph dependencies, independent validation and
checkpoint identity. See [semantics, examples, limits and comparative evidence](rolling-search.md).


## Structured cycles (0.2.19)

Add `"structured_cycles"` (alias `"structured"`) after a feasible seed/construction generator to rotate assignments within recognized direct-variable global-cardinality or all-different constraints. Every original hard rule and objective is still checked. `PluginSpec` accepts `max_cycle` (2..16) and an explicit objective-unit `temperature` (default zero). Problem-bound checkpoints retain adaptive move counters and the current feasible point. [Example, native continuation and scope](search-mechanisms.md).
