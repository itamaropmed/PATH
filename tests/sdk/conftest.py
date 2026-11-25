import random
import pytest
from pathopt import default_registry
from pathopt.protocols import SearchContext
from pathopt.templates import build


@pytest.fixture
def registry():
    return default_registry()


@pytest.fixture
def knapsack():
    return build(
        "knapsack",
        {
            "capacity": 5,
            "items": [
                {"id": "a", "weight": 2, "value": 4},
                {"id": "b", "weight": 3, "value": 5},
                {"id": "c", "weight": 4, "value": 6},
            ],
        },
    )


@pytest.fixture
def context(registry):
    def make(problem):
        adapter = registry.get("adapter", problem.adapter)
        adapter.validate_problem(problem)
        return SearchContext(problem, adapter, registry, random.Random(0))

    return make
