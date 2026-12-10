# PATH optimization solver

`pathopt-sdk` is the Python 3.14 programming interface for the PATH optimization solver in this private repository. Import it as `pathopt`.
The original BL, Reuth and benchmark implementations/results are preserved.

## Start in your PyCharm project

```bash
cd ~/PycharmProjects/PATH
uv sync --extra dev
uv run python examples/sdk/algebraic_model.py
uv run python examples/sdk/scheduling.py
uv run python examples/sdk/custom_optimizer.py
uv run python examples/sdk/blackbox.py
uv run pytest tests/sdk
```

The existing PyCharm interpreter `.venv/bin/python` is also configured and installed editable.
Open an example file and Run it; the original `main.py` starter remains local and unchanged.

```python
from pathopt import PluginSpec, SolveConfig, solve
from pathopt.templates import build

problem = build("knapsack", {
    "capacity": 5,
    "items": [{"id": "A", "weight": 3, "value": 7},
              {"id": "B", "weight": 4, "value": 8}],
})
result = solve(problem, SolveConfig(time_limit_s=2, alpha=20))
print(result.status, result.objective.raw, result.solution)
```

## Explicit solver-style modeling

Use `Model` to declare integer decisions, hard/soft constraints, weighted objective expressions, path blocks,
and generation/selection methods. See [the modeling API](docs/sdk/modeling.md) and the runnable
[algebraic scheduling example](examples/sdk/algebraic_model.py). `ProjectModel` remains a scheduling shortcut.

## Implemented

- Typed/versioned problem, KPI, objective, constraint, candidate, result and configuration contracts.
- Scalar or named-vector lambda; gains minus penalties; explicit normalization; lexicographic phases.
- Local and global KPIs, soft violations, capacity, exact/interval coverage, incompatibility, conditional groups,
  group activation usage, precedence and limits on active resources.
- CP-SAT/LNS, GA, SA, tabu, random-restart and adaptive-portfolio generators; open generator **and** selector registration.
- Independent full-solution checking; CP-SAT objective encodings checked against numerical KPI evaluators.
- Bounded banks protecting coverage and incumbents; atomic checkpoints, resume and changed-input revalidation.
- Full-budget alpha exploration, plateau diagnostics, equal-time confirmation and held-out profile validation.
- Optional read-only BL/Reuth bridge retaining the complete native production CP-SAT model.
- Numerical/black-box adapter for custom deterministic or fixed-seed sample-average simulation evaluators.
- CLI and **16 runnable bounded reference templates**, plus **76 catalogue coverage blueprints**.

These references demonstrate correct small formulations, not large-instance performance. The API supports lazy
custom adapters/generators; it does not enumerate every feasible route or schedule for a large production problem.

## Template catalogue and CLI

```bash
uv run pathopt templates --implemented
uv run pathopt templates
uv run pathopt templates bin-packing-problem-bpp
uv run pathopt solve examples/sdk/knapsack.json --template knapsack --seconds 2
```

The coverage catalogue maps the public [Hexaly template index](https://www.hexaly.com/templates), retrieved
2026-11-25, to PATH's own extension blueprints. Only names, categories and reference links were used; no vendor
model or solution code was copied. `status=planned` entries are **not implemented solvers**. See
[template coverage](docs/sdk/templates.md).

## Important status

This is PATH solver 0.2.11, a release candidate with transactional bank admission and isolated incumbent snapshots. Synthetic core/bridge tests run independently of Greatmix. Live
parity against engine `991e9d2` with `models==8.1.0` must be run inside that private environment before production
rollout. See [production bridge](docs/sdk/production-bridge.md) and [release gates](docs/sdk/STATUS.md).
A restricted-bank proof is never presented as global optimality of the original problem.

- [Architecture and APIs](docs/sdk/architecture.md)
- [Calibration and replanning](docs/sdk/calibration.md)
- [Adding any optimizer](examples/sdk/custom_optimizer.py)
- [Contributing a template](docs/sdk/templates.md)

- [Current validation evidence](docs/sdk/VALIDATION.md)
- [Development roadmap and acceptance gates](docs/sdk/ROADMAP.md)

- [New-client mapping, reusable searches, timed runs and alpha exploration](docs/sdk/client-onboarding.md)

New in 0.2.0: explicit input/decomposition contracts, function-based adapter/generator helpers, coverage-first
search scheduling, tabu and adaptive portfolios, `run_for`/`explore`, and a SCIP-backed MILP selector with independent
objective checks. These reduce client integration work without inferring business rules or claiming universal solvers.

## Optional native backend and licensed comparison

The first Rust selection kernel is opt-in; Python modeling remains supported. See [native backend](docs/sdk/native-backend.md) for exact scope and build instructions, and [licensed Hexaly comparison](examples/sdk/hexaly_study/LICENSED_COMPARISON.md) for local license handling and current benchmark limits.


Explicit [candidate hypergraphs and concurrent master search](docs/sdk/hypergraph.md) are available through
`Model.solve(continuous=True, capture_hypergraph=True)` and the `SolveConfig` asynchronous scheduler.
[Pattern-based scalar/vector/conflict packing](docs/sdk/packing.md) adds a lazy domain adapter; benchmark
coverage remains [explicitly inventoried](examples/sdk/hexaly_study/benchmark_inventory.json), including gaps.

## Full-template expansion

The [76-template ledger](examples/sdk/hexaly_study/all_template_coverage.json) records page/archive discovery separately from parsing, correctness and representative performance. The 2026-11-30 audit inspected all 76 packages; 69 contain candidate data files and seven contain self-contained definitions. This is not a claim that all 76 are supported or won.

[Mode-aware scheduling](docs/sdk/mode-scheduling.md) adds strict readers for job shop, flexible job shop, permutation flow shop, open shop, identical parallel machines, Patterson RCPSP and multi-mode RCPSP, with 151 supplied files parsed. Run `.venv/bin/python examples/sdk/mode_schedule.py` for a small end-to-end example.

## Solver-product execution hardening (0.2.1)

Registered adapters now have run-owned state, plugin registrations are snapshotted per solve, and
BL/Reuth adapter, KPI and selector bindings use a coherent fresh runtime. See the
[solver-product architecture and release gates](docs/sdk/solver-product.md) and
[concurrent custom-generator example](examples/sdk/service_isolation.py). Older checkpoint/profile
runtime fingerprints require a fresh run or explicit replan/recalibration after this version change.

## Feedback-driven search (0.2.2)

An opt-in portfolio policy uses independently validated global incumbent improvements instead of rewarding
candidate novelty alone. The former policy remains the default. See the [three-stage search development
plan and measured scope](docs/sdk/three-stage-search.md) and [controlled allocation example](examples/sdk/portfolio_feedback.py).

## Native workspace optimization (0.2.3)

The optional Rust flow kernel reuses worker-local insertion labels and permutation buffers and reduces clock
polling overhead while retaining independent validation. See [the native backend](docs/sdk/native-backend.md)
for correctness tests and the limits of the measured throughput improvement. Other domains keep their existing
backends; no all-template performance claim follows from this change.

## Cross-domain native bounds (0.2.4)

The opt-in Rust bank selector now prunes branches when the remaining partitions cannot satisfy resource
capacity or coverage bounds. Exact integer bounds have explicit memory limits; all other rows retain their
original feasibility checks. Native search diagnostics are available in `result.diagnostics["selector"]["backend"]`.
Tiny exhaustive comparisons cover seven domain builders. This does not add arbitrary global objective encodings
or certify all 76 catalogue entries. See [cross-family screening](docs/sdk/cross-family-screen.md).

## Optional stagnation recovery (0.2.5)

Use `PluginSpec(name="mode_schedule_cp", parameters={"adaptive": True, "fix_starts": False})` for stall-aware scheduling repairs,
or `PluginSpec(name="tabu", parameters={"restart_after": 12})` for feasible per-partition restarts.
Both retain the existing defaults and preserve validated incumbents. See [founders' research and exact scope](docs/sdk/founders-research.md).

## Full-catalogue programme and native graph search (0.2.6)

See the [76-entry execution queue and implementation gaps](docs/sdk/catalogue-programme.md).
`MaxCutModel` adds a native incremental graph generator with ordinary validated PATH bank selection.
Build `pathopt-maxcut` and set `PATHOPT_MAXCUT_BIN` to use it; the core installation remains Python-only.

For an optional short initial graph-search batch, call `graph.solve(..., warmup_seconds=0.15)`.
The [matched graph experiments](docs/sdk/maxcut-study.md) report final quality and time to target separately.
A runnable `examples/sdk/maxcut.py` is included in CI.

## Routing and job service (0.2.7)

Integrated Claude's native route search and priced-bank master, then strengthened validation, input ownership,
proof scoping and job cleanup. `read_routing` supports VRPLIB and raw Solomon files, including single-tour ATSP.
`pathopt serve` provides budgeted jobs with POSIX native-descendant cancellation and retained validated incumbents.
See [routing](docs/sdk/routing.md), [service](docs/sdk/service.md) and [measured extension scope](docs/sdk/claude-extension.md).

## Product site and guided tutorials

Six [learning chapters](docs/site/README.md) now teach the variables, three scheduling models, five generator
interfaces and measured alpha exploration. Runnable examples are under `examples/sdk/tutorials`.
The expanded website and persistent account/license request portal source are in [web/portal](web/portal/PRODUCT_SITE.md).

[Gap-driven repair experiments](docs/sdk/plateau-study.md) document optional scheduling neighborhoods and a separate licensed plateau-handoff experiment. Standalone PATH has no Hexaly search dependency; experimental policies remain opt-in until broader evidence supports promotion.

## Native scheduling portfolios (0.2.8)

Optional RCPSP diversification adds sequence insertion, elite-rank recombination, backward scheduling and randomized longest-tail starts. `project.solve(..., native=True, native_adaptive=True)` selects it; `native_portfolio=True` instead runs complementary policies within one shared worker ceiling and exchanges validated incumbents between slices. The original policy remains the default. Native bounds are independently checked before they can stop generation.

An experimental `mode_schedule_jobshop_native` generator is available for fixed-machine unary job shops with `PATHOPT_JOBSHOP_BIN`. It did not pass the comparative performance gate and is not promoted to a convenience flag or default. This connects the existing Rust critical-path search to the ordinary PATH candidate bank, exact scheduling master and independent validator. Flexible-machine, release/deadline, nonrenewable and permutation variants are explicitly refused by this generator. See [mode scheduling](docs/sdk/mode-scheduling.md) and [native scope](docs/sdk/native-backend.md).

The [2026-12-03 development comparison](docs/sdk/scheduling-upgrade-20261203.md) records five RCPSP median wins over both tested competitors, policy regressions, the separate portfolio follow-up, and the job-shop experiment that did not pass the performance gate. These are specific matched-budget observations, not universal superiority.


## Native single-capacity knapsack and expanded job service

`KnapsackModel` adds scalable lazy block paths and an optional exact Rust generator with fractional dual
bounds, reduced-cost fixing and bounded exact search. Run `examples/sdk/knapsack.py` after the Cargo release
build. See [knapsack](docs/sdk/knapsack.md) for the strict input scope, global-proof conditions and public-data
comparison protocol. The [HTTP service](docs/sdk/service.md) now supports routing, Max-Cut, RCPSP and knapsack.
The catalogue execution queue has 16 runnable comparison entries; 60 still need exact implementations and
representative evaluation. Those counts are distinct from the bounded reference-template builders above.

Optional [job-shop block search](docs/sdk/jobshop-search.md) and the fixed-machine job-shop HTTP endpoint extend the native search/service layer; the block policy remains experimental.

[Normal targets and certified scheduling termination](docs/sdk/early-stopping.md) avoid spending the remaining budget after an independent original bound is attained. `stop_when_proven=False` retains full-budget exploration. User stop predicates never create global proofs.
