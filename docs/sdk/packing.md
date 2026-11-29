# Pattern-based scalar, vector and conflict packing

```python
from pathopt import PackingModel

problem = PackingModel(
    sizes=((6, 2), (4, 8), (5, 6), (5, 4)),
    capacities=(10, 10), conflicts=((0, 2),),
)
if __name__ == "__main__":
    result = problem.solve(seconds=30, workers=8, continuous=True)
    print(result.solution, result.objective.raw if result.objective else None)
```

Each candidate is an entire feasible bin pattern. Bin slots form partitions, including an empty pattern.
Item-coverage hyperedges require each item exactly once. Minimizing nonempty patterns is an additive weighted
selection objective. Local candidate validation checks all dimensions and incompatibilities; an independent
complete validator checks coverage, capacities and conflicts again.

Generation combines diversified first-fit packing with CP-SAT/LNS and periodic unrestricted refreshes. The native
model uses unit-duration item intervals on integer bin labels, cumulative constraints in every dimension,
large-item no-overlap strengthening, and exact first-appearance label symmetry. It represents the full packing
space, not a truncated assignment matrix. Retained patterns can be recombined by the hypergraph master.

This implementation supports nonnegative integer item sizes, positive integer capacities, and pairwise item
incompatibilities. It does not yet support heterogeneous bins, multidimensional geometric placement, unloading
sequences, stochastic demand or every packing variant. Very large cases may exhaust construction/validation
budgets; that is recorded, not treated as solver success. SDK scores maximize negative bin count; the example
comparison harness reports the positive bin count used by all three solvers.

The common first-fit seed and all solver incumbents are independently validated. Original dataset contents and
licensed artifacts remain outside Git. See `examples/sdk/hexaly_study/packing.py` for strict public-file readers
and matched PATH/CP-SAT/Hexaly experiments. Tiny exhaustive tests cover scalar, vector, zero-sized and conflict
cases, including the independent exact native model and complete pattern-bank master. Licensed tests require
explicit opt-in.
