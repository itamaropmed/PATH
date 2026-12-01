import itertools
import random
from pathlib import Path

import numpy as np
import pytest

from pathopt.errors import ValidationError
from pathopt.routing import RouteBank, RoutingModel, read_vrplib, solve


@pytest.fixture
def routing_binary():
    p = Path(__file__).resolve().parents[2] / "native/pathopt-core/target/release/pathopt-routing"
    if not p.is_file():
        pytest.skip("build native routing executable")
    return str(p)


def random_model(n, seed, tw=False, capacity=6, vehicles=None):
    rng = random.Random(seed)
    xy = [(rng.randrange(100), rng.randrange(100)) for _ in range(n)]
    dist = np.array(
        [[int(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5) for b in xy] for a in xy], dtype=np.int64
    )
    demand = np.array([0] + [rng.randrange(1, 4) for _ in range(n - 1)], dtype=np.int64)
    kw = {}
    if tw:
        ready = np.array([0] + [rng.randrange(0, 150) for _ in range(n - 1)], dtype=np.int64)
        kw = {
            "ready": ready,
            "due": np.where(np.arange(n) == 0, 10_000, ready + 120),
            "service": np.where(np.arange(n) == 0, 0, 5),
        }
    return RoutingModel(
        name="t", dist=dist, demand=demand, capacity=capacity, max_vehicles=vehicles or n - 1, **kw
    )


def brute_force(model):
    """Exact optimum by enumerating customer orders and all feasible splits."""
    customers = list(range(1, model.n))
    best = None
    for perm in itertools.permutations(customers):
        for cuts in range(1 << (len(perm) - 1)):
            routes, cur = [], [perm[0]]
            for k, v in enumerate(perm[1:]):
                if cuts >> k & 1:
                    routes.append(cur)
                    cur = []
                cur.append(v)
            routes.append(cur)
            try:
                value = model.evaluate(routes)
            except ValidationError:
                continue
            best = value if best is None else min(best, value)
    return best


def test_evaluator_rejects_duplicates_capacity_time_windows_and_fleet():
    m = random_model(6, 1, tw=True, capacity=4, vehicles=2)
    with pytest.raises(ValidationError):
        m.evaluate([[1, 2, 3], [3, 4, 5]])
    with pytest.raises(ValidationError):
        m.evaluate([[1], [2], [3], [4, 5]])
    with pytest.raises(ValidationError):
        m.evaluate([[1, 2, 3, 4, 5]])


def test_reader_follows_dimacs_and_tsplib_distance_conventions(tmp_path):
    p = tmp_path / "a.vrp"
    p.write_text(
        "NAME : a\nTYPE : VRPTW\nDIMENSION : 3\nVEHICLES : 2\nCAPACITY : 10\nSERVICE_TIME : 1\n"
        "EDGE_WEIGHT_TYPE : EUC_2D\nNODE_COORD_SECTION\n1 0 0\n2 1 1\n3 3 4\nDEMAND_SECTION\n1 0\n2 1\n3 1\n"
        "TIME_WINDOW_SECTION\n1 0 100\n2 0 50\n3 0 50\nDEPOT_SECTION\n1\n-1\nEOF\n"
    )
    m = read_vrplib(p)
    assert m.has_time_windows and m.scale == 10
    assert int(m.dist[0, 1]) == 14  # sqrt(2) truncated to one decimal, in tenths
    assert int(m.dist[0, 2]) == 50 and int(m.service[1]) == 10 and int(m.due[0]) == 1000
    q = tmp_path / "b.vrp"
    q.write_text(
        "NAME : b\nTYPE : CVRP\nDIMENSION : 3\nCAPACITY : 10\nEDGE_WEIGHT_TYPE : EUC_2D\n"
        "NODE_COORD_SECTION\n1 0 0\n2 1 1\n3 3 4\nDEMAND_SECTION\n1 0\n2 1\n3 1\nDEPOT_SECTION\n1\n-1\nEOF\n"
    )
    c = read_vrplib(q)
    assert not c.has_time_windows and int(c.dist[0, 1]) == 1 and int(c.dist[1, 2]) == 4
    t = tmp_path / "c.vrp"
    t.write_text(q.read_text().replace("EUC_2D", "CEIL_2D"))
    d = read_vrplib(t)
    assert int(d.dist[0, 1]) == 2 and int(d.dist[0, 2]) == 5  # ceil(sqrt 2), exact 5 stays 5


def test_native_routing_reaches_tiny_exhaustive_optima(routing_binary):
    for seed, tw in [(2, False), (3, True), (4, False), (5, True)]:
        m = random_model(7, seed, tw=tw)
        result = solve(m, 1.0, workers=2, seed=seed, executable=routing_binary)
        assert m.evaluate(result.routes) == result.distance
        assert result.distance == brute_force(m)


def test_bank_master_never_worse_than_incumbent_and_rejects_forged_routes(routing_binary):
    m = random_model(12, 8, tw=True)
    result = solve(m, 1.0, workers=2, seed=1, executable=routing_binary)
    bank = RouteBank(m)
    for r in result.routes:
        assert bank.add(r)
    assert not bank.add(result.routes[0][::-1] + [result.routes[0][0]])  # repeated customer
    assert not bank.add(result.routes[0], cost=m.route_distance(result.routes[0]) - 1)  # wrong cost
    routes, cost, proven = bank.master(result.routes, 1.0, 2, 0, cover=False)
    assert cost <= result.distance and m.evaluate(routes) == cost and proven
