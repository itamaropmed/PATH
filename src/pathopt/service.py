"""PATH optimization service: a job API over the solver families, in the style of hosted solver services.

``pathopt serve`` starts a small HTTP/JSON server. Clients submit a model (a family name plus instance
text in that family's public format), a time limit, a worker count and a seed; they then poll the job for
its validated incumbent trace, fetch the final solution, or cancel it.

Design rules:

* Every job runs in its own spawned process, so a cancel or deadline overrun is a hard stop and no solver
  state is shared between jobs. The parent only stores what the child reports.
* Every reported incumbent has already passed the family's independent evaluator inside the child.
* Admission control: the sum of running jobs' workers never exceeds ``max_workers``; others wait FIFO.
* Optional bearer-token authentication (constant-time comparison); binds to localhost by default.

This module uses only the standard library on top of the SDK, so it runs wherever the SDK runs.
"""

from __future__ import annotations

import hmac
from copy import deepcopy
import math
import signal
import json
import multiprocessing as mp
import os
import queue
import threading
import time
import traceback
import uuid
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from .job_store import JobStoreError, SQLiteJobStore

API_VERSION = "v1"
MAX_BODY = 64 * 1024 * 1024


# ----------------------------------------------------------------------------- families


def _routing(text, params, seconds, workers, seed, report):
    from .routing import read_routing, solve

    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "instance.vrp"
        path.write_text(text)
        model = read_routing(path, kind=params.get("kind"))

    def on_incumbent(elapsed, routes, distance):
        report(distance / model.scale, {"routes": routes})

    result = solve(
        model,
        seconds,
        workers=workers,
        seed=seed,
        executable=params.get("executable"),
        master=bool(params.get("master", True)),
        on_incumbent=on_incumbent,
    )
    return {
        "objective": result.objective,
        "solution": {"routes": result.routes},
        "proof_scope": result.proof_scope,
        "diagnostics": result.diagnostics,
    }


def _maxcut(text, params, seconds, workers, seed, report):
    from .maxcut import read_maxcut

    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "graph.txt"
        path.write_text(text)
        graph = read_maxcut(path)

    def observe(elapsed, paths, _report):
        sides = [p.payload["side"] for p in sorted(paths, key=lambda p: int(p.partition))]
        report(graph.evaluate(sides), {"sides": sides})

    result = graph.solve(
        seconds, workers=workers, seed=seed, on_incumbent=observe, warmup_seconds=params.get("warmup_seconds")
    )
    sides = [p.payload["side"] for p in sorted(result.selected, key=lambda p: int(p.partition))]
    return {
        "objective": graph.evaluate(sides),
        "solution": {"sides": sides},
        "proof_scope": result.proof_scope,
        "diagnostics": result.diagnostics,
    }


def _rcpsp(text, params, seconds, workers, seed, report):
    from .project import ProjectModel, read_patterson

    started = time.monotonic()
    if params.get("format", "patterson") == "project_json":
        model = ProjectModel.model_validate(json.loads(text))
    else:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "project.rcp"
            path.write_text(text)
            model = read_patterson(path)
    strategy = params.get("strategy", "portfolio")
    native = strategy != "python"
    positions = {a.id: i for i, a in enumerate(model.activities)}

    def observe(elapsed, paths, _report):
        starts = [0] * len(model.activities)
        for path in paths:
            starts[positions[path.partition]] = path.payload["start"]
        report(model.evaluate(starts), {"starts": starts, "activity_ids": [a.id for a in model.activities]})

    remaining = seconds - (time.monotonic() - started)
    if remaining <= 0:
        raise TimeoutError("project parsing exhausted job budget")
    result = model.solve(
        remaining,
        workers=workers,
        seed=seed,
        native=native,
        native_adaptive=strategy == "diversified",
        native_portfolio=strategy == "portfolio",
        native_executable=params.get("executable"),
        on_incumbent=observe,
    )
    if result.errors:
        raise RuntimeError("project optimization failed: " + "; ".join(result.errors))
    solution = None
    objective = None
    if result.selected:
        starts = [0] * len(model.activities)
        for path in result.selected:
            starts[positions[path.partition]] = path.payload["start"]
        objective = model.evaluate(starts)
        solution = {"starts": starts, "activity_ids": [a.id for a in model.activities]}
    return {
        "objective": objective,
        "solution": solution,
        "proof_scope": result.proof_scope,
        "diagnostics": result.diagnostics,
        "solver_status": str(result.status),
        "bound": model.lower_bound(),
        "bound_scope": "global",
        "bound_direction": "lower",
        "errors": list(result.errors),
    }


def _knapsack(text, params, seconds, workers, seed, report):
    from .knapsack import read_knapsack

    started = time.monotonic()
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "knapsack.in"
        path.write_text(text)
        model = read_knapsack(path)

    def observe(elapsed, paths, _report):
        selected = sorted(i for path in paths for i in path.payload["selected"])
        report(model.evaluate(selected), {"selected": selected})

    remaining = seconds - (time.monotonic() - started)
    if remaining <= 0:
        raise TimeoutError("knapsack parsing exhausted job budget")
    result = model.solve(
        remaining, workers=workers, seed=seed, executable=params.get("executable"), on_incumbent=observe
    )
    if result.errors:
        raise RuntimeError("knapsack optimization failed: " + "; ".join(result.errors))
    selected = result.solution
    return {
        "objective": model.evaluate(selected) if selected is not None else None,
        "solution": {"selected": selected} if selected is not None else None,
        "proof_scope": result.proof_scope,
        "diagnostics": result.diagnostics,
        "solver_status": str(result.status),
        "bound": result.diagnostics.get("native_knapsack", {}).get("upper_bound"),
        "bound_scope": "global",
        "bound_direction": "upper",
    }


def _jobshop(text, params, seconds, workers, seed, report):
    from .jobshop_native import lower_bound, structure
    from .mode_schedule import ModeAdapter, ModeScheduleModel
    from .models import PluginSpec
    from .schedule_templates import read_job_shop

    started = time.monotonic()
    if params.get("format", "taillard") == "mode_json":
        model = ModeScheduleModel.model_validate(json.loads(text))
    else:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "shop.txt"
            path.write_text(text)
            model = read_job_shop(path)
    structure(model)  # Fixed unary machines only; reject unencoded variants for every policy.
    bound = lower_bound(model)
    adapter = ModeAdapter(model)

    def observe(elapsed, paths, _report):
        points = adapter.reconstruct(None, paths)
        report(model.evaluate(points), {"points": points, "task_ids": [t.id for t in model.tasks]})

    strategy = params.get("strategy", "python")
    options = {}
    if strategy == "cooperative":
        options["jobshop_cooperative"] = True
        options["native_executable"] = params.get("executable")
    elif strategy != "python":
        options["generators"] = (
            PluginSpec(
                name="mode_schedule_jobshop_native",
                parameters={
                    "policy": {"blocks": "critical_blocks", "boundary": "critical_boundary"}.get(
                        strategy, "adjacent"
                    ),
                    "executable": params.get("executable"),
                },
            ),
        )
    remaining = seconds - (time.monotonic() - started)
    if remaining <= 0:
        raise TimeoutError("job-shop parsing exhausted job budget")
    result = model.solve(remaining, workers=workers, seed=seed, on_incumbent=observe, **options)
    if result.errors:
        raise RuntimeError("job-shop optimization failed: " + "; ".join(result.errors))
    points = adapter.reconstruct(None, result.selected) if result.selected else None
    objective = model.evaluate(points) if points is not None else None
    bound = max(bound, result.diagnostics.get("original_makespan_bound", {}).get("value", bound))
    return {
        "objective": objective,
        "solution": {"points": points, "task_ids": [t.id for t in model.tasks]}
        if points is not None
        else None,
        "proof_scope": "global" if objective is not None and objective == bound else result.proof_scope,
        "solver_status": str(result.status),
        "bound": bound,
        "bound_scope": "global",
        "bound_direction": "lower",
        "diagnostics": result.diagnostics,
    }


@dataclass(frozen=True)
class Family:
    name: str
    sense: str
    formats: tuple[str, ...]
    run: object
    description: str
    parameters: tuple[str, ...] = ()


FAMILIES = {
    "jobshop": Family(
        "jobshop",
        "minimize",
        ("taillard", "mode_json"),
        _jobshop,
        "Fixed unary-machine job shop; independently validated native or CP path generation",
        ("strategy", "format"),
    ),
    "rcpsp": Family(
        "rcpsp",
        "minimize",
        ("patterson", "project_json"),
        _rcpsp,
        "Single-mode renewable project scheduling; validated native policies and exact bank master",
        ("strategy", "format"),
    ),
    "knapsack": Family(
        "knapsack",
        "maximize",
        ("orlib_knapsack",),
        _knapsack,
        "Single-capacity integer knapsack with dual-reduced native search and block-bank selection",
    ),
    "routing": Family(
        "routing",
        "minimize",
        ("vrplib", "solomon"),
        _routing,
        "TSP / CVRP / CVRPTW: native route search + exact route-bank master; distance objective",
        ("master", "kind"),
    ),
    "maxcut": Family(
        "maxcut",
        "maximize",
        ("biqmac",),
        _maxcut,
        "Weighted Max-Cut with signed and parallel edges; incremental native flips + bank selection",
        ("warmup_seconds",),
    ),
}


# ----------------------------------------------------------------------------- job processes


def _child(family, text, params, seconds, workers, seed, events, started, group_ready):
    """Run one job in a fresh process; every event is a plain JSON-compatible dict."""
    if os.name == "posix" and os.getpgrp() != os.getpid():
        os.setsid()  # Native subprocesses inherit this job-owned process group.
    if os.name == "posix":
        group_ready.set()

    def report(objective, solution):
        events.put(
            {
                "type": "incumbent",
                "seconds": time.monotonic() - started,
                "objective": objective,
                "solution": deepcopy(solution),
            }
        )

    try:
        remaining = seconds - (time.monotonic() - started)
        if remaining <= 0:
            raise TimeoutError("worker startup exhausted the job budget")
        result = FAMILIES[family].run(text, params, remaining, workers, seed, report)
        events.put({"type": "done", "seconds": time.monotonic() - started, **result})
    except BaseException as exc:  # noqa: BLE001 - reported to the job owner, the process then exits
        events.put(
            {
                "type": "error",
                "seconds": time.monotonic() - started,
                "error": type(exc).__name__ + ": " + str(exc)[:2000],
                "traceback": traceback.format_exc()[-4000:],
            }
        )


@dataclass
class Job:
    id: str
    family: str
    text: str
    params: dict
    seconds: float
    workers: int
    seed: int
    submitted: float = field(default_factory=time.time)
    status: str = "queued"  # queued, running, completed, failed, cancelled
    started: float | None = None
    monotonic_started: float | None = None
    finished: float | None = None
    trace: list = field(default_factory=list)
    result: dict | None = None
    incumbent: dict | None = None
    error: str | None = None
    recovery: dict | None = None
    process: object = None
    group_ready: object = None
    group_stopped: bool = False
    events: object = None

    def view(self, *, solution=False):
        best = (
            self.result["objective"] if self.result else (self.trace[-1]["objective"] if self.trace else None)
        )
        out = {
            "id": self.id,
            "family": self.family,
            "parameters": deepcopy(self.params),
            "status": self.status,
            "seconds": self.seconds,
            "workers": self.workers,
            "seed": self.seed,
            "submitted": self.submitted,
            "started": self.started,
            "finished": self.finished,
            "best_objective": best,
            "trace": deepcopy(self.trace),
            "error": self.error,
        }
        if self.recovery is not None:
            out["recovery"] = deepcopy(self.recovery)
        if self.result:
            out["proof_scope"] = self.result.get("proof_scope", "none")
            out["diagnostics"] = deepcopy(self.result.get("diagnostics", {}))
            for name in ("solver_status", "bound", "bound_scope", "bound_direction"):
                if name in self.result:
                    out[name] = self.result[name]
            if solution:
                out["solution"] = deepcopy(self.result.get("solution"))
        if solution and "solution" not in out and self.incumbent is not None:
            out["solution"] = deepcopy(self.incumbent)
            out["proof_scope"] = "none"
            out["solution_status"] = "validated_incumbent"
        return out


class JobManager:
    def __init__(self, max_workers=None, max_seconds=3600.0, grace_seconds=5.0, job_store=None):
        self.max_workers = (os.cpu_count() or 1) if max_workers is None else max_workers
        if type(self.max_workers) is not int or self.max_workers < 1:
            raise ValueError("max_workers must be a positive integer")
        if (
            isinstance(max_seconds, bool)
            or not isinstance(max_seconds, (int, float))
            or not math.isfinite(max_seconds)
            or max_seconds <= 0
        ):
            raise ValueError("max_seconds must be finite and positive")
        if (
            isinstance(grace_seconds, bool)
            or not isinstance(grace_seconds, (int, float))
            or not math.isfinite(grace_seconds)
            or grace_seconds < 0
        ):
            raise ValueError("grace_seconds must be finite and nonnegative")
        self.max_seconds = max_seconds
        self.grace = grace_seconds
        self.jobs: dict[str, Job] = {}
        self.pending: list[str] = []
        self.lock = threading.Lock()
        self.ctx = mp.get_context("spawn")
        self.stopped = threading.Event()
        self.storage_error = None
        self.store = SQLiteJobStore(job_store) if job_store is not None else None
        if self.store is not None:
            try:
                for record in self.store.load():
                    if record.family not in FAMILIES:
                        raise JobStoreError("stored job family is not supported")
                    fields = record.model_dump(exclude={"schema_version", "sdk_version"})
                    job = Job(text="", **fields)
                    job.recovery = {"stored_sdk_version": record.sdk_version, "revalidated": False}
                    self.jobs[job.id] = job
                # Validate every record before changing any recovered snapshot.
                for job in self.jobs.values():
                    if job.status in ("queued", "running"):
                        job.status, job.finished = "failed", time.time()
                        job.error = "service restart interrupted this job; automatic resume is disabled"
                        self.store.save(job)
            except Exception:
                self.store.close()
                raise
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    # -- API
    def submit(self, body):
        if self.storage_error is not None:
            raise JobStoreError("job store unavailable")
        if not isinstance(body, dict) or self.stopped.is_set():
            raise ValueError("service is closed or submission is not an object")
        family = body.get("family")
        if not isinstance(family, str) or family not in FAMILIES:
            raise ValueError(f"unknown family {family!r}; available: {sorted(FAMILIES)}")
        text = body.get("instance")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("instance text is required")
        seconds = body.get("seconds", 10)
        workers = body.get("workers", 1)
        seed = body.get("seed", 0)
        params = body.get("parameters", {})
        if (
            not isinstance(seconds, (int, float))
            or isinstance(seconds, bool)
            or not 0 < seconds <= self.max_seconds
        ):
            raise ValueError(f"seconds must be in (0, {self.max_seconds}]")
        if type(workers) is not int or not 1 <= workers <= self.max_workers:
            raise ValueError(f"workers must be an integer in [1, {self.max_workers}]")
        if type(seed) is not int or not 0 <= seed < 2**31:
            raise ValueError("seed must be a nonnegative 31-bit integer")
        if not isinstance(params, dict) or "executable" in params:
            raise ValueError("parameters must be an object; executables are configured by the server")
        if set(params) - set(FAMILIES[family].parameters):
            raise ValueError("unknown parameters for " + family)
        if family == "jobshop":
            if params.get("strategy", "python") not in (
                "python",
                "native",
                "blocks",
                "boundary",
                "cooperative",
            ):
                raise ValueError("unknown job-shop strategy")
            if params.get("format", "taillard") not in ("taillard", "mode_json"):
                raise ValueError("unsupported job-shop format")
        if family == "rcpsp":
            if params.get("strategy", "portfolio") not in ("native", "diversified", "portfolio", "python"):
                raise ValueError("unknown RCPSP strategy")
            if params.get("format", "patterson") not in ("patterson", "project_json"):
                raise ValueError("unsupported RCPSP format")
        if "master" in params and type(params["master"]) is not bool:
            raise ValueError("master must be boolean")
        if "kind" in params and params["kind"] is not None and not isinstance(params["kind"], str):
            raise ValueError("kind must be a string")
        if "warmup_seconds" in params:
            value = params["warmup_seconds"]
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value <= 0
            ):
                raise ValueError("warmup_seconds must be finite and positive")
        job = Job(uuid.uuid4().hex, family, text, dict(params), float(seconds), workers, seed)
        with self.lock:
            if self.stopped.is_set():
                raise ValueError("service is closed")
            self._persist(job)  # Acknowledge admission only after the queued snapshot commits.
            self.jobs[job.id] = job
            self.pending.append(job.id)
        return job

    def get(self, job_id):
        with self.lock:
            return self.jobs.get(job_id)

    def cancel(self, job_id):
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None:
                return None
            changed = job.status in ("queued", "running")
            if job.status == "queued":
                self.pending.remove(job_id)
                job.status, job.finished = "cancelled", time.time()
            elif job.status == "running":
                self._stop_job(job)
                job.status, job.finished = "cancelled", time.time()
            if changed:
                self._persist(job)
            return job

    def _persist(self, job):
        if self.store is None:
            return
        try:
            self.store.save(job)
        except JobStoreError as exc:
            self.storage_error = str(exc)
            self.stopped.set()
            if job.status == "completed":
                if job.result and job.result.get("solution") is not None:
                    job.incumbent = deepcopy(job.result["solution"])
                    if job.result.get("objective") is not None:
                        job.trace.append(
                            {"seconds": job.result.get("seconds", 0), "objective": job.result["objective"]}
                        )
                job.result = None
                job.status, job.finished = "failed", time.time()
                job.error = "validated result could not be persisted; job store failed"
            for active in self.jobs.values():
                self._stop_job(active)
                if active.status in ("queued", "running"):
                    active.status, active.finished = "failed", time.time()
                    active.error = "job store failed; service stopped accepting work"
            self.pending.clear()
            raise

    @staticmethod
    def _stop_job(job):
        process = job.process
        if process is None:
            return
        if os.name == "posix" and job.group_ready is not None and job.group_ready.is_set():
            if job.group_stopped:
                return
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            # A successful SIGKILL already covers every member of this owned group.
            # Do not signal its stale/reusable identifier again during close/reaping.
            job.group_stopped = True
            return
        if process.is_alive():
            process.kill()

    def close(self):
        self.stopped.set()
        with self.lock:
            jobs = list(self.jobs.values())
            for job in jobs:
                self._stop_job(job)
                if job.status in ("queued", "running"):
                    job.status, job.finished = "cancelled", time.time()
                    if self.storage_error is None:
                        try:
                            self._persist(job)
                        except JobStoreError:
                            pass  # Cleanup must still reap workers after a disk failure.
            self.pending.clear()
        self.thread.join(timeout=2)
        for job in jobs:
            # The scheduler can finish reaping while join() releases the GIL.
            # Keep the owned process reference and clear only that same process.
            process = job.process
            if process is not None:
                process.join(timeout=0.5)
                if not process.is_alive():
                    with self.lock:
                        if job.process is process:
                            job.process = None
                            if job.events is not None:
                                job.events.close()

        if self.thread.is_alive():
            raise JobStoreError("scheduler cleanup incomplete; job store remains owned")
        if self.store is not None:
            self.store.close()
            self.store = None

    # -- scheduler
    def _running_workers(self):
        # A result or cancellation does not release CPU allowance until its worker exits.
        return sum(
            j.workers
            for j in self.jobs.values()
            if j.process is not None and (j.status == "running" or j.process.is_alive())
        )

    def _loop(self):
        try:
            self._schedule()
        except JobStoreError:
            pass  # _persist has already failed closed and stopped owned workers.

    def _schedule(self):
        while not self.stopped.is_set():
            with self.lock:
                while self.pending:
                    job = self.jobs[self.pending[0]]
                    if self._running_workers() + job.workers > self.max_workers:
                        break
                    self.pending.pop(0)
                    self._start(job)
                running = [j for j in self.jobs.values() if j.process is not None]
            for job in running:
                self._drain(job)
            time.sleep(0.02)

    def _start(self, job):
        job.events = self.ctx.Queue()
        job.group_ready = self.ctx.Event()
        params = dict(job.params)
        binary_env = {
            "routing": "PATHOPT_ROUTING_BIN",
            "rcpsp": "PATHOPT_PROJECT_BIN",
            "jobshop": "PATHOPT_JOBSHOP_BIN",
            "knapsack": "PATHOPT_KNAPSACK_BIN",
        }
        if job.family in binary_env:
            params["executable"] = os.environ.get(binary_env[job.family])
        job.monotonic_started = time.monotonic()
        job.process = self.ctx.Process(
            target=_child,
            args=(
                job.family,
                job.text,
                params,
                job.seconds,
                job.workers,
                job.seed,
                job.events,
                job.monotonic_started,
                job.group_ready,
            ),
            daemon=True,
        )
        job.status, job.started = "running", time.time()
        try:
            job.process.start()
        except Exception as exc:
            job.status, job.finished = "failed", time.time()
            job.error = "worker start failed: " + type(exc).__name__ + ": " + str(exc)
            job.process = None
            job.text = ""
            job.events.close()
        self._persist(job)

    def _drain(self, job):
        while job.status == "running":
            try:
                event = job.events.get_nowait()
            except queue.Empty, OSError, ValueError:
                break
            with self.lock:
                if job.status != "running":
                    continue
                if event["type"] == "incumbent":
                    job.trace.append({"seconds": event["seconds"], "objective": event["objective"]})
                    job.incumbent = event.get("solution")
                elif event["type"] == "done":
                    job.result = {k: v for k, v in event.items() if k not in ("type",)}
                    job.status, job.finished = "completed", time.time()
                elif event["type"] == "error":
                    job.error = event["error"]
                    job.status, job.finished = "failed", time.time()
                self._persist(job)
        with self.lock:
            overdue = (
                job.status == "running"
                and time.monotonic() - job.monotonic_started > job.seconds + self.grace
            )
            if overdue:
                self._stop_job(job)
                job.error = "job exceeded its time limit plus grace period and was stopped"
                job.status, job.finished = "failed", time.time()
                self._persist(job)
            process = job.process
            if process is None:
                return
            if not process.is_alive():
                if job.status == "running":
                    self._stop_job(job)
                    job.status, job.finished = "failed", time.time()
                    job.error = "worker exited without reporting a result"
                    self._persist(job)
                process.join(timeout=0)
                job.process = None
                job.events.close()
                job.text = ""  # release instance memory; results stay available


# ----------------------------------------------------------------------------- HTTP


def make_handler(manager, token=None):
    class Handler(BaseHTTPRequestHandler):
        server_version = "pathopt-service/" + API_VERSION

        def log_message(self, *args):  # keep request logs out of stderr by default
            pass

        def _send(self, code, payload):
            body = json.dumps(payload, allow_nan=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _authorized(self):
            if not token:
                return True
            supplied = self.headers.get("Authorization", "")
            ok = hmac.compare_digest(supplied.encode(), ("Bearer " + token).encode())
            if not ok:
                self._send(401, {"error": "unauthorized"})
            return ok

        def _parts(self):
            parts = [p for p in self.path.split("?")[0].split("/") if p]
            if not parts or parts[0] != API_VERSION:
                return None
            return parts[1:]

        def do_GET(self):
            if not self._authorized():
                return
            parts = self._parts()
            if parts == ["health"]:
                return self._send(
                    503 if manager.stopped.is_set() else 200,
                    {
                        "status": "storage_failed"
                        if manager.storage_error
                        else "closed"
                        if manager.stopped.is_set()
                        else "ok",
                        "max_workers": manager.max_workers,
                        "durable_jobs": manager.store is not None,
                    },
                )
            if parts == ["families"]:
                return self._send(
                    200,
                    {
                        name: {
                            "sense": f.sense,
                            "formats": f.formats,
                            "description": f.description,
                            "parameters": f.parameters,
                        }
                        for name, f in FAMILIES.items()
                    },
                )
            if parts == ["jobs"]:
                with manager.lock:
                    return self._send(200, [j.view() for j in manager.jobs.values()])
            if parts and len(parts) in (2, 3) and parts[0] == "jobs":
                job = manager.get(parts[1])
                if job is None:
                    return self._send(404, {"error": "no such job"})
                with manager.lock:
                    return self._send(200, job.view(solution=len(parts) == 3 and parts[2] == "solution"))
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._authorized():
                return
            if self._parts() != ["jobs"]:
                return self._send(404, {"error": "not found"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._send(400, {"error": "invalid Content-Length"})
            if length <= 0 or length > MAX_BODY:
                return self._send(413, {"error": "request body missing or too large"})
            try:
                body = json.loads(self.rfile.read(length))
                job = manager.submit(body if isinstance(body, dict) else {})
            except JobStoreError:
                return self._send(503, {"error": "job store unavailable"})
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            return self._send(202, {"id": job.id, "status": job.status})

        def do_DELETE(self):
            if not self._authorized():
                return
            parts = self._parts()
            if not parts or len(parts) != 2 or parts[0] != "jobs":
                return self._send(404, {"error": "not found"})
            try:
                job = manager.cancel(parts[1])
            except JobStoreError:
                return self._send(503, {"error": "job store unavailable"})
            if job is None:
                return self._send(404, {"error": "no such job"})
            return self._send(200, {"id": job.id, "status": job.status})

    return Handler


def serve(host="127.0.0.1", port=8765, max_workers=None, max_seconds=3600.0, token=None, job_store=None):
    manager = JobManager(max_workers=max_workers, max_seconds=max_seconds, job_store=job_store)
    try:
        server = ThreadingHTTPServer(
            (host, port), make_handler(manager, token or os.environ.get("PATHOPT_SERVICE_TOKEN"))
        )
    except BaseException:
        manager.close()
        raise
    return server, manager


# ----------------------------------------------------------------------------- client


class Client:
    """Minimal synchronous client for the job API."""

    def __init__(self, url, token=None, timeout=30):
        self.url = url.rstrip("/") + "/" + API_VERSION
        self.token = token
        self.timeout = timeout

    def _call(self, method, path, payload=None):
        import urllib.error
        import urllib.request

        data = json.dumps(payload).encode() if payload is not None else None
        request = urllib.request.Request(self.url + path, data=data, method=method)
        request.add_header("Content-Type", "application/json")
        if self.token:
            request.add_header("Authorization", "Bearer " + self.token)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"{exc.code}: {exc.read().decode()[:500]}") from None

    def families(self):
        return self._call("GET", "/families")

    def submit(self, family, instance, seconds=10, workers=1, seed=0, **parameters):
        body = {"family": family, "instance": instance, "seconds": seconds, "workers": workers, "seed": seed}
        if parameters:
            body["parameters"] = parameters
        return self._call("POST", "/jobs", body)["id"]

    def job(self, job_id, solution=False):
        return self._call("GET", f"/jobs/{job_id}" + ("/solution" if solution else ""))

    def cancel(self, job_id):
        return self._call("DELETE", f"/jobs/{job_id}")

    def wait(self, job_id, poll=0.2, timeout=None):
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            view = self.job(job_id)
            if view["status"] not in ("queued", "running"):
                return self.job(job_id, solution=True)
            if deadline is not None and time.monotonic() > deadline:
                raise TimeoutError(job_id)
            time.sleep(poll)
