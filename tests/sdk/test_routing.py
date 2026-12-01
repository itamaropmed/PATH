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


def test_route_validation_does_not_truncate_fractional_customer_ids():
    m = random_model(4, 9, capacity=100)
    for bad in [[1.9, 2, 3], [True, 2, 3], ["1", 2, 3]]:
        with pytest.raises(ValidationError):
            m.evaluate([bad])
        assert not RouteBank(m).add(bad)
    assert m.evaluate([[np.int64(1), 2, 3]]) == m.evaluate([[1, 2, 3]])


def test_routing_model_owns_immutable_integer_rules():
    d = np.array([[0, 1], [1, 0]], dtype=np.int64)
    q = np.array([0, 1])
    m = RoutingModel("immutable", d, q, 2, 1)
    d[0, 1] = 99
    q[1] = 99
    assert m.evaluate([[1]]) == 2
    with pytest.raises(ValueError):
        m.dist.setflags(write=True)
    with pytest.raises(ValueError):
        RoutingModel("fractional", d.astype(float), np.array([0, 1]), 2, 1)
    with pytest.raises(ValueError):
        RoutingModel("badscale", d, np.array([0, 1]), 2, 1, scale=0)


def test_reduced_master_cannot_claim_an_all_bank_proof(monkeypatch):
    m = random_model(4, 9, capacity=100)
    bank = RouteBank(m)
    bank.add([1, 2, 3])
    bank.add([1])
    bank.add([2, 3])
    incumbent = [[1, 2, 3]]
    monkeypatch.setattr(bank, "reduced_columns", lambda *args: [bank.routes[frozenset([1, 2, 3])]])
    routes, cost, proven = bank.master(incumbent, 1, 1, 0, cover=False)
    assert routes and cost == m.evaluate(routes) and not proven


def test_callback_mutation_cannot_corrupt_routing_incumbent(routing_binary):
    m = random_model(7, 1, capacity=100)

    def mutate(elapsed, routes, cost):
        routes[0].append(999)

    result = solve(m, 1, workers=1, executable=routing_binary, on_incumbent=mutate)
    assert m.evaluate(result.routes) == result.distance


def test_raw_solomon_reader_uses_explicit_fixed_fleet_and_tenth_distances(tmp_path):
    from pathopt.routing import read_routing

    p = tmp_path / "renamed.txt"
    p.write_text(
        "C101\nVEHICLE\nNUMBER CAPACITY\n2 10\nCUSTOMER\nCUST NO. X Y DEMAND READY DUE SERVICE\n0 0 0 0 0 100 0\n1 1 1 2 0 50 1\n2 3 4 2 0 50 1\n"
    )
    m = read_routing(p)
    assert m.scale == 10 and m.max_vehicles == 2 and m.capacity == 10
    assert m.dist[0, 1] == 14 and m.service[1] == 10
    m.evaluate([[1, 2]])


def test_atsp_diagonal_sentinels_do_not_turn_into_multi_vehicle_problem(tmp_path):
    from pathopt.routing import read_routing

    p = tmp_path / "asymmetric"
    p.write_text(
        "NAME: tiny\nTYPE: ATSP\nDIMENSION: 3\nEDGE_WEIGHT_TYPE: EXPLICIT\nEDGE_WEIGHT_FORMAT: FULL_MATRIX\nEDGE_WEIGHT_SECTION\n999 1 5\n4 999 2\n3 7 999\nEOF\n"
    )
    m = read_routing(p)
    assert m.max_vehicles == 1 and m.dist[0, 0] == 0 and m.evaluate([[1, 2]]) == 6
    p.write_text(p.read_text().replace("999 1 5", "999 1.5 5"))
    with pytest.raises(ValueError, match="fractional"):
        read_routing(p)


def test_vrplib_sections_are_indexed_by_ids_not_file_row_order(tmp_path):
    p = tmp_path / "ids.vrp"
    p.write_text(
        "NAME: ids\nTYPE: CVRP\nDIMENSION: 3\nCAPACITY: 5\nNODE_COORD_SECTION\n2 3 0\n1 0 0\n3 0 4\nDEMAND_SECTION\n3 2\n1 0\n2 1\nDEPOT_SECTION\n1\n-1\nEOF\n"
    )
    m = read_vrplib(p)
    assert m.dist[0, 1] == 3 and m.dist[0, 2] == 4 and list(m.demand) == [0, 1, 2]
    p.write_text(p.read_text().replace("2 3 0", "3 3 0"))
    with pytest.raises(ValueError, match="identifier"):
        read_vrplib(p)
