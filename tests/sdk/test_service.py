import threading
import time
from pathlib import Path

import pytest

from pathopt.service import Client, serve

BIN = Path(__file__).resolve().parents[2] / "native/pathopt-core/target/release/pathopt-routing"

VRP = """NAME : tiny
TYPE : CVRP
DIMENSION : 6
CAPACITY : 4
EDGE_WEIGHT_TYPE : EUC_2D
NODE_COORD_SECTION
1 0 0
2 10 0
3 10 10
4 0 10
5 -10 0
6 0 -10
DEMAND_SECTION
1 0
2 2
3 2
4 2
5 2
6 2
DEPOT_SECTION
1
-1
EOF
"""


@pytest.fixture
def service(monkeypatch):
    if not BIN.is_file():
        pytest.skip("build native routing executable")
    monkeypatch.setenv("PATHOPT_ROUTING_BIN", str(BIN))
    server, manager = serve("127.0.0.1", 0, max_workers=2, max_seconds=30, token="secret")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}", manager
    server.shutdown()
    manager.close()


def test_routing_job_returns_validated_solution(service):
    url, _ = service
    client = Client(url, token="secret")
    assert "routing" in client.families()
    job = client.wait(client.submit("routing", VRP, seconds=1.5, workers=1), timeout=60)
    assert job["status"] == "completed", job
    routes = job["solution"]["routes"]
    assert sorted(v for r in routes for v in r) == [1, 2, 3, 4, 5]
    assert job["trace"] and job["best_objective"] == min(t["objective"] for t in job["trace"])


def test_authentication_validation_admission_and_cancel(service):
    url, _ = service
    with pytest.raises(RuntimeError, match="401"):
        Client(url, token="wrong").families()
    client = Client(url, token="secret")
    with pytest.raises(RuntimeError, match="400"):
        client.submit("routing", VRP, seconds=1, workers=3)  # exceeds max_workers
    with pytest.raises(RuntimeError, match="400"):
        client.submit("routing", VRP, seconds=1, workers=1, executable="/bin/sh")
    first = client.submit("routing", VRP, seconds=20, workers=2)
    second = client.submit("routing", VRP, seconds=20, workers=1)
    time.sleep(1.0)
    assert client.job(first)["status"] == "running"
    assert client.job(second)["status"] == "queued"  # admission keeps total workers <= 2
    assert client.cancel(first)["status"] == "cancelled"
    deadline = time.monotonic() + 10
    while client.job(second)["status"] == "queued" and time.monotonic() < deadline:
        time.sleep(0.1)
    assert client.job(second)["status"] == "running"
    assert client.cancel(second)["status"] == "cancelled"


@pytest.mark.parametrize(
    "kwargs",
    [{"max_workers": 0}, {"max_workers": True}, {"max_seconds": float("inf")}, {"grace_seconds": -1}],
)
def test_service_rejects_invalid_execution_limits(kwargs):
    from pathopt.service import JobManager

    with pytest.raises(ValueError):
        JobManager(**kwargs)


def exit_without_result(*args):
    import os

    os._exit(17)


def test_dead_worker_fails_promptly_and_closed_manager_refuses_jobs(monkeypatch):
    import pathopt.service as module

    monkeypatch.setattr(module, "_child", exit_without_result)
    manager = module.JobManager(max_workers=1)
    try:
        job = manager.submit({"family": "routing", "instance": VRP, "seconds": 30})
        deadline = time.monotonic() + 5
        while job.status in ("queued", "running") and time.monotonic() < deadline:
            time.sleep(0.02)
        assert job.status == "failed" and "without reporting" in job.error
    finally:
        manager.close()
    with pytest.raises(ValueError):
        manager.submit({"family": "routing", "instance": VRP})


@pytest.mark.skipif(__import__("os").name != "posix", reason="POSIX process group contract")
def test_cancellation_stops_native_process_and_its_descendant(tmp_path, monkeypatch):
    import json, os, signal, sys
    from pathopt.service import JobManager

    record = tmp_path / "pids.json"
    program = tmp_path / "native"
    program.write_text(
        "#!"
        + sys.executable
        + "\nimport os,subprocess,sys,time,json\n"
        + "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'])\n"
        + "open("
        + repr(str(record))
        + ",'w').write(json.dumps([os.getpid(),p.pid]))\ntime.sleep(60)\n"
    )
    program.chmod(0o700)
    monkeypatch.setenv("PATHOPT_ROUTING_BIN", str(program))
    manager = JobManager(max_workers=1)
    pids = []

    def live(pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        stat = Path("/proc") / str(pid) / "stat"
        return not (stat.exists() and stat.read_text().split()[2] == "Z")

    try:
        job = manager.submit({"family": "routing", "instance": VRP, "seconds": 30})
        deadline = time.monotonic() + 7
        while not record.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert record.exists(), job.view()
        pids = json.loads(record.read_text())
        manager.cancel(job.id)
        deadline = time.monotonic() + 5
        while any(live(p) for p in pids) and time.monotonic() < deadline:
            time.sleep(0.02)
        assert not any(live(p) for p in pids)
    finally:
        manager.close()
        for pid in pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def test_interrupted_job_keeps_owned_validated_incumbent_snapshot():
    from pathopt.service import Job

    job = Job(
        "id",
        "routing",
        "",
        {},
        1,
        1,
        0,
        status="failed",
        trace=[{"seconds": 0.1, "objective": 9}],
        incumbent={"routes": [[1, 2]]},
    )
    view = job.view(solution=True)
    assert view["solution"] == {"routes": [[1, 2]]} and view["proof_scope"] == "none"
    view["solution"]["routes"][0].append(99)
    view["trace"][0]["objective"] = 0
    assert job.incumbent == {"routes": [[1, 2]]} and job.view()["best_objective"] == 9


@pytest.mark.parametrize("parameters", [{"master": "false"}, {"unknown": 1}, {"kind": 2}])
def test_service_rejects_ignored_or_coerced_parameters(parameters):
    from pathopt.service import JobManager

    manager = JobManager(max_workers=1)
    try:
        with pytest.raises(ValueError):
            manager.submit({"family": "routing", "instance": VRP, "parameters": parameters})
    finally:
        manager.close()


def exit_after_spawning_native(family, text, params, seconds, workers, seed, events, started, group_ready):
    import os, subprocess, sys

    if os.getpgrp() != os.getpid():
        os.setsid()
    group_ready.set()
    child = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(60)"])
    Path(text).write_text(str(child.pid))
    os._exit(17)


@pytest.mark.skipif(__import__("os").name != "posix", reason="POSIX process group contract")
def test_worker_crash_cleans_native_descendant_before_releasing_slot(tmp_path, monkeypatch):
    import os, signal
    import pathopt.service as module

    monkeypatch.setattr(module, "_child", exit_after_spawning_native)
    manager = module.JobManager(max_workers=1)
    record = tmp_path / "child-pid"
    pid = None
    try:
        job = manager.submit({"family": "routing", "instance": str(record), "seconds": 30})
        deadline = time.monotonic() + 5
        while job.status in ("queued", "running") and time.monotonic() < deadline:
            time.sleep(0.02)
        assert job.status == "failed" and record.exists()
        pid = int(record.read_text())
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            stat = Path("/proc") / str(pid) / "stat"
            if stat.exists() and stat.read_text().split()[2] == "Z":
                break
            time.sleep(0.02)
        else:
            pytest.fail("native descendant survived worker crash")
        assert manager._running_workers() == 0
    finally:
        manager.close()
        if pid is not None:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def test_close_tolerates_scheduler_reaping_during_join():
    import threading
    from types import SimpleNamespace
    from pathopt.service import JobManager

    manager = JobManager.__new__(JobManager)
    manager.stopped = threading.Event()
    manager.lock = threading.RLock()
    manager.pending = []
    manager.thread = SimpleNamespace(join=lambda **kwargs: None, is_alive=lambda: False)
    manager.store = None
    manager.storage_error = None
    job = SimpleNamespace(status="completed", group_ready=None, process=None, events=None)

    class ReapedDuringJoin:
        def is_alive(self):
            return False

        def join(self, **kwargs):
            # Deterministically reproduce the scheduler clearing the field while
            # the shutdown thread waits for its original process to finish.
            job.process = None

    job.process = ReapedDuringJoin()
    manager.jobs = {"test": job}
    manager.close()
    assert job.process is None and manager.stopped.is_set()


@pytest.mark.skipif(__import__("os").name != "posix", reason="POSIX process group contract")
def test_successfully_killed_process_group_is_not_signalled_twice(monkeypatch):
    import threading
    from types import SimpleNamespace
    from pathopt.service import JobManager
    import pathopt.service as module

    ready = threading.Event()
    ready.set()
    job = SimpleNamespace(process=SimpleNamespace(pid=12345), group_ready=ready, group_stopped=False)
    calls = []

    def killpg(pid, sig):
        if calls:
            raise PermissionError("stale group identifier must not be signalled again")
        calls.append(pid)

    monkeypatch.setattr(module.os, "killpg", killpg)
    JobManager._stop_job(job)
    JobManager._stop_job(job)
    assert calls == [12345] and job.group_stopped


@pytest.mark.parametrize(
    "family,text,parameters,objective",
    [
        ("knapsack", "3\n3 4 5\n4 5 10\n7\n", {}, 10),
        ("rcpsp", "3 1\n2\n2 1 1 3\n2 1 1 3\n1 2 0\n", {"strategy": "portfolio"}, 3),
    ],
)
def test_new_native_service_families_return_independently_validated_results(
    service, monkeypatch, family, text, parameters, objective
):
    root = Path(__file__).resolve().parents[2] / "native/pathopt-core/target/release"
    monkeypatch.setenv("PATHOPT_KNAPSACK_BIN", str(root / "pathopt-knapsack"))
    monkeypatch.setenv("PATHOPT_PROJECT_BIN", str(root / "pathopt-project"))
    url, _ = service
    client = Client(url, token="secret")
    assert family in client.families()
    job = client.wait(client.submit(family, text, seconds=3, workers=2, **parameters), timeout=30)
    assert job["status"] == "completed", job
    assert job["best_objective"] == objective and job["trace"]
    assert job["solver_status"] == "FEASIBLE"
    assert job["bound_scope"] == "global" and job["bound"] == objective
    assert job["bound_direction"] == ("upper" if family == "knapsack" else "lower")
    if family == "knapsack":
        from pathopt import KnapsackModel

        assert (
            KnapsackModel(weights=(3, 4, 5), values=(4, 5, 10), capacity=7).evaluate(
                job["solution"]["selected"]
            )
            == 10
        )
        assert job["proof_scope"] == "global"
    else:
        from pathopt import ProjectModel, Activity

        model = ProjectModel(
            activities=(
                Activity(id="0", duration=2, demands={"0": 1}),
                Activity(id="1", duration=2, demands={"0": 1}),
                Activity(id="2", duration=1, demands={"0": 2}),
            ),
            capacities={"0": 2},
            precedence=(("0", "2"), ("1", "2")),
        )
        assert model.evaluate(job["solution"]["starts"]) == 3


def test_rcpsp_service_rejects_unregistered_strategy_before_queue(service):
    url, _ = service
    client = Client(url, token="secret")
    for kwargs in ({"strategy": "arbitrary_code"}, {"format": "unsupported"}, {"executable": "/bin/sh"}):
        with pytest.raises(RuntimeError, match="400"):
            client.submit("rcpsp", "3 1", seconds=1, **kwargs)


@pytest.mark.parametrize("strategy", ["python", "blocks", "boundary"])
@pytest.mark.parametrize("format", ["taillard", "mode_json"])
def test_jobshop_service_validates_original_solution_and_scoped_bound(service, monkeypatch, strategy, format):
    from pathopt.jobshop_native import lower_bound
    from pathopt.schedule_templates import flexible_jobs

    root = Path(__file__).resolve().parents[2] / "native/pathopt-core/target/release"
    monkeypatch.setenv("PATHOPT_JOBSHOP_BIN", str(root / "pathopt-jobshop"))
    model = flexible_jobs([[[(0, 2)], [(1, 1)]], [[(1, 2)], [(0, 1)]]], 2)
    text = (
        model.model_dump_json()
        if format == "mode_json"
        else "nb_jobs nb_machines\n2 2 0 0 0 0\nTimes\n2 1\n2 1\nMachines\n1 2\n2 1\n"
    )
    url, _ = service
    client = Client(url, token="secret")
    job = client.wait(
        client.submit("jobshop", text, seconds=3, workers=2, strategy=strategy, format=format), timeout=30
    )
    assert job["status"] == "completed", job
    assert model.evaluate([tuple(point) for point in job["solution"]["points"]]) == 3
    assert job["best_objective"] == job["bound"] == lower_bound(model) == 3
    assert job["proof_scope"] == job["bound_scope"] == "global"
    assert job["bound_direction"] == "lower" and job["solver_status"] == "FEASIBLE"


def test_jobshop_service_refuses_variants_and_client_executables(service):
    from pathopt.schedule_templates import flexible_jobs

    url, _ = service
    client = Client(url, token="secret")
    model = flexible_jobs([[[(0, 2), (1, 2)]]], 2)
    for kwargs in ({"strategy": "unknown"}, {"format": "anything"}, {"executable": "/bin/sh"}):
        with pytest.raises(RuntimeError, match="400"):
            client.submit("jobshop", "opaque", seconds=1, **kwargs)
    job = client.wait(
        client.submit("jobshop", model.model_dump_json(), seconds=2, format="mode_json"), timeout=20
    )
    assert job["status"] == "failed" and "one mode" in job["error"]
    assert job["best_objective"] is None and "proof_scope" not in job


def test_cooperative_service_reports_complete_model_bound_beyond_machine_work_bound(service, monkeypatch):
    from pathopt.schedule_templates import flexible_jobs
    from pathopt.jobshop_native import lower_bound

    root = Path(__file__).resolve().parents[2] / "native/pathopt-core/target/release"
    monkeypatch.setenv("PATHOPT_JOBSHOP_BIN", str(root / "pathopt-jobshop"))
    model = flexible_jobs([[[(0, 2)], [(1, 2)]], [[(0, 2)], [(1, 2)]]], 2)
    assert lower_bound(model) == 4
    url, _ = service
    client = Client(url, token="secret")
    result = client.wait(
        client.submit(
            "jobshop",
            model.model_dump_json(),
            seconds=3,
            workers=2,
            format="mode_json",
            strategy="cooperative",
        ),
        timeout=30,
    )
    assert result["status"] == "completed", result
    assert model.evaluate([tuple(p) for p in result["solution"]["points"]]) == 6
    assert result["proof_scope"] == "global" and result["bound"] == 6
    assert result["diagnostics"]["cooperative_jobshop"]["proof_backend"] == "cpsat_complete_improvement_model"
