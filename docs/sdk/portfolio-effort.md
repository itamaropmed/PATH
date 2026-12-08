# Validated improvement per charged worker-second — SDK 0.2.13

The portfolio keeps its existing `novelty` default and optional `incumbent` unit-credit policy.
The new opt-in `improvement_rate` policy uses fully validated assembled-solution improvements,
not candidate-local scores or the number of paths produced. It does not change business KPI weights,
objective phases, constraints, normalization, alpha semantics or proof authority.

```python
PluginSpec(name="portfolio", parameters={
    "reward_mode": "improvement_rate",
    "phase_scales": [100.0],
    "strategies": [{"name": "mode_schedule_construct"}, {"name": "mode_schedule_cp"}],
})
```

There must be one explicit finite positive scale per ordered objective phase. Scales are fixed within
a run and describe the search reward, not a change to the user's objective. Only the first improving
phase contributes: for positive gain d and scale s its bounded reward is d/(s+d). The first feasible
incumbent receives one bootstrap unit. Credit is split across recorded origins of newly selected paths;
unchanged candidates, ties and regressions earn none. Attribution remains heuristic, not causal proof.
The bounded origin history can forget contributions; this is not exact marginal-value attribution.

For exploitation, mean improvement credit is divided by mean charged worker-seconds, floored by
`effort_floor_s` (default 0.001). A UCB-style exploration term remains separate from cost. Dividing
that uncertainty term by cost would let nearly free unproductive operators monopolize exploration.
This is an allocation heuristic, not a theoretical bandit or convergence guarantee.

Active generation/portfolio validation/cleanup time is measured across generator resumes. Time spent
suspended while the engine handles an emitted candidate is excluded. Charging active seconds times the
supplied worker allowance is conservative accounting, not measurement of actual OS CPU utilization.
Diagnostics expose both `elapsed_s` and `charged_worker_seconds`. One-time factory initialization and
engine/master work are still charged to the overall deadline, but are not attributed to a child turn.

## Lifecycle and checkpoint corrections

All policies now close a child's iterator and finalize accounting in `finally`, including early target
stops, a consumer closing the stream, a child failure or slice expiry. An already-produced candidate is
not discarded merely because its generation slice just expired; the original engine deadline and full
validation still apply. The overall deadline is not extended.

Portfolio checkpoint schema 2 binds strategy specs, exploration, history limits, reward scales and the
effort floor. Counts, finite rewards/times, bounded unique history, attribution and child-state dimensions
are validated before committing outer state. Child-state validation is deferred to fresh child construction
on the next generation call. Pending child state survives a checkpoint taken immediately after restoring;
owned deep copies prevent caller/child mutation of saved pending state. Checkpointing before the first
turn works. Legacy schema-1 states remain supported for legacy reward modes under the outer SDK checkpoint
configuration contract; they cannot initialize the new rate policy without its cost/scaling contract.

`examples/sdk/portfolio_effort.py` is a runnable generic knapsack example. It demonstrates the API,
not a vendor performance claim.

## Frozen development ablation — 45 trials

[Every trial and independent replay](evidence/portfolio-effort-20261208.json) is retained. Three previously
used public job-shop cases, seeds 0/1/2, twelve-second limits, four-worker ceilings, matching portfolio
operators, fixed phase scale 100 and rotated method order. Setup, selection and validation are timed;
license waits are outside the solve. All 45 final schedules passed independent original-input replay;
input hashes matched and no recorded errors occurred. Source manifests identify the frozen pre-release
code; later checkpoint deep-copy hardening and service-journal changes were not in that snapshot.

Median makespan at cutoff:

| Case | Novelty | Incumbent unit credit | Improvement rate | Standalone CP-SAT | Structured Hexaly |
|---|---:|---:|---:|---:|---:|
| ft10 | 947 | 937 | 930 | 930 | 940 |
| ft20 | 1190 | 1165 | 1165 | 1165 | 1175 |
| la36 | 1385 | 1276 | 1285 | 1268 | 1291 |

Against unit credit, rate allocation wins one case, ties one and loses one. It beats novelty on these
three medians. PATH portfolio variants still consume about 11.4 seconds; this is not a speed improvement
over standalone CP-SAT or the stronger existing cooperative CP strategy. The separate cooperative
strategy already reaches 1268 on la36. Do not select the best variant per case or combine phases into a
new overall win count. Mixed evidence keeps rate allocation opt-in pending separate held-out evaluation.

Next algorithmic gates are explicit resource/coverage feedback from the master, persistent native search
state, incremental move evaluation and stronger problem-specific repair. This release does not claim to
have implemented LP dual pricing or closed those gaps.
