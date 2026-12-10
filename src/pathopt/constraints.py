from __future__ import annotations

from collections import Counter

from .errors import ConfigurationError, UnsupportedFeature


def totals(selected):
    out = Counter()
    for p in selected:
        out.update(p.usage)
    return out


class Capacity:
    def validate_spec(self, s):
        p = s.parameters
        if set(p) - {"key", "capacity", "activations"} or not isinstance(p.get("key"), str):
            raise ConfigurationError(f"{s.id}: expected key, capacity and optional activations")
        if not isinstance(p.get("capacity"), int) or p["capacity"] < 0:
            raise ConfigurationError(f"{s.id}: capacity must be a nonnegative integer")
        for a in p.get("activations", []):
            if set(a) != {"key", "amount"} or not isinstance(a["amount"], int) or a["amount"] < 0:
                raise ConfigurationError(f"{s.id}: invalid activation usage")

    def violation(self, problem, selected, s):
        n = totals(selected)
        use = n[s.parameters["key"]] + sum(
            a["amount"] for a in s.parameters.get("activations", []) if n[a["key"]] > 0
        )
        return max(0, use - s.parameters["capacity"])

    def encode(self, c, s):
        p = s.parameters
        expr = c.usage(p["key"]) + sum(a["amount"] * c.active(a["key"]) for a in p.get("activations", []))
        if s.kind == "hard":
            c.model.add(expr <= p["capacity"])
            return None
        upper = sum(x.usage.get(p["key"], 0) for x in c.paths) + sum(
            a["amount"] for a in p.get("activations", [])
        )
        v = c.model.new_int_var(0, max(0, upper - p["capacity"]), "violation_" + s.id)
        c.model.add_max_equality(v, [expr - p["capacity"], 0])
        return v


class Coverage:
    def validate_spec(self, s):
        p = s.parameters
        if set(p) - {"task", "minimum", "maximum"} or not isinstance(p.get("task"), str):
            raise ConfigurationError(f"{s.id}: invalid coverage parameters")
        lo, hi = p.get("minimum", 1), p.get("maximum", 1)
        if not isinstance(lo, int) or not isinstance(hi, int) or lo < 0 or hi < lo:
            raise ConfigurationError("coverage requires 0 <= minimum <= maximum")

    def violation(self, problem, selected, s):
        n = sum(s.parameters["task"] in p.tasks for p in selected)
        return max(0, s.parameters.get("minimum", 1) - n) + max(0, n - s.parameters.get("maximum", 1))

    def encode(self, c, s):
        expr = sum(v for p, v in zip(c.paths, c.choices) if s.parameters["task"] in p.tasks)
        lo, hi = s.parameters.get("minimum", 1), s.parameters.get("maximum", 1)
        if s.kind == "hard":
            c.model.add(expr >= lo)
            c.model.add(expr <= hi)
            return None
        under = c.model.new_int_var(0, lo, "under_" + s.id)
        over = c.model.new_int_var(0, len(c.paths), "over_" + s.id)
        c.model.add_max_equality(under, [lo - expr, 0])
        c.model.add_max_equality(over, [expr - hi, 0])
        return under + over


class Incompatible:
    def validate_spec(self, s):
        if set(s.parameters) != {"tasks"} or len(s.parameters["tasks"]) < 2:
            raise ConfigurationError("incompatible requires at least two mutually exclusive tasks")
        if s.kind != "hard":
            raise UnsupportedFeature("use a pair metric for soft incompatibility")

    def violation(self, problem, selected, s):
        ts = set(s.parameters["tasks"])
        return max(0, sum(len(ts.intersection(p.tasks)) for p in selected) - 1)

    def encode(self, c, s):
        ts = set(s.parameters["tasks"])
        c.model.add(sum(len(ts.intersection(p.tasks)) * v for p, v in zip(c.paths, c.choices)) <= 1)


class Activation:
    def validate_spec(self, s):
        p = s.parameters
        if set(p) - {"key", "minimum", "maximum", "required"} or not isinstance(p.get("key"), str):
            raise ConfigurationError("invalid activation parameters")
        lo, hi = p.get("minimum", 1), p.get("maximum", 1)
        if not isinstance(lo, int) or not isinstance(hi, int) or not 1 <= lo <= hi:
            raise ConfigurationError("activation requires 1 <= minimum <= maximum")
        if s.kind != "hard":
            raise UnsupportedFeature("activation bounds are hard; price participation via a KPI")

    def violation(self, problem, selected, s):
        n = totals(selected)[s.parameters["key"]]
        if n == 0:
            return float(s.parameters.get("required", False))
        return max(0, s.parameters.get("minimum", 1) - n) + max(0, n - s.parameters.get("maximum", 1))

    def encode(self, c, s):
        p = s.parameters
        n, active = c.usage(p["key"]), c.active(p["key"])
        c.model.add(n >= p.get("minimum", 1) * active)
        c.model.add(n <= p.get("maximum", 1) * active)
        if p.get("required", False):
            c.model.add(active == 1)


def register_constraints(registry):
    for name, obj in [
        ("capacity", Capacity()),
        ("coverage", Coverage()),
        ("incompatible", Incompatible()),
        ("activation", Activation()),
        ("precedence", Precedence()),
        ("active_limit", ActiveLimit()),
    ]:
        registry.register("constraint", name, obj)


class Precedence:
    def validate_spec(self, s):
        if set(s.parameters) != {"before", "after"} or s.kind != "hard":
            raise ConfigurationError("precedence needs hard before/after task ids")

    def violation(self, problem, selected, s):
        a = next((p for p in selected if s.parameters["before"] in p.tasks), None)
        b = next((p for p in selected if s.parameters["after"] in p.tasks), None)
        return float(bool(a and b and a.payload["end"] > b.payload["start"]))

    def encode(self, c, s):
        for a, va in zip(c.paths, c.choices):
            if s.parameters["before"] not in a.tasks:
                continue
            for b, vb in zip(c.paths, c.choices):
                if s.parameters["after"] in b.tasks and a.payload["end"] > b.payload["start"]:
                    c.model.add(va + vb <= 1)


class ActiveLimit:
    def validate_spec(self, s):
        if set(s.parameters) != {"keys", "maximum"} or s.kind != "hard":
            raise ConfigurationError("active_limit requires keys and maximum")

    def violation(self, problem, selected, s):
        n = totals(selected)
        return max(0, sum(n[k] > 0 for k in s.parameters["keys"]) - s.parameters["maximum"])

    def encode(self, c, s):
        c.model.add(sum(c.active(k) for k in s.parameters["keys"]) <= s.parameters["maximum"])
