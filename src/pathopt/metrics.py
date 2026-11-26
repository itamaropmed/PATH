from __future__ import annotations

from .constraints import totals
from .errors import ConfigurationError


class PairMetric:
    """A genuinely global interaction: count whether both task sets are represented."""

    def encode_milp(self, c, p):
        a, b = c.tasks_active(p["left"]), c.tasks_active(p["right"])
        both = c.model.BoolVar("pair")
        c.model.Add(both <= a)
        c.model.Add(both <= b)
        c.model.Add(both >= a + b - 1)
        return p.get("value", 1) * both

    def evaluate(self, problem, selected, p):
        tasks = {t for x in selected for t in x.tasks}
        return (
            float(p.get("value", 1))
            * bool(tasks.intersection(p["left"]))
            * bool(tasks.intersection(p["right"]))
        )

    def encode(self, c, p):
        value = p.get("value", 1)
        if not isinstance(value, int):
            raise ConfigurationError("pair metric value must be integer for CP-SAT")
        a, b = c.tasks_active(p["left"]), c.tasks_active(p["right"])
        both = c.model.new_bool_var("pair")
        c.model.add(both <= a)
        c.model.add(both <= b)
        c.model.add(both >= a + b - 1)
        return value * both


class ActiveMetric:
    def encode_milp(self, c, p):
        return c.model.Sum(c.active(k) for k in p["keys"])

    def evaluate(self, problem, selected, p):
        n = totals(selected)
        return float(sum(n[k] > 0 for k in p["keys"]))

    def encode(self, c, p):
        return sum(c.active(k) for k in p["keys"])


class ThresholdMetric:
    def encode_milp(self, c, p):
        return c.model.Sum(c.threshold(k, p["threshold"]) for k in p["keys"])

    def evaluate(self, problem, selected, p):
        n = totals(selected)
        return float(sum(n[k] >= p["threshold"] for k in p["keys"]))

    def encode(self, c, p):
        out = []
        for key in p["keys"]:
            v = c.model.new_bool_var("threshold_" + key)
            c.model.add(c.usage(key) >= p["threshold"]).only_enforce_if(v)
            c.model.add(c.usage(key) < p["threshold"]).only_enforce_if(v.Not())
            out.append(v)
        return sum(out)


def register_metrics(registry):
    registry.register("metric", "pair", PairMetric())
    registry.register("metric", "active", ActiveMetric())
    registry.register("metric", "threshold", ThresholdMetric())
    registry.register("metric", "activation_cost", ActivationCost())
    registry.register("metric", "max_payload", MaxPayload())
    registry.register("metric", "cut", CutMetric())


class ActivationCost:
    def encode_milp(self, c, p):
        return c.model.Sum(cost * c.active(key) for key, cost in p["costs"].items())

    def evaluate(self, problem, selected, p):
        n = totals(selected)
        return float(sum(cost for key, cost in p["costs"].items() if n[key] > 0))

    def encode(self, c, p):
        if any(not isinstance(v, int) for v in p["costs"].values()):
            raise ConfigurationError("activation costs must be integral for CP-SAT")
        return sum(cost * c.active(key) for key, cost in p["costs"].items())


class MaxPayload:
    def encode_milp(self, c, p):
        return c.maximum_selected([x.payload.get(p["field"], 0) for x in c.paths])

    def evaluate(self, problem, selected, p):
        return float(max((x.payload.get(p["field"], 0) for x in selected), default=0))

    def encode(self, c, p):
        values = [x.payload.get(p["field"], 0) for x in c.paths]
        if any(not isinstance(v, int) or v < 0 for v in values):
            raise ConfigurationError("max_payload requires nonnegative integer values")
        result = c.model.new_int_var(0, max(values, default=0), "max_payload")
        c.model.add_max_equality(result, [n * v for n, v in zip(values, c.choices)] or [0])
        return result


class CutMetric:
    def encode_milp(self, c, p):
        side = {
            k: c.model.Sum(
                v for x, v in zip(c.paths, c.choices) if x.partition == k and x.payload["side"] == 1
            )
            for k in c.problem.partitions
        }
        terms = []
        for a, b, weight in p["edges"]:
            cut = c.model.BoolVar("cut")
            c.model.Add(cut >= side[a] - side[b])
            c.model.Add(cut >= side[b] - side[a])
            c.model.Add(cut <= side[a] + side[b])
            c.model.Add(cut <= 2 - side[a] - side[b])
            terms.append(weight * cut)
        return c.model.Sum(terms)

    def evaluate(self, problem, selected, p):
        sides = {x.partition: x.payload["side"] for x in selected}
        return float(sum(w for a, b, w in p["edges"] if a in sides and b in sides and sides[a] != sides[b]))

    def encode(self, c, p):
        side = {
            k: sum(v for x, v in zip(c.paths, c.choices) if x.partition == k and x.payload["side"] == 1)
            for k in c.problem.partitions
        }
        terms = []
        for a, b, weight in p["edges"]:
            if not isinstance(weight, int):
                raise ConfigurationError("max-cut weights must be integral for CP-SAT")
            cut = c.model.new_bool_var("cut")
            c.model.add(cut >= side[a] - side[b])
            c.model.add(cut >= side[b] - side[a])
            c.model.add(cut <= side[a] + side[b])
            c.model.add(cut <= 2 - side[a] - side[b])
            terms.append(weight * cut)
        return sum(terms)
