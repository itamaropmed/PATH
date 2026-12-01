# Claude branch integration — 2026-12-01

SDK 0.2.7 integrates `claude/path-service` through `4205c33`: native routing ruin/recreate and 2-opt, a priced route-bank master, and the optimization job service. This pass adds buffer reuse, strict immutable-buffer routing inputs, complete-bank proof scoping, raw Solomon/ATSP loading, callback ownership, and POSIX descendant cleanup with retained validated incumbents. The service and native regressions exercise worker crashes, cancellation and cache equivalence.

## Kernel screen

One public pr1002 TSP, seeds 0–2, 10 seconds, four workers on shared energy1. The Claude reference binary and new binary use the same new Python wrapper, no route-bank master, alternating trial order. Every observation is independently validated. Lower objective is better.

| Seed | Claude reference | Reused buffers |
|---|---:|---:|
| 0 | 267604 | 264796 |
| 1 | 265885 | 265639 |
| 2 | 264907 | 265876 |

Median objective changes from 265885 to 265639 (0.093% lower). Two paired seeds improve, one worsens. This small shared-host screen does not establish a general speedup, convergence advantage, or a win against Hexaly. No Hexaly comparison was rerun for this ablation. Claude's separate priced-master campaign remains separate evidence and unfinished rows are not counted as wins.

[All trials, traces and binary hashes](evidence/claude-routing-extension-20261201.json). The reference routing source was checked against `4205c33`; the kernel change preserves seeded move semantics in a native regression.

## Coverage

15 of the pinned 76 catalogue entries now have a model/reader/comparison runner; 61 still need implementation. The six new routing inputs pass parser/model preflight, bringing the selected preflight set to 28. These counts describe executable coverage, not certified family wins.
