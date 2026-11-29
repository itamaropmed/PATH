"""Explicit candidate graph with concurrent generation and bank optimization."""

from pathopt import Model


def main():
    model = Model("two_resources")
    x = model.int_var(0, 20, name="x")
    y = model.int_var(0, 20, name="y")
    model.constraint(2 * x + y <= 24)
    model.constraint(x + 3 * y <= 30)
    model.maximize(5 * x + 4 * y)
    result = model.solve(
        seconds=5,
        workers=4,
        parallel=True,
        continuous=True,
        selection="hypergraph",
        capture_hypergraph=True,
    )
    assert result.values and not result.errors, result.errors
    print(result.values, result.objective)
    print(result.raw.diagnostics["scheduler"])
    if result.hypergraph:
        print(len(result.hypergraph["nodes"]), "candidate nodes")


if __name__ == "__main__":
    main()
