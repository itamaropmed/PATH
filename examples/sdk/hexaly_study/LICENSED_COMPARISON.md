# Optional licensed Hexaly comparison

Install `pip install -e '.[hexaly]'`. Hexaly is an optional, version-pinned dependency;
the core SDK does not install or require it. A solver license is separate.

Use a local file path; never paste license contents into code, chat, a config checked
into Git, CI logs or results. On the user's current Mac the already working file is
on the Desktop. For a portable command:

```sh
export HX_LICENSE_PATH="$HOME/Desktop/license.dat"
python -m examples.sdk.hexaly_study.run \
  --data-dir /absolute/path/to/public-instance-data \
  --output /absolute/path/to/new-results \
  --methods PATH CP-SAT Hexaly --seconds 10 --seeds 3
python -m examples.sdk.hexaly_study.summarize /absolute/path/to/new-results
```

No license is committed, copied to the repository, embedded in output, or uploaded
to Energy1/Energy2. A license that works on a Mac is not evidence of server entitlement.
The optional runner uses a per-user OS file lock to serialize its Hexaly jobs;
waiting consumes the supplied budget. Another application or machine can still
occupy a license token. Token contention is not a model infeasibility result.

For explicit local licensed checks:

```sh
PATHOPT_TEST_HEXALY=1 python -m pytest tests/sdk/test_hexaly_backend.py
```

These tests compare the three models against independent tiny optima. They do not
run in public CI and need no CI secrets.

## Model and measurement policy

Advertising uses native set decisions and exact nonlinear survival products.
Aircraft uses bounded integer landing times and all-predecessor pair separations.
Batch scheduling uses ordered batch indices, compatible simultaneous tasks,
per-resource capacity, no overlap, precedence and makespan. Implementations are
original and scored through the shared independent evaluator. They are not claims
to reproduce every optimization in Hexaly's downloadable reference models.

All methods receive the same instance and common constructive incumbent. Each
constructs its own model under the nominal budget, one worker, rotated method order
between trials. Input parsing/import time is excluded. Setup, candidate generation,
selection and validation are included. Seed preparation is included. Preserve all
feasible common seeds, even when a solver does not improve them.

Limits in this exploratory harness are cooperative, not hard process deadlines.
Record actual elapsed time and any overrun; do not call them perfectly equal wall
times. Hexaly's integer time limit is supplemented with iteration/time callbacks.
Periodic Hexaly observations are upper bounds on discovery time, not exact discovery
times. Target hits observed after the requested budget are censored in timing reports.
No exact speedup is inferred from a missing target hit or an unchanged common seed.

Use a fresh output directory when changing models or budgets: resume currently skips
existing trial files. Report configurations separately. A one-seed five-second smoke
is a functionality check, not robust solver-performance evidence. Multi-seed trials,
held-out instances, larger budgets and representative sizes remain necessary.

The first native Rust component is tested separately. Domain PATH results in this
runner still use the Python SDK with a CP-SAT master. Never label them Rust results.
