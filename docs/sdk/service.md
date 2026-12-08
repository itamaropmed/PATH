# PATH optimization service

`pathopt serve` turns the SDK into a job service, in the style of hosted solver APIs: clients send a
model and a time limit and get back a validated incumbent trace and solution.

```sh
PATHOPT_ROUTING_BIN=native/pathopt-core/target/release/pathopt-routing \
PATHOPT_MAXCUT_BIN=native/pathopt-core/target/release/pathopt-maxcut \
PATHOPT_PROJECT_BIN=native/pathopt-core/target/release/pathopt-project \
PATHOPT_KNAPSACK_BIN=native/pathopt-core/target/release/pathopt-knapsack \
PATHOPT_JOBSHOP_BIN=native/pathopt-core/target/release/pathopt-jobshop \
PATHOPT_SERVICE_TOKEN=change-me \
pathopt serve --host 127.0.0.1 --port 8765 --max-workers 32
```

```python
from pathopt.service import Client

client = Client("http://127.0.0.1:8765", token="change-me")
job = client.submit("routing", open("R105.vrp").read(), seconds=30, workers=8, seed=0)
result = client.wait(job)
print(result["best_objective"], result["solution"]["routes"])
```

## API (`/v1`)

| Method | Path | Meaning |
|---|---|---|
| GET | `/health` | liveness and worker capacity |
| GET | `/families` | available model families, objective sense and input formats |
| POST | `/jobs` | submit `{family, instance, seconds, workers, seed, parameters}`; returns `{id}` (202) |
| GET | `/jobs` | all jobs (no solutions) |
| GET | `/jobs/{id}` | status, validated incumbent trace, best objective, diagnostics |
| GET | `/jobs/{id}/solution` | the same plus the final solution |
| DELETE | `/jobs/{id}` | cancel a queued or running job |

Families: `routing` (VRPLIB or raw Solomon text: TSP, ATSP, CVRP, CVRPTW), `maxcut` (Biq Mac text),
`rcpsp` (single-mode renewable Patterson text or strict `ProjectModel` JSON), and `knapsack`
(single-capacity integer input: item count, weights, values, capacity), and `jobshop` (Taillard time/machine matrices or strict `ModeScheduleModel` JSON for fixed unary machines). Further families require their own gates.

```python
# Server-owned native binary; clients select a registered search policy.
job = client.submit("rcpsp", open("project.rcp").read(), seconds=30,
                    workers=4, strategy="portfolio", format="patterson")
result = client.wait(job)
print(result["solution"]["starts"], result["bound"], result["bound_scope"])

job = client.submit("knapsack", "3\n3 4 5\n4 5 10\n7\n", seconds=5, workers=1)
result = client.wait(job)
print(result["solution"]["selected"], result["best_objective"])
```

RCPSP, job-shop and knapsack responses expose `solver_status` independently of the job's lifecycle status.
Their `bound` has explicit `bound_scope="global"` and `bound_direction` (`lower` for makespan,
`upper` for profit). RCPSP uses precedence and renewable-resource energy bounds; knapsack uses the
native fractional bound or its completed exact-search certificate. A global bound does not itself
mean `proof_scope="global"`: the retained validated solution must attain a certified global optimum.
Job-shop uses original precedence/machine-work lower bounds; attaining the independently recomputed bound certifies its retained original solution. Other families retain their existing response fields.

## Guarantees and limits

* Each job runs in its own spawned process. On POSIX, cancellation, deadline expiry and worker crash kill the job-owned process group, including native descendants. Other platforms currently stop the worker only; full descendant cleanup requires a platform-specific implementation. No solver state is shared between jobs.
* Reported incumbents and solutions have already passed the family's independent evaluator.
* FIFO admission keeps the sum of running jobs' `workers` within `--max-workers`.
* Optional bearer token (constant-time comparison). The server binds to localhost by default; put it
  behind TLS and an authenticating proxy before exposing it on a network.
* Native executables are configured by the operator through environment variables; requests cannot name
  executables. Request bodies are limited to 64 MB.
* Jobs and results are kept in memory for the lifetime of the server process (no persistence yet).

Submission validates declared parameter names and types. Routing accepts `master` and `kind`; Max-Cut accepts `warmup_seconds`. RCPSP accepts `format` and `strategy` (`native`, `diversified`, `portfolio`, `python`); knapsack has no request parameters. Job-shop accepts `format` (`taillard`, `mode_json`) and `strategy` (`python`, `native`, `blocks`, `boundary`, `cooperative`); the default is `python`, while the additional search policies remain opt-in. All job-shop strategies refuse flexible/multimode variants. `/families` lists them. Unknown settings fail rather than being ignored. Deadline accounting starts before worker startup, using a monotonic clock. Worker slots remain charged until process cleanup, including silent crashes.

The latest independently validated incumbent remains available after cancellation/failure with `solution_status="validated_incumbent"` and no proof claim. Returned snapshots own their data. The service remains a development API: no durable job store or platform-independent process-tree isolation is claimed.


```python
job = client.submit("jobshop", open("ft20.txt").read(), seconds=12, workers=4,
                    strategy="blocks", format="taillard")
result = client.wait(job)
print(result["best_objective"], result["solution"]["points"], result["proof_scope"])
```

Each point is `[mode_index, start_time]` in returned `task_ids` order. A Taillard input has the literal
`nb_jobs nb_machines` header, six dimension/reference fields, a `Times` matrix and a `Machines` matrix;
reference objective fields are not constraints or proof certificates. See [job-shop scope](jobshop-search.md).


SDK 0.2.12 adds `strategy="cooperative"` (server-owned Rust warm search plus complete CP-SAT
generation and original-proof reporting) and `strategy="boundary"` (compact native critical-block
neighborhood). Neither accepts a client-supplied executable. See [cooperative job-shop scope and
comparison](jobshop-cooperative.md). Jobs remain in memory; this is not a durable hosted service.
