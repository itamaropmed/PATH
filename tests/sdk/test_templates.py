import pytest
from pathopt import Optimizer, PluginSpec, SolveConfig
from pathopt.budget import Budget
from pathopt.evaluation import evaluate
from pathopt.selectors import CPSATSelector, EnumeratingSelector
from pathopt.milp import MILPSelector
from pathopt.templates import build, catalog

CASES = {
    "knapsack": {
        "items": [{"id": "a", "weight": 2, "value": 3}, {"id": "b", "weight": 3, "value": 5}],
        "capacity": 3,
    },
    "assignment": {
        "jobs": [{"id": "a", "costs": {"x": 1, "y": 4}}, {"id": "b", "costs": {"x": 2, "y": 1}}],
        "agents": [{"id": "x"}, {"id": "y"}],
    },
    "scheduling": {
        "horizon": 2,
        "resources": [{"id": "r"}],
        "tasks": [{"id": "a", "duration": 1}, {"id": "b", "duration": 1}],
    },
    "rcpsp": {
        "horizon": 4,
        "capacities": {"r": 1},
        "tasks": [
            {"id": "a", "duration": 1, "demands": {"r": 1}},
            {"id": "b", "duration": 2, "demands": {"r": 1}},
        ],
        "precedence": [["a", "b"]],
    },
    "mrcpsp": {
        "horizon": 3,
        "capacities": {"r": 2},
        "budgets": {"money": 2},
        "tasks": [
            {
                "id": "a",
                "modes": [
                    {"duration": 1, "demands": {"r": 1}, "nonrenewable": {"money": 2}},
                    {"duration": 2, "demands": {"r": 1}, "nonrenewable": {"money": 1}},
                ],
            }
        ],
    },
    "job_shop": {
        "horizon": 4,
        "jobs": [
            {"id": "a", "operations": [{"machine": "m", "duration": 1}, {"machine": "n", "duration": 2}]}
        ],
    },
    "bin_packing": {
        "items": [{"id": "a", "size": 2}, {"id": "b", "size": 2}, {"id": "c", "size": 1}],
        "bins": 2,
        "capacity": 3,
    },
    "facility_location": {
        "facilities": [
            {"id": "f", "fixed_cost": 3, "capacity": 2},
            {"id": "g", "fixed_cost": 4, "capacity": 2},
        ],
        "clients": [{"id": "a", "costs": {"f": 1, "g": 2}}, {"id": "b", "costs": {"f": 1, "g": 1}}],
    },
    "set_cover": {
        "elements": ["a", "b"],
        "sets": [{"id": "x", "elements": ["a"], "cost": 1}, {"id": "y", "elements": ["a", "b"], "cost": 2}],
    },
    "max_cut": {"nodes": ["a", "b", "c"], "edges": [["a", "b", 1], ["b", "c", 1], ["a", "c", 1]]},
    "cvrp": {
        "customers": [
            {"id": "a", "position": [1, 0], "demand": 1},
            {"id": "b", "position": [0, 1], "demand": 1},
        ],
        "vehicles": 2,
        "capacity": 1,
    },
    "vrptw": {
        "customers": [
            {"id": "a", "position": [1, 0], "window": [0, 3], "service": 1},
            {"id": "b", "position": [0, 1], "window": [0, 5]},
        ],
        "vehicles": 1,
        "capacity": 2,
        "horizon": 10,
    },
}


@pytest.mark.parametrize("selector", [CPSATSelector, MILPSelector])
@pytest.mark.parametrize("name", CASES)
def test_reference_templates_match_exhaustive(name, context, selector):
    p = build(name, CASES[name])
    ctx = context(p)
    bank = tuple(ctx.adapter.catalog(p))
    cp = selector().solve(ctx, bank, Budget.seconds(2))
    exact = EnumeratingSelector().solve(ctx, bank, Budget.seconds(2))
    assert cp.selected and exact.selected
    assert (
        evaluate(p, cp.selected, ctx.registry).phase_values
        == evaluate(p, exact.selected, ctx.registry).phase_values
    )


def test_full_catalogue_status_is_honest():
    data = catalog()
    assert len(data["templates"]) == 76
    assert len({x["id"] for x in data["templates"]}) == 76
    for x in data["templates"]:
        if x["status"] == "planned":
            assert x["builder"] is None


@pytest.mark.parametrize("name", ["branin", "hosaki"])
def test_blackbox_does_not_require_cp_encoding(name):
    p = build(name, {})
    r = Optimizer().solve(
        p,
        SolveConfig(
            time_limit_s=0.3,
            alpha=40,
            generators=(PluginSpec(name="sa"),),
            selector=PluginSpec(name="enumerate"),
        ),
    )
    assert r.selected and not r.errors


def test_application_owned_template_registry():
    from pathopt.templates import TemplateRegistry
    from pathopt.errors import ConfigurationError

    registry = TemplateRegistry(include_builtins=False).register(
        "my_packing", lambda data: build("bin_packing", data)
    )
    assert registry.build("my_packing", CASES["bin_packing"]).family == "bin_packing"
    with pytest.raises(ConfigurationError):
        registry.build("my_packing", {}, version="2")


def test_template_typos_cannot_silently_remove_constraints():
    from pathopt.errors import ConfigurationError

    with pytest.raises(ConfigurationError, match="undeclared resource"):
        build(
            "scheduling",
            {
                "horizon": 2,
                "resources": [{"id": "r"}],
                "tasks": [{"id": "a", "duration": 1, "eligible": ["typo"]}],
            },
        )
    with pytest.raises(ConfigurationError, match="unknown template fields"):
        build("knapsack", {"items": [], "capacity": 1, "capacity_override": 99})
    with pytest.raises(ConfigurationError, match="undeclared resource"):
        build(
            "rcpsp",
            {
                "horizon": 3,
                "capacities": {"r": 1},
                "tasks": [{"id": "a", "duration": 1, "demands": {"typo": 1}}],
            },
        )


def test_custom_numerical_bounds_are_used_not_ignored():
    p = build("branin", {"bounds": [[0, 1], [2, 3]]})
    assert p.data["bounds"] == [[0, 1], [2, 3]]
    assert p.features["bound:0:upper"] == 1
