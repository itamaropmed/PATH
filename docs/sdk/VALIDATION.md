# SDK validation — 2026-11-26

Environment: CPython 3.14.9, OR-Tools 9.15.6755, SDK 0.1.1.

- `pytest tests/sdk -q`: **68 passed**.
- Ruff undefined/unused-name checks: passed.
- Ruff format check: passed.
- Dependency lock validation: passed.
- Wheel and source distribution build: passed.
- Independent environment: installed the wheel, solved a knapsack instance (objective 7), loaded the packaged
  76-entry catalogue and instantiated the 16-builder registry successfully.
- Source distribution excludes research directories; wheel contains the packaged catalogue.
- Research files under `bl`, `reuth`, `benchmarks_psplib_mmlib`, `benchmarks_vrptw` and `gui`: unchanged from origin/main.

Tests cover exhaustive small-model comparisons, gain/penalty and lexical objectives, true global interactions,
conditional group capacities, soft violations, all search methods, spawned custom-generator success and timeout,
custom selectors, encoding mismatch detection, plugin versions, checkpoint resume/replan, schema migrations,
profile compatibility and holdout replay, bounded traces, template capability errors and both native bridge
partition scopes. Numerical/simulation references also run without a CP-SAT expression for the black-box function.

Synthetic native bridge tests are not live Greatmix parity. See STATUS.md for that outstanding gate. Catalogue
coverage is 14 linked reference entries and 62 planned blueprints; the runnable registry has 16 builder ids,
including generic assignment, covering and scheduling examples not listed as separate linked references.

## 0.1.1 regression evidence

Added 20 regression cases. Fifteen new cases reproduced failures before the fixes; all now pass. They exercise
snapshot callback mutation, generator/selector aliases, nonfinite/empty ranks, rank dimension drift, mutating
admission callbacks, protected coverage, foreign-bank selections, changed-search replanning and lexicographic
adapter ranks. Additional cases check retained callback aliases, eviction rollback, reconstruction isolation,
solution-validator mutation and old-version profile rejection.

All three documented examples and `pathopt templates --implemented` pass. `uv build --offline` builds the wheel
and source archive. `uv lock --check --offline` validates the unchanged dependency resolution at version 0.1.1.
