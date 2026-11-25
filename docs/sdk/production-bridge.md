# Optional BL/Reuth production bridge

Greatmix repositories are reference inputs and remain read-only. The bridge does not vendor or rewrite their
engine, model package, service infrastructure or database connectors.

Supported manifest:

- `Greatmix-AI/svc-algo-optimizations` commit `991e9d27c002f56c2dcf35bc0dc4aecc080299c3`.
- Private distribution `models==8.1.0`.
- Public `ortools==9.15.6755`, Python 3.14.

The historical research runtime is different; do not interpret differences from historical scores as SDK
regressions until model/rule versions match.

Inside the pinned engine environment, install this SDK without changing the service checkout:

```python
from pathopt import Optimizer, PluginSpec, SolveConfig, default_registry
from pathopt.integrations.opmed import GreatmixRuntime, register_rehab, rehab_problem

runtime = GreatmixRuntime()  # detects Git revision and checks installed models version
registry = default_registry()
register_rehab(registry, runtime, "bl")  # or "reuth"
problem = rehab_problem(production_input_dict, "bl", runtime)
result = Optimizer(registry).solve(problem, SolveConfig(
    time_limit_s=300, checkpoint_interval_s=30, alpha=2000,
    selector=PluginSpec(name="rehab_bl_cpsat"), workers=4,
))
```

For packaged engine installations without Git metadata, an explicit verified `engine_revision` can be supplied.
Missing/unknown versions fail clearly. No private package is required just to import or use the core SDK.

Reuth decomposes by patient-day; BL by patient-week. Paths fix every candidate presence decision and every
present session's start, end, duration, provider and attendance decisions. Native bank selection binds these
choices into a clone of the full production model, retaining all capacities, conditional groups, weekly rules
and cross-patient objective terms. A separate pristine-model solve checks the assembled decisions and recomputes
its production objective; no summation of old patient costs is assumed valid.

The exposed bridge KPI is native `production_cost`. Its internal production weights come from the input; the
SDK lambda can scale that cost. New independently priced native KPIs require a runtime extension rather than
being silently accepted. Native baseline/replan-specific model phases currently fail explicitly; use core
checkpoint replanning without such inputs or extend the runtime contract. Output is the complete native session
decision mapping with source versions, not a claim that the production response builder has been invoked.

The CP-SAT/LNS bridge produces native full-model solutions and harvests their paths; GA/SA can recombine/repair
harvested decisions after CP-SAT seeding. Fresh undecomposed model construction may dominate very short budgets;
use realistic intervals. Live parity on the private environment is an outstanding release gate. Tests here use
synthetic native CP-SAT models and exercise both decompositions, non-additive objective reconstruction and group
coupling; they never load patient data or claim a live production test.
