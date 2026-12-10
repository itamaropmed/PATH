import itertools
import json

import pytest
from ortools.sat.python import cp_model

from pathopt import Model
from pathopt.errors import ConfigurationError, ValidationError
from pathopt.hypergraph import expression_dependencies
from pathopt.modeling import compile_model, evaluate_node


@pytest.mark.parametrize("costs,default", [((7, 1, 4), 12), ((-8, 2, -3), 2), ((5, 5, 5), 5)])
def test_selected_min_matches_exhaustive_independent_oracle(costs, default):
    m = Model(cp_presolve=False)
    choices = [m.bool_var(name=f"choice{i}") for i in range(len(costs))]
    expr = m.min_selected(costs, choices, default=default)
    m.minimize(expr)
    assert expression_dependencies(expr._node) == set(range(len(costs)))
    # Roundtrip representation and compile every mask, including the empty set.
    data = json.loads(json.dumps(m._data()))
    for mask in itertools.product((0, 1), repeat=len(costs)):
        expected = min([c for c, yes in zip(costs, mask) if yes] or [default])
        assert evaluate_node(data["objective"], mask) == expected
        compiled = compile_model(data)
        for v, yes in zip(compiled.variables, mask):
            compiled.model.add(v == yes)
        solver = cp_model.CpSolver()
        solver.parameters.num_search_workers = 1
        assert solver.solve(compiled.model) == cp_model.OPTIMAL
        assert solver.value(compiled.objective.expression) == expected


def test_selected_min_rejects_unsupported_inputs_and_invalid_wire():
    m = Model()
    x = m.bool_var(name="x")
    other = Model().bool_var(name="other")
    for values, selected, default in [
        ([], [], None),
        ([1, 2], [x], None),
        ([True], [x], None),
        ([1.5], [x], None),
        ([3], [x], 2),
        ([3], [x + 0], None),
        ([3], [other], None),
        ([3], [m.int_var(0, 2, name="wide")], None),
    ]:
        with pytest.raises(ConfigurationError):
            m.min_selected(values, selected, default=default)
    expr = m.min_selected([3], [x])
    m.minimize(expr)
    with pytest.raises(ValidationError):
        evaluate_node(expr._node, [2, 0])
    for field, value in [("indices", [-1]), ("default", 2), ("values", [True])]:
        data = m._data()
        data["objective"][field] = value
        with pytest.raises(ConfigurationError):
            compile_model(data)


def test_selected_min_global_bank_selection_preserves_cross_block_objective():
    m = Model(cp_presolve=False)
    a, b, c = [m.bool_var(name=n) for n in ("a", "b", "c")]
    m.constraint(a + b + c == 1)
    # Different client costs plus a global activation charge: not a sum of local scores.
    m.minimize(m.min_selected([8, 2, 5], [a, b, c]) + m.min_selected([1, 9, 3], [a, b, c]) + 2 * c)

    def proposals(ctx, budget):
        from pathopt import SolutionProposal

        for mask in [(1, 0, 0), (0, 1, 0), (0, 0, 1)]:
            budget.check()
            yield SolutionProposal(paths=ctx.adapter.split(mask))

    m.register_generator("complete", proposals, cooperative=True, stateless=True)
    result = m.solve(seconds=2, generators=["complete"], capture_hypergraph=True)
    assert not result.errors and result.objective == 9
    assert result.values == {"a": 1, "b": 0, "c": 0}


def test_selected_min_checkpoint_rejects_changed_costs(tmp_path):
    from pathopt.errors import CheckpointError

    m = Model(candidate_ranking="neutral", cp_presolve=False)
    a, b = [m.bool_var(name=n) for n in ("a", "b")]
    m.constraint(a + b == 1)
    m.minimize(m.min_selected([7, 2], [a, b]))
    checkpoint = str(tmp_path / "selected.json")
    first = m.solve(seconds=0.3, checkpoint_path=checkpoint)
    second = m.solve(seconds=0.3, resume_from=checkpoint)
    assert first.objective == second.objective == 2 and not second.errors
    m.minimize(m.min_selected([1, 9], [a, b]))
    with pytest.raises(CheckpointError):
        m.solve(seconds=0.3, resume_from=checkpoint)
