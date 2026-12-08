"""Durable results are distinct from restarting a solver or trusting a new proof."""

import json
import os
import sqlite3
import subprocess
import sys
import threading

import pytest

from pathopt.job_store import JobStoreError, SQLiteJobStore
from pathopt.service import Client, Job, JobManager, serve


def fixture_job(status="running", result=None):
    return Job(
        id="1" * 32,
        family="jobshop",
        text="RAW-INSTANCE-NEVER-STORED",
        params={},
        seconds=2,
        workers=1,
        seed=0,
        status=status,
        trace=[{"seconds": 0.1, "objective": 6}],
        incumbent={"points": [[0, 0]]},
        result=result,
    )


def test_store_has_single_owner_and_new_file_is_private(tmp_path):
    path = tmp_path / "jobs.sqlite"
    manager = JobManager(max_workers=1, job_store=path)
    try:
        with pytest.raises(JobStoreError, match="locked"):
            JobManager(max_workers=1, job_store=path)
        if os.name == "posix":
            assert path.stat().st_mode & 0o777 == 0o600
    finally:
        manager.close()
    other = JobManager(max_workers=1, job_store=path)
    other.close()


def test_restart_marks_interrupted_work_failed_and_keeps_validated_incumbent(tmp_path):
    path = tmp_path / "jobs.sqlite"
    store = SQLiteJobStore(path)
    store.save(fixture_job())
    store.close()
    manager = JobManager(max_workers=1, job_store=path)
    try:
        job = manager.get("1" * 32)
        view = job.view(solution=True)
        assert view["status"] == "failed" and "restart interrupted" in view["error"]
        assert view["solution"] == {"points": [[0, 0]]} and view["proof_scope"] == "none"
        assert view["recovery"]["revalidated"] is False
        assert not manager.pending and job.process is None and job.text == ""
        view["solution"]["points"].append([99, 99])
        assert len(job.incumbent["points"]) == 1
    finally:
        manager.close()
    with sqlite3.connect(path) as conn:
        payload = conn.execute("SELECT payload FROM jobs").fetchone()[0]
    assert "RAW-INSTANCE-NEVER-STORED" not in payload
    assert "text" not in json.loads(payload)


def test_future_schema_and_corrupt_snapshot_are_not_silently_overwritten(tmp_path):
    path = tmp_path / "jobs.sqlite"
    store = SQLiteJobStore(path)
    store.save(fixture_job())
    store.close()
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE jobs SET payload='{}'")
    with pytest.raises(JobStoreError, match="checksum"):
        JobManager(max_workers=1, job_store=path)
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT payload FROM jobs").fetchone()[0] == "{}"
        conn.execute("PRAGMA user_version=999")
    with pytest.raises(JobStoreError, match="schema"):
        SQLiteJobStore(path)
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 999


def test_unrelated_database_is_refused(tmp_path):
    path = tmp_path / "other.sqlite"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE unrelated (value TEXT)")
    with pytest.raises(JobStoreError, match="unrelated"):
        SQLiteJobStore(path)
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == [
            ("unrelated",)
        ]


def test_committed_snapshot_survives_abrupt_owner_exit(tmp_path):
    path = tmp_path / "jobs.sqlite"
    code = """
import os,sys
from pathopt.job_store import SQLiteJobStore
from pathopt.service import Job
s=SQLiteJobStore(sys.argv[1])
s.save(Job('2'*32,'jobshop','never saved',{},2,1,0,status='queued'))
os._exit(7)
"""
    process = subprocess.run([sys.executable, "-c", code, str(path)], check=False, timeout=20)
    assert process.returncode == 7
    manager = JobManager(max_workers=1, job_store=path)
    try:
        assert manager.get("2" * 32).status == "failed"
    finally:
        manager.close()


def test_write_failure_rejects_new_work_and_keeps_last_validated_result(tmp_path, monkeypatch):
    manager = JobManager(max_workers=1, job_store=tmp_path / "jobs.sqlite")
    job = fixture_job(
        status="completed", result={"objective": 5, "solution": {"points": [[0, 1]]}, "proof_scope": "global"}
    )

    def fail(job):
        raise JobStoreError("simulated disk full")

    monkeypatch.setattr(manager.store, "save", fail)
    try:
        with manager.lock, pytest.raises(JobStoreError):
            manager._persist(job)
        view = job.view(solution=True)
        assert view["status"] == "failed" and view["proof_scope"] == "none"
        assert view["best_objective"] == 5 and view["solution"] == {"points": [[0, 1]]}
        assert manager.stopped.is_set() and manager.storage_error
        with pytest.raises(JobStoreError):
            manager.submit({"family": "jobshop", "instance": "not admitted"})
        assert not manager.jobs
    finally:
        manager.close()


def test_completed_no_solution_is_a_valid_durable_response(tmp_path):
    path = tmp_path / "jobs.sqlite"
    store = SQLiteJobStore(path)
    store.save(
        fixture_job(status="completed", result={"objective": None, "solution": None, "proof_scope": "none"})
    )
    store.close()
    manager = JobManager(max_workers=1, job_store=path)
    try:
        assert manager.get("1" * 32).view()["best_objective"] is None
    finally:
        manager.close()


def test_completed_http_result_survives_restart(tmp_path):
    from pathopt.schedule_templates import flexible_jobs

    model = flexible_jobs([[[(0, 2)], [(1, 2)]], [[(0, 2)], [(1, 2)]]], 2)
    path = tmp_path / "jobs.sqlite"
    server, manager = serve(port=0, max_workers=1, job_store=path, token="not-stored-token")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        client = Client(f"http://127.0.0.1:{server.server_port}", token="not-stored-token")
        job_id = client.submit("jobshop", model.model_dump_json(), seconds=2, format="mode_json")
        result = client.wait(job_id, timeout=20)
        assert result["status"] == "completed" and result["solution"]
    finally:
        server.shutdown()
        manager.close()
        server.server_close()
    second, recovered = serve(port=0, max_workers=1, job_store=path)
    thread = threading.Thread(target=second.serve_forever, daemon=True)
    thread.start()
    try:
        saved = Client(f"http://127.0.0.1:{second.server_port}").job(job_id, solution=True)
        assert saved["status"] == "completed"
        assert saved["solution"] == result["solution"] and saved["proof_scope"] == result["proof_scope"]
        assert saved["recovery"]["revalidated"] is False
        assert saved["parameters"] == {"format": "mode_json"}
    finally:
        second.shutdown()
        recovered.close()
        second.server_close()
    assert b"not-stored-token" not in path.read_bytes()


def test_storage_failure_is_503_and_failed_bind_releases_database(tmp_path, monkeypatch):
    server, manager = serve(port=0, max_workers=1, job_store=tmp_path / "jobs.sqlite")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:

        def fail(job):
            raise JobStoreError("simulated disk full")

        monkeypatch.setattr(manager.store, "save", fail)
        client = Client(f"http://127.0.0.1:{server.server_port}")
        with pytest.raises(RuntimeError, match="503"):
            client.submit("jobshop", "not admitted", seconds=1)
        with pytest.raises(RuntimeError, match="503"):
            client._call("GET", "/health")
        assert not manager.jobs
        other_path = tmp_path / "failed-bind.sqlite"
        with pytest.raises(OSError):
            serve(port=server.server_port, max_workers=1, job_store=other_path)
        store = SQLiteJobStore(other_path)
        store.close()
    finally:
        server.shutdown()
        manager.close()
        server.server_close()


def test_memory_like_filename_is_a_real_durable_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    store = SQLiteJobStore(":memory:")
    store.save(fixture_job())
    store.close()
    other = SQLiteJobStore(":memory:")
    try:
        assert len(other.load()) == 1
    finally:
        other.close()


def test_malformed_content_length_gets_a_json_error(tmp_path):
    import http.client

    server, manager = serve(port=0, max_workers=1, job_store=tmp_path / "jobs.sqlite")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    try:
        connection.request("POST", "/v1/jobs", body="{}", headers={"Content-Length": "invalid"})
        response = connection.getresponse()
        assert response.status == 400
        assert json.loads(response.read())["error"] == "invalid Content-Length"
        assert not manager.jobs
    finally:
        connection.close()
        server.shutdown()
        manager.close()
        server.server_close()


@pytest.mark.parametrize("family", [[], {}, 42, None])
def test_malformed_family_is_a_validation_error(family):
    manager = JobManager(max_workers=1)
    try:
        with pytest.raises(ValueError, match="unknown family"):
            manager.submit({"family": family, "instance": "not admitted"})
        assert not manager.jobs
    finally:
        manager.close()
