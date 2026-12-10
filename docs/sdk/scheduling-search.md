# Coordinated scheduling search

The scheduling comparison is an experimental SDK integration for three public-data families:
job shop, aircraft landing, and compatible batch scheduling. It is not a claim of superiority
on all scheduling problems or a replacement for BL/Reuth production validation.

## Complete-solution proposals

A generator may yield `PathCandidate` objects or a `SolutionProposal(paths=...)`. The latter
expresses an interdependent change across partitions. The engine independently checks the
assembled solution and objective before atomically admitting its candidates. A failed
admission leaves the bank, counts and protected incumbent unchanged. This lets a coordinated
move replace an incumbent even when no individual path replacement would be feasible.

`Optimizer.solve(..., on_incumbent=callback)` calls `callback(elapsed_s, paths, report)` only
for independently validated improvements. Paths and the objective report are owned copies.
The callback follows the cooperative budget contract; arbitrary callback code is not preempted.

## Search variants

`examples.sdk.hexaly_study.run_scheduling` exposes separate development variants:

- `PATH`: CP-SAT machine/order repair plus native Rust critical-path tabu for job shop;
  order search with fixed-order LP retiming plus CP-SAT repair for aircraft; randomized
  topological batching for batch scheduling.
- `PATH adaptive`: longer checkpoint intervals (up to eight seconds), a 15% bank-selection
  allocation, expanding neighbourhoods during stagnation, and periodic unrestricted CP-SAT
  refreshes. Batch scheduling also uses joint CP-SAT batch-assignment repair.

Aircraft repair keeps start times globally variable. Only relative order outside the free
neighbourhood is fixed. Machine repair fixes outside-machine sequences, and batch repair
fixes outside-resource batch memberships. Repair models impose a non-worsening incumbent
objective bound and independently validate every returned schedule. These are example domain
plugins; custom adapters can supply different operators without changing the SDK engine.

The Rust job-shop executable produces feasible machine-order schedules, not global proofs.
The selector's optimality is restricted to its current candidate bank. CP-SAT is also used
inside PATH; this is a hybrid comparison, not pure Rust versus CP-SAT.

## Reproduce a comparison

Build `native/pathopt-core` in release mode, install the optional `hexaly` dependency, and
configure the license through `HX_LICENSE_PATH` outside the repository. Set
`PATHOPT_JOBSHOP_BIN` to the absolute release executable path. Do not commit licenses or
private client data.

```sh
python -m examples.sdk.hexaly_study.run_scheduling \
  --instances /data/ft10.json /data/airland9.txt /data/5_2-000.nfb \
  --output /results/scheduling-comparison --seconds 30 --seeds 3 --workers 8 \
  --methods PATH 'PATH adaptive' 'CP-SAT strengthened' Hexaly
```

Job-shop JSON contains `jobs` (machine/duration pairs per job) and `machines`.
All methods use the same constructive starting solution, worker ceiling and nominal wall-clock
budget on the same host. Construction and independent validation count toward runtime; imports
and input parsing are excluded. Observed elapsed time and overruns remain in each result.
Method order rotates across seeds. Run licensed trials sequentially to avoid token contention.

Compare final objectives, time to a common attained objective, hit counts and global proof
times separately. A missed target is censored, not a zero-time observation. The last observed
improvement is not proof of convergence. Development cases used to tune search are not
held-out validation. Shared-host load can change timing and requires confirmation on an idle
or exclusively allocated host before making general speed claims.
