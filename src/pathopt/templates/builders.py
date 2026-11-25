"""Original small reference models. Replace finite enumeration with lazy domain operators at scale."""

from __future__ import annotations

import itertools
import math

from ..errors import ConfigurationError
from ..models import ConstraintSpec as C, KPISpec as K, ObjectiveSpec as O, PathCandidate as P, ProblemSpec


def problem(family, partitions, candidates, kpis, constraints=(), weights=None, features=None):
    if not candidates:
        raise ConfigurationError("template generated no candidates")
    if len(candidates) > 100_000:
        raise ConfigurationError("reference template domain exceeds 100,000 candidates; use a lazy adapter")
    usage_keys = {k for p in candidates for k in p.usage}
    capacities = [c.parameters["capacity"] for c in constraints if c.plugin == "capacity"]
    characteristics = {
        "partitions": len(partitions),
        "candidates": len(candidates),
        "resource_keys": len(usage_keys),
        "max_capacity": max(capacities, default=0),
        "min_capacity": min(capacities, default=0),
    }
    constraints = [c.model_copy(update={"parameterization": "instance"}) for c in constraints]
    return ProblemSpec(
        id=family,
        family=family,
        partitions=tuple(partitions),
        objective=O(kpis=tuple(kpis), weights=weights),
        constraints=tuple(constraints),
        data={"candidates": [x.model_dump(mode="json") for x in candidates]},
        features=features or characteristics,
    )


def capacity(key, value):
    return C(id="cap:" + key, plugin="capacity", parameters={"key": key, "capacity": value})


def knapsack(data):
    items = data["items"]
    if any(not isinstance(i.get("weight"), int) or i["weight"] < 0 for i in items):
        raise ConfigurationError("item weights must be nonnegative integers; no truncation is performed")
    candidates = []
    for item in items:
        for take in (0, 1):
            candidates.append(
                P(
                    partition=str(item["id"]),
                    tasks=(str(item["id"]),) if take else (),
                    usage={"weight": int(item["weight"]) * take},
                    metrics={"value": float(item["value"]) * take},
                    payload={"take": bool(take)},
                )
            )
    return problem(
        "knapsack",
        [str(x["id"]) for x in items],
        candidates,
        [K(id="value")],
        [capacity("weight", data["capacity"])],
    )


def assignment(data):
    jobs, agents = data["jobs"], data["agents"]
    cs = []
    for j in jobs:
        for a in agents:
            if a["id"] in j["costs"]:
                cs.append(
                    P(
                        partition=j["id"],
                        tasks=(j["id"],),
                        usage={a["id"]: j.get("load", 1)},
                        metrics={"cost": j["costs"][a["id"]]},
                        payload={"agent": a["id"]},
                    )
                )
    return problem(
        "assignment",
        [j["id"] for j in jobs],
        cs,
        [K(id="cost", role="penalty")],
        [capacity(a["id"], a.get("capacity", 1)) for a in agents],
    )


def scheduling(data):
    tasks, resources, horizon = data["tasks"], data["resources"], data["horizon"]
    if not isinstance(horizon, int) or not 1 <= horizon <= 200:
        raise ConfigurationError("reference scheduling horizon must be an integer in [1,200]")
    resource_ids = {r["id"] for r in resources}
    if len(resource_ids) != len(resources):
        raise ConfigurationError("resource ids must be unique")
    cs = []
    for t in tasks:
        if not set(t.get("eligible", resource_ids)) <= resource_ids:
            raise ConfigurationError("task refers to an undeclared resource")
        earliest, latest = t.get("earliest", 0), t.get("latest_end", horizon)
        if type(earliest) is not int or type(latest) is not int or not 0 <= earliest <= latest <= horizon:
            raise ConfigurationError("task window must lie within the integer planning horizon")
        duration = t["duration"]
        if not isinstance(duration, int) or not 1 <= duration <= horizon:
            raise ConfigurationError("task duration must be a positive integer within the horizon")
        if not t.get("mandatory", False):
            cs.append(
                P(partition=t["id"], metrics={"value": 0, "preference": 0}, payload={"scheduled": False})
            )
        for resource in t.get("eligible", [r["id"] for r in resources]):
            for start in range(
                t.get("earliest", 0), min(t.get("latest_end", horizon), horizon) - duration + 1
            ):
                usage = {f"{resource}:{s}": 1 for s in range(start, start + duration)}
                usage["load:" + resource] = 1
                cs.append(
                    P(
                        partition=t["id"],
                        tasks=(t["id"],),
                        usage=usage,
                        metrics={
                            "value": t.get("value", 1),
                            "preference": t.get("preferences", {}).get(resource, 0),
                        },
                        payload={
                            "scheduled": True,
                            "resource": resource,
                            "start": start,
                            "end": start + duration,
                            "duration": duration,
                        },
                    )
                )
    cons = [capacity(f"{r['id']}:{s}", r.get("capacity", 1)) for r in resources for s in range(horizon)]
    cons += [capacity("load:" + r["id"], r["max_tasks"]) for r in resources if "max_tasks" in r]
    return problem(
        "scheduling",
        [t["id"] for t in tasks],
        cs,
        [K(id="value"), K(id="preference", role="penalty")],
        cons,
        data.get("weights", {"value": 10, "preference": 1}),
    )


def rcpsp(data):
    tasks, horizon = data["tasks"], data["horizon"]
    if not isinstance(horizon, int) or not 1 <= horizon <= 100:
        raise ConfigurationError("reference RCPSP horizon must be in [1,100]")
    cs = []
    for t in tasks:
        modes = t.get("modes", [{"duration": t.get("duration"), "demands": t.get("demands", {})}])
        for mode, m in enumerate(modes):
            if not set(m["demands"]) <= set(data["capacities"]) or not set(m.get("nonrenewable", {})) <= set(
                data.get("budgets", {})
            ):
                raise ConfigurationError("mode refers to an undeclared resource or budget")
            duration = m["duration"]
            if not isinstance(duration, int) or not 1 <= duration <= horizon:
                raise ConfigurationError("positive integer mode duration required")
            for start in range(horizon - duration + 1):
                usage = {
                    f"{k}:{s}": n for k, n in m["demands"].items() for s in range(start, start + duration)
                }
                usage.update({"budget:" + k: n for k, n in m.get("nonrenewable", {}).items()})
                cs.append(
                    P(
                        partition=t["id"],
                        tasks=(t["id"],),
                        usage=usage,
                        payload={"start": start, "end": start + duration, "mode": mode},
                        metrics={},
                    )
                )
    ids = {t["id"] for t in tasks}
    if any(a not in ids or b not in ids for a, b in data.get("precedence", [])):
        raise ConfigurationError("precedence refers to an undeclared task")
    cons = [capacity(f"{r}:{s}", n) for r, n in data["capacities"].items() for s in range(horizon)]
    cons += [capacity("budget:" + r, n) for r, n in data.get("budgets", {}).items()]
    cons += [
        C(id=f"precedence:{a}:{b}", plugin="precedence", parameters={"before": a, "after": b})
        for a, b in data.get("precedence", [])
    ]
    return problem(
        "rcpsp",
        [t["id"] for t in tasks],
        cs,
        [K(id="makespan", role="penalty", scope="global", plugin="max_payload", parameters={"field": "end"})],
        cons,
    )


def job_shop(data):
    tasks, edges, machines = [], [], set()
    for j in data["jobs"]:
        previous = None
        for i, operation in enumerate(j["operations"]):
            key = j["id"] + ":" + str(i)
            machines.add(operation["machine"])
            tasks.append({"id": key, "duration": operation["duration"], "demands": {operation["machine"]: 1}})
            if previous:
                edges.append([previous, key])
            previous = key
    p = rcpsp(
        {
            "tasks": tasks,
            "horizon": data["horizon"],
            "capacities": {m: 1 for m in machines},
            "precedence": edges,
        }
    )
    return p.model_copy(update={"family": "job_shop", "id": "job_shop"})


def bin_packing(data):
    items = data["items"]
    if len(items) > 12:
        raise ConfigurationError(
            "finite bin-pattern reference supports <=12 items; register a lazy pattern generator"
        )
    bins = ["bin:" + str(i) for i in range(data.get("bins", len(items)))]
    cs = []
    conflicts = {frozenset(pair) for pair in data.get("conflicts", [])}
    for b in bins:
        for bits in itertools.product((0, 1), repeat=len(items)):
            group = [x for x, bit in zip(items, bits) if bit]
            ids = tuple(x["id"] for x in group)
            if sum(x["size"] for x in group) <= data["capacity"] and not any(
                c <= set(ids) for c in conflicts
            ):
                cs.append(
                    P(partition=b, tasks=ids, metrics={"bins": int(bool(group))}, payload={"items": ids})
                )
    cons = [C(id="item:" + i["id"], plugin="coverage", parameters={"task": i["id"]}) for i in items]
    return problem("bin_packing", bins, cs, [K(id="bins", role="penalty")], cons)


def facility_location(data):
    facilities, clients = data["facilities"], data["clients"]
    cs = []
    for client in clients:
        for f in facilities:
            if f["id"] in client["costs"]:
                cs.append(
                    P(
                        partition=client["id"],
                        tasks=(client["id"],),
                        usage={f["id"]: client.get("demand", 1)},
                        metrics={"transport": client["costs"][f["id"]]},
                        payload={"facility": f["id"]},
                    )
                )
    costs = {f["id"]: f.get("fixed_cost", 0) for f in facilities}
    cons = [capacity(f["id"], f.get("capacity", len(clients))) for f in facilities]
    if "max_open" in data:
        cons.append(
            C(
                id="open_facilities",
                plugin="active_limit",
                parameters={"keys": list(costs), "maximum": data["max_open"]},
            )
        )
    return problem(
        "facility_location",
        [c["id"] for c in clients],
        cs,
        [
            K(id="transport", role="penalty"),
            K(
                id="opening",
                role="penalty",
                scope="global",
                plugin="activation_cost",
                parameters={"costs": costs},
            ),
        ],
        cons,
    )


def set_cover(data):
    cs = []
    for s in data["sets"]:
        for take in (0, 1):
            cs.append(
                P(
                    partition=s["id"],
                    tasks=tuple(s["elements"]) if take else (),
                    metrics={"cost": take * s["cost"]},
                    payload={"take": bool(take)},
                )
            )
    cons = [
        C(
            id="element:" + str(e),
            plugin="coverage",
            parameters={"task": e, "minimum": 1, "maximum": len(data["sets"])},
        )
        for e in data["elements"]
    ]
    return problem("set_cover", [s["id"] for s in data["sets"]], cs, [K(id="cost", role="penalty")], cons)


def max_cut(data):
    cs = [P(partition=n, payload={"side": side}) for n in data["nodes"] for side in (0, 1)]
    return problem(
        "max_cut",
        data["nodes"],
        cs,
        [K(id="cut", scope="global", plugin="cut", parameters={"edges": data["edges"]})],
    )


def routing(data):
    customers, depot = data["customers"], data.get("depot", [0, 0])
    if len(customers) > 7:
        raise ConfigurationError(
            "finite routing reference supports <=7 customers; register a lazy route adapter"
        )
    fleet = data.get("vehicles", 1)
    if fleet < 1:
        raise ConfigurationError("at least one vehicle is required")
    cap, horizon = data.get("capacity", math.inf), data.get("horizon", math.inf)
    cs = []
    for vehicle in range(fleet):
        partition = "vehicle:" + str(vehicle)
        for length in range(len(customers) + 1):
            for route in itertools.permutations(customers, length):
                if sum(c.get("demand", 0) for c in route) > cap:
                    continue
                distance, clock, position, starts = 0, 0, depot, []
                valid = True
                for c in route:
                    d = math.dist(position, c["position"])
                    distance += d
                    clock = max(clock + d, c.get("window", [0, math.inf])[0])
                    if clock > c.get("window", [0, math.inf])[1]:
                        valid = False
                        break
                    starts.append(clock)
                    clock += c.get("service", 0)
                    position = c["position"]
                back = math.dist(position, depot)
                if valid and clock + back <= horizon:
                    cs.append(
                        P(
                            partition=partition,
                            tasks=tuple(c["id"] for c in route),
                            metrics={"distance": round(distance + back, 6)},
                            payload={
                                "route": [c["id"] for c in route],
                                "starts": starts,
                                "return": clock + back,
                            },
                        )
                    )
    cons = [C(id="customer:" + c["id"], plugin="coverage", parameters={"task": c["id"]}) for c in customers]
    return problem(
        "routing", ["vehicle:" + str(i) for i in range(fleet)], cs, [K(id="distance", role="penalty")], cons
    )


BUILDERS = {
    "knapsack": knapsack,
    "assignment": assignment,
    "scheduling": scheduling,
    "workforce": scheduling,
    "rcpsp": rcpsp,
    "mrcpsp": rcpsp,
    "job_shop": job_shop,
    "bin_packing": bin_packing,
    "facility_location": facility_location,
    "set_cover": set_cover,
    "max_cut": max_cut,
    "tsp": routing,
    "cvrp": routing,
    "vrptw": routing,
}


TEMPLATE_KEYS = {
    "knapsack": {"items", "capacity"},
    "assignment": {"jobs", "agents"},
    "scheduling": {"tasks", "resources", "horizon", "weights"},
    "workforce": {"tasks", "resources", "horizon", "weights"},
    "rcpsp": {"tasks", "horizon", "capacities", "budgets", "precedence"},
    "mrcpsp": {"tasks", "horizon", "capacities", "budgets", "precedence"},
    "job_shop": {"jobs", "horizon"},
    "bin_packing": {"items", "bins", "capacity", "conflicts"},
    "facility_location": {"facilities", "clients", "max_open"},
    "set_cover": {"sets", "elements"},
    "max_cut": {"nodes", "edges"},
    "tsp": {"customers", "depot", "vehicles", "capacity", "horizon"},
    "cvrp": {"customers", "depot", "vehicles", "capacity", "horizon"},
    "vrptw": {"customers", "depot", "vehicles", "capacity", "horizon"},
    "branin": {"bounds"},
    "hosaki": {"bounds"},
}


def build(name, data):
    if name not in BUILDERS:
        raise ConfigurationError(f"template {name!r} is not implemented")
    if not isinstance(data, dict) or set(data) - TEMPLATE_KEYS[name] - {"metadata"}:
        raise ConfigurationError("unknown template fields; use a versioned input adapter for schema changes")
    try:
        return BUILDERS[name](data)
    except ConfigurationError:
        raise
    except (KeyError, TypeError, ValueError) as e:
        raise ConfigurationError(f"invalid {name} template input: {e}") from e


def blackbox(name, bounds=None):
    bounds = bounds if bounds is not None else ([[-5, 10], [0, 15]] if name == "branin" else [[0, 5], [0, 6]])
    if len(bounds) != 2:
        raise ConfigurationError("this numerical reference requires two variable bounds")
    return ProblemSpec(
        id=name,
        family=name,
        adapter="blackbox",
        partitions=("decision",),
        objective=O(kpis=(K(id="cost", role="penalty"),) if name == "branin" else (K(id="utility"),)),
        data={"function": name, "bounds": bounds},
        features={
            f"bound:{i}:{side}": float(value)
            for i, pair in enumerate(bounds)
            for side, value in zip(("lower", "upper"), pair)
        },
    )


BUILDERS.update(
    branin=lambda data: blackbox("branin", data.get("bounds")),
    hosaki=lambda data: blackbox("hosaki", data.get("bounds")),
)
