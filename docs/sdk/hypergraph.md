# Explicit candidate hypergraphs and concurrent selection

PATH now owns an explicit `CandidateHypergraph`. Nodes are retained, validated `PathCandidate` objects.
`Hyperedge` rows constrain `minimum <= sum(coefficient * selected_node) <= maximum`:

- Exactly-one partition rows select a path per required decomposition block.
- At-most-one rows encode genuine mutual exclusions.
- Capacity rows may permit two or more simultaneous nodes. They are not replaced by pairwise edges.
- Exact item/task coverage rows avoid missing or duplicated work.
- A forbidden joint selection can exclude an entire tuple without falsely excluding each pair.

`SymbolicRelation` preserves non-additive objectives, original global constraints and backend encodings.
Standalone `solve_mwis` refuses unresolved symbolic relations. A compiled domain master retains their exact
native encodings. This is generalized weighted selection; it reduces to ordinary MWIS only when the problem's
constraints and additive objective actually permit that reduction. CP-SAT is a backend for this selection;
using it does not replace PATH's candidate generation or bank management.

`Model`, `ProjectModel` and the generic CP-SAT selector build explicit graphs. Unsupported plugin features
continue to fail clearly. Hard constraint plugins can provide `hypergraph_edges(problem, paths, spec)`;
returned rows must exactly represent that constraint on the supplied bank. Independent `violation` evaluation
and full-solution validation remain required. This hook is a correctness contract, not a way to omit rules.

```python
result = model.solve(
    seconds=60, workers=8, parallel=True, continuous=True,
    selection="hypergraph", capture_hypergraph=True,
)
graph = result.hypergraph
print(result.raw.diagnostics["scheduler"])
```

For `ProjectModel`, use `continuous=True` and `capture_hypergraph=True`; its result is already a `SolveResult`.
For `Optimizer`/`ProblemSpec`, set `SolveConfig(scheduler="asynchronous", workers=8)`.
The default remains checkpointed. Async master state must be serializable. Custom hooks remain responsible for
cooperating with deadlines and worker allowances. Python orchestration and solver threads are budgeted rather
than restricted by OS CPU quotas; arbitrary plugin thread creation is outside this guarantee.

Graph revisions record node admission/removal and solved revision. Snapshot fields identify whether the latest
master graph matches the final bank and whether its solve completed. Diagnostics report actual node/edge/member
counts, concurrent job counts, timeouts and reinserted solutions. Full snapshots are opt-in because they can be
large. Generation receives a graph summary, and the full graph only when capture is requested.

An older master's proof never certifies a newer bank. A bank proof is not an original-problem optimality proof.
Checkpoints store bank, validated incumbent and generator/RNG states. Pending master jobs are restarted on
resume; bit-for-bit replay of asynchronous scheduling or native solver internals is not promised. Changing the
scheduler/worker split requires explicit replan. Calibration compatibility includes those settings.

Memberships are updated across bank revisions; native CP models are currently rebuilt for each selection.
This implementation does not claim incremental CP-SAT tree reuse or universal speedups. The asynchronous mode
must be measured against checkpointed execution on each data family.


A checkpointed selector exhausting its local slice does not terminate the full solve. The engine counts
`selection_slice_timeouts`, preserves the incumbent, discards unfinished proof claims and doubles the next
selection allowance up to eight times the base slice, bounded by the remaining overall budget. This helps
banks whose construction cost exceeds the initial selection allowance. Algorithm/validation errors remain
errors; the retry rule applies to deadline exhaustion, not arbitrary failures.
