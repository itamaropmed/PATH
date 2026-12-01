# Native Max-Cut comparison — 2026-12-01

Twenty-seven matched trials on Energy1: three public Biq Mac graph instances, seeds 0–2, ten-second scoring cutoff and eight workers per solver. All methods use the original weighted-cut objective and an identical feasible all-zero seed. Higher is better. Model construction and validation are charged. All observations after the cutoff are excluded. This is a shared-host development screen, not representative family certification.

| Instance | PATH median | CP-SAT median | Hexaly median |
|---|---:|---:|---:|
| g05_60.0 | 536 | 526 | 536 |
| g05_100.0 | 1,430 | 1,386 | 1,428 |
| t3g5_7777 | 11,552,046 | 11,363,709 | 11,543,850 |

PATH wins median objective against CP-SAT on all three, and against Hexaly on two with one tie. Every PATH seed obtains the same final score on each instance. This does not imply equal time to reach that score. The evidence separately records median time to a common target; it is unavailable when any seed fails to reach the target. No global optimality proof follows from heuristic agreement or a plateau. PATH master proofs retain bank scope.

A three-node independently known optimum is checked for all three backends before the campaign. Native tests independently recompute every flip gain across all states of a signed graph with parallel edges. Python revalidates returned sides and the exact original cut score before admission. The CP-SAT baseline uses exact reified edge differences, symmetry breaking and the common hint. The original Hexaly model uses Boolean vertex decisions, edge inequality rewards and the same symmetry/seed. No proprietary implementation is copied.

[Per-seed evidence](evidence/maxcut-20261201.json) retains scores, proof scopes, errors, elapsed times and target-hit measurements. Full traces, configurations and source hashes are retained in the dated local and Energy1 `path_maxcut_20261201` study folders. The 76-entry programme still has unimplemented models and independent performance gates; this one new family does not establish all-template support.
