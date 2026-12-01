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
