# PATH optimization service

`pathopt serve` turns the SDK into a job service, in the style of hosted solver APIs: clients send a
model and a time limit and get back a validated incumbent trace and solution.

```sh
PATHOPT_ROUTING_BIN=native/pathopt-core/target/release/pathopt-routing \
PATHOPT_MAXCUT_BIN=native/pathopt-core/target/release/pathopt-maxcut \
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

Families: `routing` (VRPLIB or raw Solomon text: TSP, ATSP, CVRP, CVRPTW) and `maxcut` (Biq Mac text). Further catalogue
families are added as each passes its model, validator and benchmark gates.

## Guarantees and limits

* Each job runs in its own spawned process. On POSIX, cancellation, deadline expiry and worker crash kill the job-owned process group, including native descendants. Other platforms currently stop the worker only; full descendant cleanup requires a platform-specific implementation. No solver state is shared between jobs.
* Reported incumbents and solutions have already passed the family's independent evaluator.
* FIFO admission keeps the sum of running jobs' `workers` within `--max-workers`.
* Optional bearer token (constant-time comparison). The server binds to localhost by default; put it
  behind TLS and an authenticating proxy before exposing it on a network.
* Native executables are configured by the operator through environment variables; requests cannot name
  executables. Request bodies are limited to 64 MB.
* Jobs and results are kept in memory for the lifetime of the server process (no persistence yet).

Submission validates declared parameter names and types. Routing accepts `master` and `kind`; Max-Cut accepts `warmup_seconds`. `/families` lists them. Unknown settings fail rather than being ignored. Deadline accounting starts before worker startup, using a monotonic clock. Worker slots remain charged until process cleanup, including silent crashes.

The latest independently validated incumbent remains available after cancellation/failure with `solution_status="validated_incumbent"` and no proof claim. Returned snapshots own their data. The service remains a development API: no durable job store or platform-independent process-tree isolation is claimed.
