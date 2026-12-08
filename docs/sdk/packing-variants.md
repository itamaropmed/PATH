# Packing coverage expansion — SDK 0.2.14

Executable comparison coverage increases from **16/76 to 18/76** pinned catalogue entries (58 gaps).
The new entries are BPPC and CBPP. The sixteen bounded finite builder IDs are a different counter
and remain unchanged. Coverage means a real public-data reader, original-rule validator, PATH model,
comparison dispatch and executable example; it does not mean eighteen performance wins.

## Public API and semantics

```python
from pathopt import read_conflict_packing, read_colored_packing

instance = read_conflict_packing("BPPC_5_1_3.txt")
# instance = read_colored_packing("201_2500_DI_0.txt-Q2")
result = instance.solve(seconds=10, workers=4)
bins = [path.payload["items"] for path in result.selected]
print(instance.evaluate(bins), result.proof_scope)
```

`PackingInstance` is also constructible from typed weights, capacity and either conflicts or colors.
`examples/sdk/packing_variants.py` runs synthetic defaults or accepts `--family bppc|cbpp --input FILE`.
No proprietary package is required by PATH. The normal SDK candidate bank, owned incumbent handling
and independent validation remain in the pipeline; an original certificate can stop before master
search is needed.

BPPC uses one-based public item identifiers and adjacency lists. Rows may be reordered; identifiers
must form exactly 1..n. A conflict listed by either endpoint is undirected. Repeated/symmetric listings
are deduplicated, while self-conflicts, unknown IDs, malformed rows, bad weights, truncation and extra
rows are refused. The original validator checks task coverage, weight capacity and conflict endpoints
without relying on the backend encoding.

CBPP means **at most one item of each color in a bin**, not alternation of colors in a sequence. It
uses zero-based color labels and an exact item count. Weight plus one capacity-one resource per repeated
color gives an equivalent vector packing model, without generating every same-color pair. Unused and singleton
color labels need no dimension. The original validator checks colors directly and catches violations
even if an internal vector payload is tampered with.

Sources describe the [BPPC format and problem](https://www.hexaly.com/templates/bin-packing-problem-with-conflicts-bppc)
and [CBPP format and problem](https://www.hexaly.com/templates/colored-bin-packing-problem-cbpp).
The cutting-stock entry remains pending: its supplied template/data describe two-dimensional bands
inside rolls, so a scalar cutting-stock/bin-packing reduction would not cover that template.

## Exact two-color structural solver

When at most two colors occur, a bin contains at most two items. The objective is therefore item count
minus the maximum number of feasible opposite-color pairs. Feasible pairs form a threshold bipartite
graph: their weights sum to at most capacity. A sorted greedy matching is exact. For the largest
remaining left weight, either the smallest right weight does not fit (so no right item fits), or they
can be paired. Any maximum matching can be exchanged to contain that pair: if both were matched,
the displaced smaller left item still fits the displaced right item. Induction preserves maximum
cardinality. A single used color requires one bin per item. Zero weights are supported.

The exact pattern set enters the ordinary PATH bank and full original validator. Only a matching
objective that agrees with the reconstructed original solution is promoted to a global certificate;
errors and callback failures do not acquire proof authority. Diagnostics name
`exact_two_color_threshold_matching`. `pair_matching=False` selects the general model for ablation.
More than two used colors always takes the general pattern/CP/Rust path; no two-color proof is reused.

Twenty seeded tiny cases match exhaustive original set partitions. All **150** supplied two-color
inputs match an independent maximum-flow computation on the explicit bipartite graph, and the full
single-worker SDK returns the verified global optimum on all 150. The local median API time was
about 0.019 seconds (maximum 0.043), measured as a correctness pass with a ten-second limit, not a
vendor speed comparison or a representative general-CBPP benchmark.

## Seed and original-bound lifecycle correction

The existing packing wrapper computed a feasible first-fit seed but could exhaust a short generation
budget on process startup before admitting that seed. A one-shot inline seed generator now admits it
before the search workers. When a fully validated solution attains the independent original packing
lower bound, the wrapper can return with global scope immediately. `stop_when_proven=False` disables
early stopping for full-bank/search integration measurements; it does not suppress a valid final proof.
The native/hypergraph integration test explicitly opts out so it still exercises master construction.

## Public input and correctness gates

All **10 BPPC and 150 CBPP** archive input files parsed successfully and their backend-generated
initial packings passed the independent original-rule evaluator. No vendor source or public input data
is committed: evidence retains source/archive/input hashes, counts and outcomes. Synthetic fixtures only
are used in the test suite. Tiny exhaustive tests compare original feasibility with both complete CP-SAT
encodings, returned PATH solutions, malformed inputs, unsupported dimensions and proof/error boundaries.

Evidence: [reader audit](evidence/packing-variants-readers-20261208.json),
[independent max-flow audit](evidence/packing-two-color-matching-20261208.json),
[full SDK validation](evidence/packing-two-color-sdk-20261208.json).

## Matched development screen — 48 trials

Energy1, four predeclared public cases, three seeds, eight seconds and a four-worker ceiling. Every
method receives the same weight-descending feasible first-fit packing. Both CP-SAT formulations and
an independently implemented licensed Hexaly model are retained. License queue waits are outside
method timing; setup, optimization and validation are timed; parsing/imports are excluded. The shared
host is not a dedicated timing environment. All 48 final solutions passed local original-input replay,
input hashes matched, and no trial errors occurred. [Every result](evidence/packing-variants-screen-20261208.json)
retains cutoff/final distinctions, traces, proofs, source/binary hashes and seed outcomes.

Median bins at the eight-second cutoff:

| Public input | PATH | CP-SAT interval | CP-SAT assignment | Hexaly model |
|---|---:|---:|---:|---:|
| BPPC_5_1_3, 60 items | 22 | 20 | 21 | 23 |
| BPPC_1_6_8, 120 items | 81 | 87 | 87 | 87 |
| CBPP 201_2500_DI_0, 202 items | 103 | 103 | 103 | 103 |
| CBPP 600_20000_DI_9, 601 items | 302 | 302 | 302 | 302 |

PATH strictly beats all tested comparators on the dense BPPC case. On the smaller BPPC case it loses
to both CP-SAT encodings while beating this Hexaly model. Both colored cases are quality ties and their
common initial packings already attain the optimal target; no search-speed win follows from their
return-time differences. PATH's early global certificate returns in about 0.043/0.128 seconds there,
while the other wrappers may continue after finding/receiving the same target. Those are public-API
termination observations, not faster discovery of a better solution. BPPC bank proofs remain restricted
bank proofs unless an original lower bound is attained. Nothing in this screen establishes an all-family
win, a tuned-vendor reproduction, or general NP-hard CBPP superiority.

The frozen screen predates additional strict-flag/asynchronous-wrapper checks, redundant-singleton-color presolve and catalogue documentation;
source manifests identify the exact run. Default measured strategies were unchanged by those additions.

## Operating limits

Inputs: 1..10,000 items, weights from zero through capacity, capacity at most 10^12, at most one million
unique conflicts, at most two million adjacency memberships, and at most 64 MiB per file. The CBPP vector
encoding caps item-resource cells at two million; native packing supports at most 127 repeated colors plus
weight. The exact two-color method is a polynomial special case; more-color performance remains pending.
These are supported bounds, not guarantees of useful search speed at every limit. SDK profiles from an
older runtime need the existing compatibility/recalibration procedure. Service family coverage and the
remaining production BL/Reuth/deployment gates are unchanged.
