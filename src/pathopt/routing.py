"""Vehicle routing (TSP / CVRP / CVRPTW) with a native route generator and an exact route-bank master.

PATH loop for routing:

1. ``pathopt-routing`` (Rust) runs parallel ruin-and-recreate search from the current incumbent and
   returns its best solution plus a bounded pool of distinct feasible routes.
2. Every route is independently revalidated here and admitted to the route bank (one entry per customer
   set, keeping the cheapest validated order).
3. An exact set-partitioning master (CP-SAT) recombines bank routes from different workers and rounds;
   its optimum is a proof only for the restricted bank (``proof_scope="bank"``), never for the instance.
4. The better of the generator and master solutions becomes the next round's starting point.

Distances are integers. Readers follow the published conventions: TSPLIB nearest-integer Euclidean
distances for CVRP/TSP and DIMACS one-decimal truncation (scaled by 10) for VRPTW.
"""

from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

import numpy as np
from ortools.sat.python import cp_model

from .budget import Budget
from .errors import BudgetExpired, ConfigurationError, ValidationError
from .native_process import json_request


@dataclass(frozen=True)
class RoutingModel:
    name: str
    dist: np.ndarray  # (n, n) int64, node 0 is the depot
    demand: np.ndarray  # (n,) int64
    capacity: int
    max_vehicles: int
    ready: np.ndarray | None = None
    due: np.ndarray | None = None
    service: np.ndarray | None = None
    scale: int = 1  # reported objective = distance / scale
    kind: str = "CVRP"

    def __post_init__(self):
        # Own immutable integer arrays; a caller must not alter distances/rules during a solve.
        for key in ("dist", "demand", "ready", "due", "service"):
            value = getattr(self, key)
            if value is None:
                continue
            array = np.asarray(value)
            if array.dtype.kind not in "iu" or (array.size and (array.min() < 0 or array.max() > 2**60)):
                raise ValueError("routing arrays must contain bounded nonnegative integers")
            array = np.array(array, dtype=np.int64, copy=True)
            owned = np.frombuffer(array.tobytes(), dtype=np.int64).reshape(array.shape)
            object.__setattr__(self, key, owned)
        for key in ("capacity", "max_vehicles", "scale"):
            value = getattr(self, key)
            if (
                isinstance(value, (bool, np.bool_))
                or not isinstance(value, (int, np.integer))
                or not 0 < value <= 2**60
            ):
                raise ValueError("capacity, fleet and scale must be positive bounded integers")
            object.__setattr__(self, key, int(value))
        n = self.dist.shape[0] if self.dist.ndim else 0
        if self.dist.shape != (n, n) or n < 2 or self.demand.shape != (n,):
            raise ValueError("inconsistent routing dimensions")
        if self.demand[0] != 0 or np.any(np.diag(self.dist) != 0):
            raise ValueError("depot demand and distance diagonal must be zero")
        if (self.demand > self.capacity).any() or sum(map(int, self.demand)) > 2**60:
            raise ValueError("customer demand exceeds capacity or integer envelope")
        tw = [self.ready, self.due, self.service]
        if any(v is not None for v in tw) and any(v is None or v.shape != (n,) for v in tw):
            raise ValueError("time windows need ready, due and service for every node")
        if self.ready is not None and np.any(self.ready > self.due):
            raise ValueError("time-window opening must not exceed closing")
        # Match the native distance envelope and bound additions in route schedules.
        if int(self.dist.max()) > ((2**63 - 1) // 8) // (4 * n):
            raise ValueError("distance arithmetic exceeds native envelope")
        if (
            self.service is not None
            and int(self.ready.max()) + sum(map(int, self.service)) + 2 * n * int(self.dist.max()) > 2**60
        ):
            raise ValueError("route time arithmetic exceeds supported envelope")

    @property
    def n(self):
        return self.dist.shape[0]

    @property
    def has_time_windows(self):
        return self.ready is not None

    def route_distance(self, route):
        d = self.dist
        prev, total = 0, 0
        for v in route:
            total += int(d[prev, v])
            prev = v
        return total + int(d[prev, 0])

    def route_errors(self, route):
        if not route:
            return "empty route"
        if any(
            isinstance(v, (bool, np.bool_)) or not isinstance(v, (int, np.integer)) or not 0 < v < self.n
            for v in route
        ) or len(set(route)) != len(route):
            return "invalid or repeated customer"
        if sum(int(self.demand[v]) for v in route) > self.capacity:
            return "capacity exceeded"
        if self.has_time_windows:
            prev, t = 0, int(self.ready[0])
            for v in route:
                t = max(t + int(self.service[prev]) + int(self.dist[prev, v]), int(self.ready[v]))
                if t > int(self.due[v]):
                    return f"time window of customer {v} violated"
                prev = v
            if t + int(self.service[prev]) + int(self.dist[prev, 0]) > int(self.due[0]):
                return "depot closes before return"
        return None

    def evaluate(self, routes):
        """Independent full validation; returns the total integer distance or raises."""
        routes = [list(r) for r in routes if len(r)]
        if any(
            isinstance(v, (bool, np.bool_)) or not isinstance(v, (int, np.integer)) for r in routes for v in r
        ):
            raise ValidationError("customer identifiers must be integers; no coercion is performed")
        routes = [[int(v) for v in r] for r in routes]
        seen = [v for r in routes for v in r]
        if sorted(seen) != list(range(1, self.n)):
            raise ValidationError("every customer must be visited exactly once")
        if len(routes) > self.max_vehicles:
            raise ValidationError("fleet limit exceeded")
        for r in routes:
            error = self.route_errors(r)
            if error:
                raise ValidationError(error)
        return sum(self.route_distance(r) for r in routes)

    def request(self):
        payload = {
            "schema_version": 1,
            "n": self.n,
            "dist": self.dist.reshape(-1).tolist(),
            "demand": self.demand.tolist(),
            "capacity": int(self.capacity),
            "max_vehicles": int(self.max_vehicles),
        }
        if self.has_time_windows:
            payload |= {
                "ready": self.ready.tolist(),
                "due": self.due.tolist(),
                "service": self.service.tolist(),
            }
        return payload


# ----------------------------------------------------------------------------- readers


def _sections(path):
    header, sections, current = {}, {}, None
    for raw in Path(path).read_text().splitlines():
        line = raw.strip()
        if not line or line == "EOF":
            continue
        if ":" in line and not line[0].isdigit() and not line.endswith("SECTION"):
            key, value = line.split(":", 1)
            header[key.strip().upper()] = value.strip().strip('"')
            current = None
        elif line.upper().endswith("SECTION"):
            current = line.split()[0].upper()
            sections[current] = []
        elif current:
            sections[current].append(line.split())
    return header, sections


def _indexed_rows(sections, name, n):
    rows = sections[name]
    ids = [_integer_token(r[0]) for r in rows]
    if sorted(ids) != list(range(1, n + 1)):
        raise ValueError("routing section must contain each node identifier exactly once")
    return [r for _, r in sorted(zip(ids, rows))]


def read_vrplib(path, *, kind=None):
    """Read a VRPLIB CVRP, VRPTW or TSP instance (EUC_2D / EXPLICIT FULL_MATRIX)."""
    header, sec = _sections(path)
    kind = (kind or header.get("TYPE", "CVRP")).upper()
    n = int(header["DIMENSION"])
    vrptw = "TIME_WINDOW_SECTION" in sec
    weight_type = header.get("EDGE_WEIGHT_TYPE", "EUC_2D").upper()
    if weight_type in ("EUC_2D", "CEIL_2D"):
        xy = np.array(
            [[float(r[1]), float(r[2])] for r in _indexed_rows(sec, "NODE_COORD_SECTION", n)], dtype=float
        )
        if xy.shape != (n, 2) or not np.isfinite(xy).all():
            raise ValueError("coordinate count differs from DIMENSION")
        raw = np.sqrt(((xy[:, None, :] - xy[None, :, :]) ** 2).sum(-1))
        if not np.isfinite(raw).all() or raw.max() * (10 if vrptw else 1) > 2**60:
            raise ValueError("coordinate distance exceeds the supported envelope")
        if vrptw:
            dist = np.floor(raw * 10 + 1e-9).astype(np.int64)
        elif weight_type == "CEIL_2D":
            dist = np.ceil(raw - 1e-9).astype(np.int64)
        else:
            dist = np.floor(raw + 0.5).astype(np.int64)
    elif header.get("EDGE_WEIGHT_FORMAT") == "FULL_MATRIX":
        values = [_integer_token(v) for row in sec["EDGE_WEIGHT_SECTION"] for v in row]
        dist = np.array(values, dtype=np.int64).reshape(n, n)
    else:
        raise ValueError("unsupported edge weight specification")
    # TSPLIB uses diagonal sentinels in some explicit ATSP matrices; self-arcs are unused.
    np.fill_diagonal(dist, 0)
    scale = 10 if vrptw else 1
    demand = (
        np.array([int(r[1]) for r in _indexed_rows(sec, "DEMAND_SECTION", n)], dtype=np.int64)
        if "DEMAND_SECTION" in sec
        else np.zeros(n, dtype=np.int64)
    )
    capacity = int(header.get("CAPACITY", max(1, int(demand.sum()))))
    if kind in ("TSP", "ATSP"):
        vehicles = 1
        capacity = max(1, int(demand.sum()))
    else:
        vehicles = int(header.get("VEHICLES", n - 1))
    ready = due = service = None
    if vrptw:
        tw = np.array(
            [[int(r[1]), int(r[2])] for r in _indexed_rows(sec, "TIME_WINDOW_SECTION", n)], dtype=np.int64
        )
        ready, due = tw[:, 0] * 10, tw[:, 1] * 10
        if "SERVICE_TIME_SECTION" in sec:
            service = (
                np.array([int(r[1]) for r in _indexed_rows(sec, "SERVICE_TIME_SECTION", n)], dtype=np.int64)
                * 10
            )
        else:
            service = np.full(n, int(header.get("SERVICE_TIME", 0)) * 10, dtype=np.int64)
            service[0] = 0
    depot = int(sec.get("DEPOT_SECTION", [["1"]])[0][0])
    if depot != 1:
        raise ValueError("only node 1 as depot is supported")
    return RoutingModel(
        name=header.get("NAME", Path(path).stem),
        dist=dist,
        demand=demand,
        capacity=capacity,
        max_vehicles=vehicles,
        ready=ready,
        due=due,
        service=service,
        scale=scale,
        kind=kind,
    )


def _integer_token(value):
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("nonnumeric integer routing field") from exc
    if not number.is_finite() or number != number.to_integral_value():
        raise ValueError("fractional/nonfinite integer routing field")
    return int(number)


def read_solomon(path):
    """Raw Solomon input; fixed header fleet bound and DIMACS tenth-distance objective."""
    lines = [line.split() for line in Path(path).read_text().splitlines() if line.strip()]
    fleet = None
    rows = []
    customer_section = False
    for line in lines[1:]:
        if line[0].upper() == "CUSTOMER":
            customer_section = True
            continue
        if not customer_section and len(line) == 2:
            try:
                fleet = tuple(_integer_token(v) for v in line)
            except ValueError:
                continue
        elif customer_section and len(line) == 7:
            try:
                index = _integer_token(line[0])
            except ValueError:
                continue  # column headers
            rows.append((index, *line[1:]))
    if fleet is None or len(rows) < 2 or sorted(r[0] for r in rows) != list(range(len(rows))):
        raise ValueError("invalid Solomon fleet or customer identifiers")
    rows.sort(key=lambda r: r[0])
    xy = np.array([[float(r[1]), float(r[2])] for r in rows])
    if not np.isfinite(xy).all():
        raise ValueError("nonfinite customer coordinates")
    distance = np.sqrt(((xy[:, None] - xy[None, :]) ** 2).sum(-1))
    if not np.isfinite(distance).all() or np.max(distance) * 10 > 2**50:
        raise ValueError("coordinate distance exceeds supported envelope")
    dist = np.floor(distance * 10 + 1e-9).astype(np.int64)
    raw_fields = [[_integer_token(v) for v in r[3:]] for r in rows]
    if any(v < 0 or v > 2**50 for row in raw_fields for v in row):
        raise ValueError("Solomon fields exceed the integer envelope")
    fields = np.array(
        [[q, opening * 10, closing * 10, service * 10] for q, opening, closing, service in raw_fields],
        dtype=np.int64,
    )
    return RoutingModel(
        Path(path).stem,
        dist,
        fields[:, 0],
        fleet[1],
        fleet[0],
        ready=fields[:, 1],
        due=fields[:, 2],
        service=fields[:, 3],
        scale=10,
        kind="VRPTW",
    )


def read_routing(path, *, kind=None):
    header, _ = _sections(path)
    if "DIMENSION" in header:
        model = read_vrplib(path)
    else:
        text = Path(path).read_text().upper()
        if "VEHICLE" not in text or "CUSTOMER" not in text:
            raise ValueError("unsupported routing input format")
        model = read_solomon(path)
    if kind is not None:
        actual = "VRPTW" if model.has_time_windows else model.kind
        requested = str(kind).upper().replace("CVRPTW", "VRPTW")
        if requested != actual:
            raise ValueError("declared routing kind differs from the input semantics")
    return model


def read_solution(path):
    routes, cost = [], None
    for line in Path(path).read_text().splitlines():
        if line.lower().startswith("route"):
            routes.append([int(v) for v in line.split(":", 1)[1].split()])
        elif line.lower().startswith("cost"):
            cost = float(line.split()[1])
    return routes, cost


# ----------------------------------------------------------------------------- route bank master


class RouteBank:
    def __init__(self, model, limit=30_000):
        if type(limit) is not int or limit < 1:
            raise ConfigurationError("bank limit must be a positive integer")
        self.model, self.limit = model, limit
        self.routes = {}  # frozenset -> (cost, tuple(route))
        self.rejected = 0

    def add(self, route, cost=None):
        route = tuple(route)
        error = self.model.route_errors(route)
        true_cost = self.model.route_distance(route) if error is None else None
        if error is not None or (cost is not None and cost != true_cost):
            self.rejected += 1
            return False
        route = tuple(int(v) for v in route)
        key = frozenset(route)
        old = self.routes.get(key)
        if old is None or true_cost < old[0]:
            self.routes[key] = (true_cost, route)
            return True
        return False

    def trim(self, protected):
        if len(self.routes) <= self.limit:
            return
        keep = {frozenset(r) for r in protected}
        # drop routes with the worst cost per customer, never the incumbent's routes
        ranked = sorted(self.routes.items(), key=lambda kv: kv[1][0] / len(kv[0]))
        if len(keep) > self.limit:
            raise ConfigurationError("bank limit cannot retain all protected incumbent routes")
        survivors = {k: self.routes[k] for k in keep if k in self.routes}
        for k, value in ranked:
            if len(survivors) >= self.limit:
                break
            survivors.setdefault(k, value)
        for k in keep:
            if k in self.routes:
                survivors[k] = self.routes[k]
        self.routes = survivors

    def master(self, incumbent, seconds, workers, seed, cover=True):
        """Exact selection over the bank; returns (routes, cost, proven_for_bank).

        ``cover=True`` solves set covering (each customer at least once) and then deletes duplicate
        visits, keeping each customer where removing it saves least; every repaired route is revalidated
        and the result is only used if the independent evaluator accepts it. Covering admits more
        recombinations than exact partitioning; the partitioning optimum is the bank proof scope.
        """
        started = time.monotonic()
        items = self.reduced_columns(incumbent, cover)
        complete_bank = len(items) == len(self.routes)
        m = cp_model.CpModel()
        x = [m.new_bool_var(f"r{i}") for i in range(len(items))]
        cover_of = [[] for _ in range(self.model.n)]
        for i, (_, route) in enumerate(items):
            for v in route:
                cover_of[v].append(x[i])
        for v in range(1, self.model.n):
            if cover:
                m.add_bool_or(cover_of[v])
            else:
                m.add_exactly_one(cover_of[v])
        m.add(sum(x) <= self.model.max_vehicles)
        m.minimize(sum(c * xi for (c, _), xi in zip(items, x)))
        chosen = {frozenset(r) for r in incumbent}
        for (_, route), xi in zip(items, x):
            m.add_hint(xi, int(frozenset(route) in chosen))
        seconds -= time.monotonic() - started
        if seconds <= 0:
            return None, None, False
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = seconds
        solver.parameters.num_search_workers = max(1, workers)
        solver.parameters.random_seed = seed % (2**31)
        status = solver.solve(m)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return None, None, False
        routes = [list(route) for (_, route), xi in zip(items, x) if solver.value(xi)]
        if cover:
            routes = self.remove_duplicates(routes)
            if routes is None:
                return None, None, False
        try:
            cost = self.model.evaluate(routes)
        except ValidationError:
            return None, None, False
        return routes, cost, status == cp_model.OPTIMAL and not cover and complete_bank

    def reduced_columns(self, incumbent, cover, keep=None):
        """Priced column subset: the incumbent's routes plus the routes with the lowest reduced cost.

        Duals are approximated from the incumbent: each customer carries its share of its route's cost,
        proportional to its removal saving. This is a pricing heuristic for choosing columns; the
        restricted master is exact over the subset actually given to the integer solver.
        """
        items = list(self.routes.values())
        keep = keep or max(1500, 6 * self.model.n)
        if len(items) <= keep:
            return items
        d = self.model.dist
        dual = np.zeros(self.model.n)
        for route in incumbent:
            tour = [0, *route, 0]
            saving = np.array(
                [
                    d[tour[i - 1], tour[i]] + d[tour[i], tour[i + 1]] - d[tour[i - 1], tour[i + 1]]
                    for i in range(1, len(tour) - 1)
                ],
                dtype=float,
            )
            total = saving.sum()
            weights = saving / total if total > 0 else np.full(len(route), 1 / len(route))
            dual[route] = weights * self.model.route_distance(route)
        reduced = np.array([c - dual[list(route)].sum() for c, route in items])
        order = np.argsort(reduced, kind="stable")[:keep]
        chosen = {frozenset(r) for r in incumbent}
        picked = set(order.tolist()) | {i for i, (_, r) in enumerate(items) if frozenset(r) in chosen}
        return [items[i] for i in sorted(picked)]

    def remove_duplicates(self, routes):
        model = self.model
        where = {}
        for k, r in enumerate(routes):
            for v in r:
                where.setdefault(v, []).append(k)
        for v, ks in where.items():
            if len(ks) < 2:
                continue
            options = []
            for k in ks:
                r = routes[k]
                i = r.index(v)
                trimmed = r[:i] + r[i + 1 :]
                if trimmed and model.route_errors(trimmed) is not None:
                    continue
                saving = model.route_distance(r) - (model.route_distance(trimmed) if trimmed else 0)
                options.append((saving, k))
            if len(options) < len(ks) - 1:
                return None
            # keep v in the route where removal saves least; delete it everywhere else
            options.sort()
            keep = next((k for k in ks if k not in {k2 for _, k2 in options[-(len(ks) - 1) :]}), None)
            for k in ks:
                if k != keep:
                    routes[k] = [u for u in routes[k] if u != v]
        return [r for r in routes if r]


# ----------------------------------------------------------------------------- solve


@dataclass
class RoutingResult:
    routes: list
    distance: int
    objective: float
    proof_scope: str
    elapsed_s: float
    trace: list = field(default_factory=list)
    diagnostics: dict = field(default_factory=dict)


def executable_path(executable=None):
    executable = executable or os.environ.get("PATHOPT_ROUTING_BIN")
    if not executable or not Path(executable).is_file():
        raise ConfigurationError("build pathopt-routing and set PATHOPT_ROUTING_BIN or executable")
    return executable


def solve(
    model,
    seconds=60.0,
    *,
    workers=8,
    seed=0,
    initial=None,
    executable=None,
    on_incumbent=None,
    master=True,
    rounds=8,
    pool_limit=4000,
    bank_limit=30_000,
    temperature=(100.0, 1.0),
):
    """PATH routing: native generator rounds + exact route-bank master, all results revalidated."""
    started = time.monotonic()
    if not (
        not isinstance(seconds, bool)
        and isinstance(seconds, (int, float))
        and math.isfinite(seconds)
        and seconds > 0
    ):
        raise ConfigurationError("seconds must be finite and positive")
    executable = executable_path(executable)
    budget = Budget.seconds(seconds, workers)
    rng = np.random.default_rng(seed)
    base = model.request()
    bank = RouteBank(model, bank_limit)
    trace, diag = [], {"rounds": 0, "iterations": 0, "master_calls": 0, "master_improvements": 0}
    best_routes, best_cost, proof = None, None, "none"

    def improve(routes, cost, source):
        nonlocal best_routes, best_cost, proof
        if best_cost is None or cost < best_cost:
            best_routes, best_cost = [[int(v) for v in r] for r in routes], cost
            proof = "none"
            trace.append({"seconds": time.monotonic() - started, "distance": cost, "source": source})
            if on_incumbent:
                on_incumbent(time.monotonic() - started, [r.copy() for r in best_routes], cost)
            return True
        return False

    if initial is not None:
        improve(initial, model.evaluate(initial), "initial")
    # Annealing schedule of the published string-removal method: 100 -> 1 in reported distance units.
    t_start = temperature[0] * model.scale
    t_end = temperature[1] * model.scale
    slice_s = max(0.25, seconds / rounds)
    # Master schedule: one mid-run selection at half time and a reserved final selection over the whole
    # bank. Per-round selections are enabled only after a selection has produced a validated improvement.
    reserve = max(0.3, 0.08 * seconds) if master else 0.0
    first, mid_done, per_round, master_share = True, False, False, 0.15

    def run_master(limit):
        nonlocal proof
        bank.trim(best_routes)
        diag["master_calls"] += 1
        routes, cost, proven = bank.master(best_routes, limit, workers, int(rng.integers(2**31)))
        if routes is not None and improve(routes, cost, "master"):
            diag["master_improvements"] += 1
            proof = "bank" if proven else "none"
            return True
        return False

    while budget.remaining > 0.05:
        avail = budget.remaining - reserve
        if avail <= 0.05:
            break
        frac0 = (time.monotonic() - started) / seconds
        native_s = min(max(0.2, seconds / 20) if first else slice_s, avail)
        if per_round:
            native_s *= 1 - master_share
        frac1 = min(1.0, frac0 + native_s / seconds)
        request = base | {
            "routes": best_routes or [],
            "seed": int(rng.integers(2**63)),
            "workers": workers,
            "time_limit_ms": max(1, int(native_s * 1000)),
            "temperature_start": t_start * (t_end / t_start) ** frac0,
            "temperature_end": t_start * (t_end / t_start) ** frac1,
            "pool_limit": pool_limit,
        }
        try:
            response = json_request(executable, request, budget)
        except (BudgetExpired, ValidationError) as exc:  # deadline or native failure: keep the incumbent
            diag.setdefault("errors", []).append(type(exc).__name__ + ": " + str(exc)[:300])
            break
        if response.get("schema_version") != 1 or response.get("workers") != workers:
            raise ValidationError("unexpected native routing response")
        diag["rounds"] += 1
        diag["iterations"] += int(response["iterations"])
        if response["excess_vehicles"] == 0:
            routes = response["routes"]
            cost = model.evaluate(routes)
            if cost != response["distance"]:
                raise ValidationError("native routing distance disagrees with independent evaluator")
            improve(routes, cost, "native")
            for r in routes:
                bank.add(r)
        for route, cost in response["pool"]:
            bank.add(route, cost)
        first = False
        if not master or best_routes is None:
            continue
        elapsed = (time.monotonic() - started) / seconds
        if per_round:
            limit = min(budget.remaining - reserve, slice_s * master_share)
            if limit > 0.05:
                if run_master(limit):
                    master_share = min(0.3, master_share * 1.5)
                else:
                    master_share = max(0.05, master_share * 0.7)
        elif not mid_done and elapsed >= 0.5:
            mid_done = True
            limit = min(budget.remaining - reserve, 0.08 * seconds)
            if limit > 0.05:
                per_round = run_master(limit)
    if master and best_routes is not None and budget.remaining > 0.05:
        run_master(budget.remaining)
    diag["bank_size"] = len(bank.routes)
    diag["bank_rejected"] = bank.rejected
    if best_routes is None:
        raise ValidationError("no fleet-feasible routing solution found within the budget")
    return RoutingResult(
        routes=best_routes,
        distance=best_cost,
        objective=best_cost / model.scale,
        proof_scope=proof,
        elapsed_s=time.monotonic() - started,
        trace=trace,
        diagnostics=diag,
    )
