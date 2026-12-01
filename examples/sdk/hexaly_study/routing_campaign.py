"""Matched routing comparisons (TSP / CVRP / CVRPTW): PATH, CP-SAT, OR-Tools routing, Hexaly, PyVRP.

Every observed solution is decoded to customer routes and scored by the independent SDK evaluator
(``RoutingModel.evaluate``); infeasible observations are counted, never scored. All methods start
cold from the same instance data with identical integer distances, wall-clock budget and workers.
Model construction is charged to each method. Observations after the budget are excluded.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import time
from pathlib import Path

from ortools.sat.python import cp_model

from pathopt.budget import Budget
from pathopt.errors import ValidationError
from pathopt.routing import read_solution, read_vrplib
from pathopt.routing import solve as path_solve


class Trace:
    def __init__(self, model, started):
        self.model, self.started = model, started
        self.events, self.best, self.solution, self.infeasible = [], None, None, 0
        self.solver_statistics = {}

    def record(self, routes, source):
        routes = [[int(v) for v in r] for r in routes if len(r)]
        try:
            value = self.model.evaluate(routes)
        except (ValidationError, ValueError, TypeError):
            self.infeasible += 1
            return
        if self.best is None or value < self.best:
            self.best, self.solution = value, routes
            self.events.append(
                {
                    "seconds": time.monotonic() - self.started,
                    "objective": value / self.model.scale,
                    "source": source,
                }
            )


def cpsat_routing(model, budget, trace, seed, neighbours=40):
    """CP-SAT multiple-circuit model; arcs restricted to each node's nearest neighbours when large."""
    n = model.n
    m = cp_model.CpModel()
    near = {}
    for i in range(n):
        order = sorted((j for j in range(n) if j != i), key=lambda j: model.dist[i, j])
        near[i] = set(order if n <= neighbours + 1 else order[:neighbours]) | ({0} if i else set(range(1, n)))
    arcs, lits = [], {}
    for i in range(n):
        for j in near[i]:
            if i != j and (i == 0 or j == 0 or i in near[j] or j in near[i]):
                lit = m.new_bool_var(f"x{i}_{j}")
                lits[i, j] = lit
                arcs.append((i, j, lit))
        budget.check()
    m.add_multiple_circuit(arcs)
    m.add(sum(lits[0, j] for j in range(1, n) if (0, j) in lits) <= model.max_vehicles)
    load = [m.new_int_var(0 if i == 0 else int(model.demand[i]), model.capacity, f"q{i}") for i in range(n)]
    for (i, j), lit in lits.items():
        if j != 0 and i != 0:
            m.add(load[j] >= load[i] + int(model.demand[j])).only_enforce_if(lit)
    if model.has_time_windows:
        t = [m.new_int_var(int(model.ready[i]), int(model.due[i]), f"t{i}") for i in range(n)]
        for (i, j), lit in lits.items():
            if j == 0:
                m.add(
                    t[i] + int(model.service[i]) + int(model.dist[i, 0]) <= int(model.due[0])
                ).only_enforce_if(lit)
            elif i == 0:
                m.add(t[j] >= int(model.ready[0]) + int(model.dist[0, j])).only_enforce_if(lit)
            else:
                m.add(t[j] >= t[i] + int(model.service[i]) + int(model.dist[i, j])).only_enforce_if(lit)
    m.minimize(sum(int(model.dist[i, j]) * lit for (i, j), lit in lits.items()))

    def decode(value):
        succ = {i: j for (i, j), lit in lits.items() if value(lit)}
        routes = []
        for j in range(1, n):
            if (0, j) in lits and value(lits[0, j]):
                route, v = [], j
                while v != 0 and len(route) < n:
                    route.append(v)
                    v = succ[v]
                routes.append(route)
        return routes

    class Observer(cp_model.CpSolverSolutionCallback):
        def on_solution_callback(self):
            trace.record(decode(self.value), "cp_sat_incumbent")

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(0.01, budget.remaining)
    solver.parameters.num_search_workers = budget.workers
    solver.parameters.random_seed = seed
    code = solver.solve(m, Observer())
    if code in (cp_model.FEASIBLE, cp_model.OPTIMAL):
        trace.record(decode(solver.value), "cp_sat_final")
    full = all(len(near[i]) >= n - 1 for i in range(n))
    return solver.status_name(code), "global" if code == cp_model.OPTIMAL and full else "none"


def ortools_routing(model, budget, trace, seed):
    """OR-Tools routing library (guided local search) with capacity and time dimensions."""
    from ortools.constraint_solver import pywrapcp, routing_enums_pb2

    n = model.n
    manager = pywrapcp.RoutingIndexManager(n, model.max_vehicles, 0)
    routing = pywrapcp.RoutingModel(manager)
    dist = model.dist

    def cost(a, b):
        return int(dist[manager.IndexToNode(a), manager.IndexToNode(b)])

    transit = routing.RegisterTransitCallback(cost)
    routing.SetArcCostEvaluatorOfAllVehicles(transit)
    demand = routing.RegisterUnaryTransitCallback(lambda a: int(model.demand[manager.IndexToNode(a)]))
    routing.AddDimensionWithVehicleCapacity(demand, 0, [model.capacity] * model.max_vehicles, True, "load")
    if model.has_time_windows:

        def travel(a, b):
            i, j = manager.IndexToNode(a), manager.IndexToNode(b)
            return int(model.service[i] + dist[i, j])

        time_cb = routing.RegisterTransitCallback(travel)
        horizon = int(model.due[0])
        routing.AddDimension(time_cb, horizon, horizon, False, "time")
        dim = routing.GetDimensionOrDie("time")
        for v in range(1, n):
            dim.CumulVar(manager.NodeToIndex(v)).SetRange(int(model.ready[v]), int(model.due[v]))
        for k in range(model.max_vehicles):
            dim.CumulVar(routing.Start(k)).SetRange(int(model.ready[0]), int(model.due[0]))
            dim.CumulVar(routing.End(k)).SetRange(int(model.ready[0]), int(model.due[0]))
    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
    params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    params.time_limit.FromMilliseconds(max(1, int(budget.remaining * 1000)))

    def decode(assignment):
        routes = []
        for k in range(model.max_vehicles):
            index, route = routing.Start(k), []
            index = assignment.Value(routing.NextVar(index))
            while not routing.IsEnd(index):
                route.append(manager.IndexToNode(index))
                index = assignment.Value(routing.NextVar(index))
            if route:
                routes.append(route)
        return routes

    def on_solution():
        routes = []
        for k in range(model.max_vehicles):
            index = routing.NextVar(routing.Start(k)).Value()
            route = []
            while not routing.IsEnd(index):
                route.append(manager.IndexToNode(index))
                index = routing.NextVar(index).Value()
            if route:
                routes.append(route)
        trace.record(routes, "ortools_incumbent")

    routing.AddAtSolutionCallback(on_solution)
    solution = routing.SolveWithParameters(params)
    if solution:
        trace.record(decode(solution), "ortools_final")
    return ("FEASIBLE" if solution else "NO_SOLUTION"), "none"


def hexaly_routing(model, budget, trace, seed):
    """Hexaly list-variable model following the published CVRP/CVRPTW templates (lateness first)."""
    import hexaly.optimizer as hx

    from .hexaly_backend import license_token

    with license_token(budget), hx.HexalyOptimizer() as opt:
        m = opt.model
        nc = model.n - 1
        trucks = min(model.max_vehicles, nc)
        seqs = [m.list(nc) for _ in range(trucks)]
        m.constraint(m.partition(seqs))
        dmat = m.array([[int(model.dist[i + 1, j + 1]) for j in range(nc)] for i in range(nc)])
        dstart = m.array([int(model.dist[0, j + 1]) for j in range(nc)])
        dend = m.array([int(model.dist[j + 1, 0]) for j in range(nc)])
        dem = m.array([int(model.demand[j + 1]) for j in range(nc)])
        lateness, distances = [], []
        tw = model.has_time_windows
        if tw:
            ready = m.array([int(model.ready[j + 1]) for j in range(nc)])
            due = m.array([int(model.due[j + 1]) for j in range(nc)])
            serv = m.array([int(model.service[j + 1]) for j in range(nc)])

        def vehicle(seq):
            # A function scope binds `seq` for the lambdas Hexaly evaluates while building.
            c = m.count(seq)
            m.constraint(m.sum(seq, m.lambda_function(lambda j: dem[j])) <= model.capacity)
            body = m.sum(m.range(1, c), m.lambda_function(lambda i: m.at(dmat, seq[i - 1], seq[i])))
            distances.append(body + m.iif(c > 0, dstart[seq[0]] + dend[seq[c - 1]], 0))
            if tw:
                end = m.array(
                    m.range(0, c),
                    m.lambda_function(
                        lambda i, prev: (
                            m.max(
                                ready[seq[i]],
                                m.iif(
                                    i == 0,
                                    int(model.ready[0]) + dstart[seq[0]],
                                    prev + m.at(dmat, seq[i - 1], seq[i]),
                                ),
                            )
                            + serv[seq[i]]
                        )
                    ),
                )
                home = m.iif(c > 0, end[c - 1] + dend[seq[c - 1]], 0)
                late = m.sum(
                    m.range(0, c), m.lambda_function(lambda i: m.max(0, end[i] - serv[seq[i]] - due[seq[i]]))
                )
                lateness.append(late + m.max(0, home - int(model.due[0])))

        for seq in seqs:
            budget.check()
            vehicle(seq)
        total = m.sum(distances)
        if tw:
            m.minimize(m.sum(lateness))
        m.minimize(total)
        m.close()

        def decode():
            return [[int(j) + 1 for j in seq.value] for seq in seqs]

        opt.param.seed = seed
        opt.param.nb_threads = budget.workers
        opt.param.verbosity = 0
        opt.param.time_limit = max(1, math.ceil(budget.remaining))
        opt.param.time_between_ticks = 1
        opt.param.iteration_between_ticks = 1000
        last = [0.0]

        def tick(optimizer, _):
            if budget.expired:
                optimizer.stop()
                return
            now = time.monotonic()
            if now - last[0] >= 0.05 and optimizer.solution.status in (
                hx.HxSolutionStatus.FEASIBLE,
                hx.HxSolutionStatus.OPTIMAL,
            ):
                trace.record(decode(), "hexaly_observation")
                last[0] = now

        opt.add_callback(hx.HxCallbackType.TIME_TICKED, tick)
        opt.add_callback(hx.HxCallbackType.ITERATION_TICKED, tick)
        opt.solve()
        trace.solver_statistics = {"iterations": int(opt.statistics.nb_iterations)}
        status = opt.solution.status
        if status in (hx.HxSolutionStatus.FEASIBLE, hx.HxSolutionStatus.OPTIMAL):
            trace.record(decode(), "hexaly_final")
        return status.name, "none"


def pyvrp_routing(model, budget, trace, seed):
    """PyVRP (single-threaded open-source reference; 0.14 uses iterated local search)."""
    import pyvrp
    from pyvrp.stop import MaxRuntime

    n = model.n
    clients = []
    for v in range(1, n):
        kw = {"delivery": [int(model.demand[v])]}
        if model.has_time_windows:
            kw |= {
                "tw_early": int(model.ready[v]),
                "tw_late": int(model.due[v]),
                "service_duration": int(model.service[v]),
            }
        clients.append(pyvrp.Client(location=v, **kw))
    depot = pyvrp.Depot(location=0)
    vtype = (
        pyvrp.VehicleType(
            num_available=model.max_vehicles,
            capacity=[model.capacity],
            tw_early=int(model.ready[0]),
            tw_late=int(model.due[0]),
        )
        if model.has_time_windows
        else pyvrp.VehicleType(num_available=model.max_vehicles, capacity=[model.capacity])
    )
    matrix = model.dist.astype("int64")
    data = pyvrp.ProblemData(
        locations=[pyvrp.Location(x=0, y=0) for _ in range(n)],
        clients=clients,
        depots=[depot],
        vehicle_types=[vtype],
        distance_matrices=[matrix],
        duration_matrices=[matrix],
    )

    result = pyvrp.solve(
        data,
        stop=MaxRuntime(max(0.01, budget.remaining - 0.05)),
        seed=seed,
        display=False,
        collect_stats=False,
    )
    routes = [[a.idx + CLIENT_OFFSET for a in r.schedule() if a.is_client()] for r in result.best.routes()]
    trace.record(routes, "pyvrp_final")
    return ("FEASIBLE" if result.best.is_feasible() else "INFEASIBLE"), "none"


CLIENT_OFFSET = 1  # ScheduledActivity.idx is the 0-based client index

METHODS = {
    "CP-SAT": cpsat_routing,
    "OR-Tools routing": ortools_routing,
    "Hexaly": hexaly_routing,
    "PyVRP": pyvrp_routing,
}


def trial(path, method, seconds, workers, seed, executable=None):
    started = time.monotonic()
    model = read_vrplib(path)
    budget = Budget.seconds(seconds - (time.monotonic() - started), workers)
    trace = Trace(model, started)
    status, proof, errors, diagnostics = "UNKNOWN", "none", [], {}
    try:
        if method in ("PATH", "PATH no-master"):
            res = path_solve(
                model,
                budget.remaining,
                workers=workers,
                seed=seed,
                executable=executable,
                master=method == "PATH",
                on_incumbent=lambda t, routes, cost: trace.record(routes, "path_incumbent"),
            )
            trace.record(res.routes, "path_final")
            status, proof, diagnostics = "FEASIBLE", res.proof_scope, res.diagnostics
        else:
            status, proof = METHODS[method](model, budget, trace, seed)
    except Exception as exc:  # noqa: BLE001 - every failure is retained in the trial row
        status = "ERROR"
        errors.append(type(exc).__name__ + ": " + str(exc)[:500])
    within = [e for e in trace.events if e["seconds"] <= seconds + 1e-9]
    bks = None
    solution = Path(str(path).replace(".vrp", ".sol"))
    if solution.exists():
        bks = read_solution(solution)[1]
    return {
        "family": model.kind,
        "instance": Path(path).name,
        "customers": model.n - 1,
        "method": method,
        "seed": seed,
        "workers": workers,
        "budget_s": seconds,
        "direction": "minimize",
        "status": status,
        "proof_scope": proof,
        "errors": errors,
        "objective_at_budget": within[-1]["objective"] if within else None,
        "bks": bks,
        "infeasible_observations": trace.infeasible,
        "trace": trace.events,
        "elapsed_s": time.monotonic() - started,
        "diagnostics": diagnostics,
        "solver_statistics": trace.solver_statistics,
        "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("manifest", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    config = json.loads(args.manifest.read_text())
    out = {"configuration": config, "trials": []}
    if args.output.exists():
        out = json.loads(args.output.read_text())
    done = {(t["instance"], t["method"], t["seed"], t["budget_s"]) for t in out["trials"]}
    methods = config["methods"]
    for seconds in config["seconds"]:
        for path in config["paths"]:
            for seed in config["seeds"]:
                k = seed % len(methods)
                for method in methods[k:] + methods[:k]:  # rotate execution order per seed
                    key = (Path(path).name, method, seed, seconds)
                    if key in done:
                        continue
                    row = trial(path, method, seconds, config["workers"], seed, config.get("executable"))
                    out["trials"].append(row)
                    args.output.write_text(json.dumps(out))
                    print(
                        row["instance"],
                        seconds,
                        method,
                        seed,
                        row["objective_at_budget"],
                        row["bks"],
                        row["status"],
                        row["errors"][:1],
                        flush=True,
                    )


if __name__ == "__main__":
    main()
