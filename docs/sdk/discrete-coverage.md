# Seven discrete public-data adapters — SDK 0.2.15

Executable comparison coverage advances from **18/76 to 25/76** pinned catalogue entries, leaving
**51 implementation gaps**. This counts public-data readers, exact models, independent domain validators,
PATH generation/bank selection and executable comparison dispatch. It does not count performance wins.
The sixteen bounded reference-builder IDs, website examples and service request families are separate
inventories; this change does not silently expand those APIs or replace a production scheduler.

## Models, objective and path decomposition

| Catalogue entry | Exact original objective and rules | PATH blocks |
|---|---|---|
| Facility location (FLP) | Choose 1 through p sites; minimize sum of distance to the closest open site. Public inputs already contain shortest-path distances. | Facility opening decisions |
| Capacitated facility location (CFLP) | Exactly one facility per client; unsplittable demand obeys facility capacity; pay allocation cost plus each used facility's opening charge. | Client assignment vectors |
| Quadratic assignment (QAP) | A permutation of facilities at locations; sum all ordered distance × assigned-flow products, including diagonals and asymmetric entries. | Location assignments |
| Car sequencing | Preserve class multiplicities; minimize total excess above each option's ratio over every complete sliding window. Overloads are soft penalties. | Blocks of eight positions |
| Simple assembly-line balancing (SALBP) | Capacity is cycle time per workstation; predecessor station ≤ successor station; minimize occupied workstations. | Task-to-station vectors |
| Steel-slab design | Partition orders; each slab has at most two distinct colors and a supported capacity; minimize unused steel rounded to the smallest fitting slab size. Empty slabs cost zero. | Order assignment vectors, coupled load blocks |
| Social golfer | Exactly one group per golfer per week, fixed group sizes; minimize sum of redundant pair meetings beyond the first meeting. | Weekly group assignments |

Each objective is independently recomputed from the reconstructed domain solution, not from backend
expressions or a claimed solver objective. Constraint checks likewise use the original assignments,
capacities, precedences, options, classes and pair counts. Social golfer's public page has inconsistent
explanatory prose about a maximum-pair objective; this adapter follows its actual sum-of-redundancies
objective. Car windows are not turned into hard constraints, and steel colors are not CBPP's
one-item-per-color constraint.

Problem specifications and input formats:
[FLP](https://www.hexaly.com/templates/facility-location-problem-flp),
[CFLP](https://www.hexaly.com/templates/capacitated-facility-location-problem-cflp),
[QAP](https://www.hexaly.com/templates/quadratic-assignment-problem-qap),
[car sequencing](https://www.hexaly.com/templates/car-sequencing),
[SALBP](https://www.hexaly.com/templates/simple-assembly-line-balancing-problem-salbp),
[steel slabs](https://www.hexaly.com/templates/steel-mill-slab-design-problem),
[social golfer](https://www.hexaly.com/templates/social-golfer-problem).
Only synthetic fixtures and result/hash evidence are committed, not vendor implementation code,
licenses, client data or public input archives.

## Public API

```python
from pathopt import read_discrete

instance = read_discrete("instance_n20_1.alb", "salbp")
result = instance.solve(seconds=10, workers=4, seed=0)
if result.solution is not None:
    print(instance.evaluate(result.solution), result.proof_scope)
```

Typed constructors are `FacilityLocation`, `CapacitatedFacilityLocation`, `QuadraticAssignment`,
`CarSequencing`, `AssemblyLineBalancing`, `SteelSlab` and `SocialGolfer`. `read_discrete` accepts either
the short family code or its full catalogue ID. Defaults run without a proprietary dependency:

```sh
python examples/sdk/discrete_problem.py
python examples/sdk/discrete_problem.py --family salbp --input instance_n20_1.alb --seconds 10 --workers 4
```

`instance.build()` exposes a `BuiltTemplate`: its public `model` uses the ordinary `Model` API,
so users can register their own generators, choose generation/selection settings, inspect path blocks,
and use existing checkpoint/resume/progress interfaces. `encode` maps a domain solution to a complete
named integer assignment; `decode` reconstructs the domain solution. The convenience `solve` combines
a validated seed, bounded domain-swap search and CP-SAT/LNS with exact restricted-bank selection.
`continuous=True` uses the existing asynchronous scheduler. Global capacities and nonlinear lookup
interactions stay in the generalized master; they are not discarded to force a pure MWIS reduction.
A current-bank proof is not promoted to original optimality. A fully validated zero objective can
be globally certified because all seven original objectives are nonnegative.

## Integer table lookup and retention performance

`Model.element(integer_constants, index)` adds an exact table expression. The compiler bounds-checks
integral indices and materializes composite indices; Python validation rejects out-of-range access
instead of wrapping. Hypergraph dependency extraction includes every variable in the index, including
cross-block QAP flows and social pair-meeting expressions. Non-additive terms remain exact symbolic
relations in the master. Fractional/out-of-range indices and malformed tables fail clearly.

Profiling the first public FLP solve exposed full-objective evaluation per partial candidate during
bank admission. The new opt-in `Model(..., candidate_ranking="neutral")` avoids those counterfactual
ranking evaluations. It changes the retention heuristic only: original constraints, KPI evaluation,
master optimization, incumbent comparisons and final validation are unchanged. The existing default
`candidate_ranking="objective"` remains available and unchanged for existing clients. All seven new
adapters explicitly select neutral ranking. Exhaustive and end-to-end tests check that exact objective
values and cross-block interactions are preserved. A five-second local public FLP check now admits
all 100 seed paths, improves 8,322 to 6,131, and returns within budget; this local observation is not
a matched vendor speed claim.

## Public input and correctness audit

All **318** archive inputs parse and their constructed starting solutions independently validate:
25 FLP, 4 CFLP, 33 QAP, 66 car-sequencing, 10 SALBP, 142 steel-slab and 38 social-golfer inputs.
The audit does not claim every input passes the model expansion limits or is fast to optimize.
Two cases per family were selected before comparison outcomes, ordered by declared model size and
filename, rather than by PATH performance. All fourteen selected inputs compile and their initial
solutions agree under original evaluation and the algebraic model.
[Reader hashes and compile audit](evidence/discrete-readers-20261208.json).

Tiny exhaustive domain enumeration independently checks optimum values, with every feasible tiny
solution checked against its encoding (up to safe compression of workstation labels). Tests retain
asymmetric/diagonal QAP contributions, exact decimal CFLP coefficients, soft car overload magnitudes,
slab rounding and color distinctions, total social redundancies, infeasible capacity, malformed IDs,
cyclic precedence, lookup bounds and bank scope. Failed greedy construction is not an infeasibility
proof. The SDK can search without a feasible seed when greedy construction fails.

## Matched comparison protocol

The corrected Energy1 screen uses fourteen preselected public inputs, three seeds, five-second
wall budgets and a four-worker allowance, with sequential method execution and rotated method order.
Input parsing/imports and the shared per-user license queue are outside the solve timer; model
construction, seed construction, search and validation are included. Common starting solutions are
identical for all three methods. The shared server is busy and is not a dedicated timing environment.

CP-SAT solves the same complete algebraic IR used by PATH's CP-LNS generator, without restricting it
to a path bank. It is an orchestration baseline, not an independently strengthened formulation.
The optional Hexaly comparison uses an independently written algebraic IR interpreter; it is not a
reproduction of vendor-tuned set/list formulations. No Hexaly runtime is used inside PATH.
The new adapters are Python/CP-backed; this is not seven new Rust kernels or native-only performance.
Only observations within the requested budget count toward cutoff scores. Final values, overruns,
errors, proof scope and traces remain visible. The first preliminary screen was stopped after profiling. A second completed screen exposed CP-SAT
9.15 QAP presolve exceptions and car-sequencing callback objective mismatches; its failed trials are
retained, not counted as successful comparisons. Local reproductions passed with presolve disabled.
All seven adapters explicitly set `cp_presolve=False`, and the final screen applies the same policy
to both PATH's generation/master and the direct CP-SAT baseline. This is an explicit compatibility
setting, not omission of constraints or objective checks. Known upstream reports describe related
[presolve exceptions](https://github.com/google/or-tools/issues/5288) and
[linear-maximum objective mismatches](https://github.com/google/or-tools/issues/5453).
These reports do not by themselves prove the cause of every observed failure. Every final trial
still requires independent original feasibility and objective agreement.

## Completed screen — 126 independently validated trials

All 126 final solutions replay against the original local inputs and their SHA-256 hashes agree.
No final-screen errors occurred. Median objectives at the five-second cutoff:

| Family / public input | PATH | CP-SAT | Hexaly |
|---|---:|---:|---:|
| flp / pmed1.in | 7,406 | 5,819 | 5,819 |
| flp / pmed2.in | 6,518 | 4,105 | 4,093 |
| cflp / cap61 | 932,615.75 | 932,615.75 | 932,615.75 |
| cflp / cap62 | 977,799.4 | 977,799.4 | 977,799.4 |
| qap / esc32e.dat | 2 | 2 | 2 |
| qap / esc32g.dat | 6 | 6 | 6 |
| car / 41_66.in | 130 | 248 | 0 |
| car / carseq_100_8_20_19.in | 218 | 348 | 7 |
| salbp / instance_n20_1.alb | 3 | 3 | 3 |
| salbp / instance_n20_17.alb | 10 | 10 | 10 |
| steel / 12orderproblem.in | 0 | 0 | 0 |
| steel / 13orderproblem.in | 0 | 0 | 0 |
| social / c_4_3_3.in | 0 | 0 | 0 |
| social / h_6_3_8.in | 63 | 68 | 3 |

Across these fourteen selected cases, PATH has **nine joint quality ties and zero strict joint
quality wins**. It beats the direct CP-SAT baseline on both car-sequencing cases and the larger social
golfer case, loses to CP-SAT on both FLP cases, and ties CP-SAT on nine. Against this Hexaly model it
ties nine and loses five. These are development-screen medians, not statistical family certifications.

Important remaining gaps are FLP quality, car sequencing and larger social golfer quality against
Hexaly, tighter domain-specific generation, stronger independent baseline formulations, and avoiding
unnecessary full-budget orchestration after an original optimality certificate becomes available.
CFLP/SALBP/steel/small-social return times favor the comparators; keeping PATH running for its configured
budget is not a convergence-speed win. Full traces and return-time overruns remain in the evidence.

[Final trials, original-input replay and superseded failures](evidence/discrete-screen-20261208.json).
The frozen final source hashes match source commit `3263968`. Python 3.14.10, OR-Tools 9.15.6755 and
licensed Hexaly versions are retained in the machine-readable environment record. No license content
or vendor implementation is included.

## Operating boundaries

Readers reject wrong/truncated/trailing records, duplicate or unknown IDs and unsupported dimensions.
Files are limited to 64 MiB, matrices to two million cells, model expansions generally to 250,000
cells, and QAP lookup expansions to eight million entries. Table constants are bounded integers;
CFLP decimal costs/loads are scaled exactly with at most six decimal places. Numeric objective
envelopes are bounded. Supported input limits differ from model expansion limits and useful runtime
limits. Large-model construction and cooperative Python hooks can overrun a deadline; results retain
elapsed time rather than claiming a hard real-time service guarantee. More specialized native/domain
generators, representative held-out tuning and production integration remain follow-up work.


## Release checks

Source commit `3263968` passed both [push CI](https://github.com/itamaropmed/PATH/actions/runs/48087327777)
and [PR CI](https://github.com/itamaropmed/PATH/actions/runs/48087311840): 603 Python tests, 17 explicit
licensed skips, 36 Rust tests and one manual profile ignored, plus configured examples, lint, format,
Clippy and package installation checks. The final wheel was independently imported and used for a
validated safe-policy solve. Native source is unchanged; the production parity gates remain open.
