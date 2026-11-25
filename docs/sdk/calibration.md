# Alpha calibration and reusable profiles

Alpha is the global count of **unique retained** candidates, not generated attempts. Per-partition limits,
coverage and incumbent protection also apply. Generated/rejected/duplicate/admitted/evicted/active counts are
separate. A too-small alpha is a configuration error.

```python
from pathopt import CalibrationConfig, SolveConfig, calibrate
result = calibrate(training_problems, SolveConfig(alpha=5000),
                   CalibrationConfig(time_limit_s=120),
                   validation_problems=holdout_problems)
if result.profile is not None:
    result.profile.save(".sdk-state/profile.json")
```

The time limit is the entire campaign budget, divided among supplied instances; it is not multiplied per seed or
instance. Exploration continues through its allocation, with 20 target intervals and 20% reserved for
confirmation. Selection can happen more frequently than the requested interval; calibration snapshots are sampled at that
interval to keep storage bounded. Solver/model overhead can delay a checkpoint. Core traces are bounded by
`max_trace_events` (10,000 by default).

A supported plateau needs six distinct active bank sizes, three later observations, final compatible priority
floors and an observed improvement. The tolerance is 1% of observed improvement, with a configurable objective
scale floor. No-improvement, early saturation at a cap, inadequate evidence, validation failure or failed replay
returns `inconclusive`, not an invented alpha.

Replay the proposed and final banks with equal selection budgets and the same seed, with no future incumbent
hint. Separate holdouts apply the training sizing ratio and compare it with a larger-bank reference. Profiles
without successful independent holdouts remain `provisional`. Both statuses are empirical measurements for the
configured search, not proofs of universal saturation or global optimality.

Profiles retain observations, semantics, generator/selector settings, CPU count, runtime versions and feature
ranges. The initial sizing rule is median confirmed paths-per-partition, rescaled to the new partition count.
It is explicitly a baseline rule, not a learned universal power law. Reject profile reuse outside the observed
feature ranges or after policy, objective, plugin or runtime changes. Recalibrate explicitly; weights are never
automatically changed. Candidate banks are revalidated separately even when a profile remains compatible.
