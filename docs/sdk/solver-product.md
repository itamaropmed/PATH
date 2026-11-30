# PATH solver product

PATH's product is a modeling and optimization engine; `pathopt` is its programming interface.
The engine builds a candidate bank, models conflicts and other global constraints, selects a compatible
solution and independently validates the assembled result. Different domains can use different generators
and selectors. The solver must reject unsupported semantics rather than silently weaken the user's model.

## Execution isolation delivered in this increment

`Optimizer.solve` snapshots plugin registrations and creates a run-owned registered adapter before binding
its budget. Register a zero-argument factory for adapters holding locks, caches or external solver handles:

```python
registry.register_adapter_factory("client", lambda: ClientAdapter(connection_settings), version="1")
```

The factory must return a fresh adapter; constructing an external connection belongs inside that factory,
not inside a shared singleton. Existing adapter-object registrations use `clone_for_run()` if present,
otherwise `deepcopy`. An adapter that cannot be copied fails with an actionable configuration error.
`clone_for_run` must return a distinct object with independently owned mutable state; shallow copies of
solver handles, locks and mutable caches do not satisfy the contract. The engine rejects a returned singleton.
Factories and clone hooks remain trusted application code, not a security sandbox.

An explicit `solve(adapter=...)` transfers that adapter to the call without copying it, preserving the
existing advanced API. Do not share explicit adapters between concurrent runs. A copied Python function
still shares its closure: callbacks capturing mutable state must provide their own isolation through a
factory. KPI/constraint plugin objects and registered factories are not deep-copied by a registry snapshot;
keep those plugins immutable or thread-safe. Configure registrations before launching service requests.

Adapters with coupled metric/selector state may implement `configure_run(registry)` to replace those
bindings on the run snapshot using `Registry.replace`. The BL/Reuth bridge uses this to keep all three
components on the same newly constructed runtime. Runtime subclasses requiring constructor arguments
must override `clone_for_run`; no native solver model or session cache is reused.

Calibration's confirmation replay also creates its own registered adapter, binds the replay budget and
validates the input before selection. This prevents replay using a previous solve's expired budget.

See [the runnable concurrent-client example](../../examples/sdk/service_isolation.py) for built-in and
user-written generators on the same optimizer. Each solve has its own worker budget; the application must
limit the sum across concurrent requests. This example is a library usage pattern, not a deployed HTTP service.

## Next acceptance gates

1. **Modeling:** reusable interval, sequence, assignment, resource and coverage operators; explicit backend
   capability diagnostics and tiny exhaustive oracles for every supported combination.
2. **Search:** domain-specific portfolios with feedback from independently validated global improvements;
   compare with the existing novelty-based portfolio before changing allocation defaults.
3. **Results and operations:** stable result/export schemas, cancellation, restart compatibility, structured
   progress and failure reporting. Hard interruption of arbitrary in-process callbacks remains unsupported.
4. **Domains:** routing, workforce, project and machine scheduling, packing; complete one domain's correctness
   and realistic-scale tests before calling a catalogue entry supported.
5. **Performance:** fixed-budget and time-to-target trials with versioned instances, seeds, hardware, workers,
   failures and objective encodings; separate tuning instances from held-out evaluations.
6. **Distribution:** clean-install/platform CI, supported API policy and private bridge parity before claiming
   production readiness. Hosted APIs, authentication, job scheduling and tenant quotas are subsequent products,
   not features already supplied by this package.

The 76-template audit is a coverage ledger, not certification. Current benchmark wins demonstrate specific
configurations; they do not establish universal superiority over Hexaly, CP-SAT or other solvers.
