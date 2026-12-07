# Optional native job-shop block search — SDK 0.2.10

This policy targets PATH's measured native job-shop gap. It is experimental; the existing Python/CP
portfolio and the legacy native adjacent-swap policy remain available. Build `pathopt-jobshop` with
Cargo and set `PATHOPT_JOBSHOP_BIN`. No Hexaly call occurs inside PATH.

```python
from pathopt import PluginSpec, load_schedule

model = load_schedule("job-shop-scheduling-problem-jssp", "ft20.txt")
result = model.solve(
    seconds=12, workers=4, seed=0,
    generators=(PluginSpec(name="mode_schedule_jobshop_native",
                          parameters={"policy": "critical_blocks"}),),
)
print(result.objective.raw, result.proof_scope, result.errors)
```

The default plugin policy stays `adjacent`. Checkpoint state records the selected policy; mismatched
policies or warm-up settings cannot silently resume the old search. Old checkpoints without a policy
retain the legacy meaning. Native RNG/tabu/elite internals are not checkpointed: slices and restores
restart from the validated PATH incumbent and SDK seed stream.

## Algorithm and scope

The Rust kernel retains the original precedence graph and fixed machine partition. A reusable workspace
computes earliest starts, reverse longest-path tails, cycle detection and exact makespan for each proposed
machine sequence. Maximal tight machine blocks are found across the critical graph. Candidate moves
insert a block endpoint across its block or an interior operation at a boundary; a few random insertions
also explore outside the critical blocks. All candidates are exactly rescored, including cycle checks.
No approximate move score is treated as a feasible solution.

Tabu attributes cover operation pairs whose order was reversed. Global improvement allows aspiration;
equal makespans use critical-operation count and total earliest-start time only as search tie-breakers.
These do not change the user's objective. A bounded eight-schedule elite pool supports restart kicks;
other restarts construct active schedules through randomized earliest-completion machine conflict sets.
Precedence-only critical-path and machine-work lower bounds can stop native search when attained.
The response still reports heuristic improvements, not an exact-search proof.

This is an original variant inspired by [Nowicki and Smutnicki's critical-block tabu search](https://doi.org/10.1287/mnsc.42.6.797)
and [Giffler and Thompson's active-schedule construction](https://doi.org/10.1287/opre.8.4.487).
It is not a reproduction of either published algorithm or a proprietary implementation.

Supported: positive fixed durations, one fixed unary machine per operation, and a precedence DAG.
Machine alternatives, resource capacity above one, releases/deadlines, consumable resources and common
permutation variants are explicitly refused. Rust allows up to 10,000 operations/machine rows, one million
precedence edges, a 16 MiB JSON request and a checked i64 duration sum. Those are implementation
limits, not guarantees of useful search speed at every limit. Each subprocess runs one CPU thread;
SDK parallel seeds share the requested total allowance. Python independently decodes every returned
improvement and checks original task coverage, machine ownership, precedence, cycles, capacity and score.

## Pilot and acceptance

A frozen native-only pilot uses ft10 and ft20, three seeds, three seconds and one native worker per
method, alternating policy order. Median makespan: ft10 1,015 (legacy) versus 972 (blocks);
ft20 1,554 versus 1,178. These exclude normal SDK bank/master work, include development instances,
and do not establish a win over CP-SAT or Hexaly. Full logs and source hashes are retained on Energy1
under `~/studies/path_jobshop_blocks_20261207`; the pilot and full-SDK phases remain separate.

[Compact pilot evidence](evidence/jobshop-blocks-pilot-20261207.json) retains every score improvement, source/binary hashes and final-order hashes. Legacy evaluation counters are zero because that policy does not instrument them; iteration counts across different neighborhoods are not equal units of work.

The full-SDK acceptance study freezes the policy before sampling la09, la06 and orb05 (seed 20261207),
adds known ft10/ft20/la36, and runs three seeds at twelve seconds with a four-worker ceiling. It compares
default PATH, legacy native PATH, block native PATH, original CP-SAT and structured Hexaly: 90 trials.
Method order rotates, license waits occur outside every method's timed solve, setup/validation are timed,
and late results remain separate from cutoff quality. These are additional evaluations of public instances,
not a claim that their families or parameters were unknown in all previous research.

A launcher error re-executed an unguarded runpy wrapper during multiprocessing spawn and blocked on the
parent-held license lock before any scores were saved. Only that study-owned process group was stopped.
The corrected launcher uses the module's guarded entry point; the frozen algorithm and manifest were
unchanged. The failure log is retained separately. Do not interpret the aborted launch as solver results.

Correctness gates include exhaustive tiny machine-order/DAG scoring against independent relaxation,
reversible insertion checks, zero-budget/warm preservation, malformed requests, decoded whole-SDK solutions,
policy-bound checkpoints and HTTP refusal of unsupported variants. A completed bank solve does not prove
the original job shop optimum. Whole-family performance remains unestablished until the campaign is reviewed.


The pilot snapshot identifies as SDK 0.2.9/native 0.1.6 development code. The full-SDK snapshot
also adds bound-based native stopping and out-of-timer license queuing; frozen source hashes
identify both versions. The 0.2.10/0.1.7 release adds the service and Python lower-bound helper
without changing that full-SDK search kernel.


## Completed whole-SDK observations — 90 trials

[Full compact evidence](evidence/jobshop-blocks-20261207.json) retains all 90 trial records, original
input/source/binary hashes, traces, final-solution hashes and independent replay results. Every final
schedule passed original coverage, precedence, capacity, makespan and input-hash checks. All trials
completed without recorded errors. The six cases use three seeds, twelve seconds and four declared
workers per method. Scores are median makespans at cutoff; late observations remain separate.

| Case | Default PATH | Legacy native PATH | Block native PATH | CP-SAT | Structured Hexaly |
|---|---:|---:|---:|---:|---:|
| ft10 | 940 | 984 | 939 | 930 | 940 |
| ft20 | 1173 | 1554 | 1173 | 1165 | 1175 |
| la36 | 1296 | 1334 | 1297 | 1268 | 1291 |
| la09 | 951 | 951 | 951 | 951 | 951 |
| la06 | 926 | 926 | 926 | 926 | 926 |
| orb05 | 887 | 904 | 891 | 887 | 898 |

Block search improves the old native policy on four cases and ties on two. Against Hexaly it has
three wins, two ties and one loss; against CP-SAT it has four losses and two ties. Against default
PATH it has one win, three ties and two losses. These are six-case development observations, not
significance tests, vendor benchmark reproductions or whole-family certification. The new policy
remains experimental; the default portfolio is preserved. No seed/error/late outcome is dropped.

The simple bound-attaining cases exposed a public API speed gap: scheduling continued spending
its full budget after reaching an independent original bound. The kernel's internal early exit did
not terminate the SDK loop. SDK 0.2.11 addresses that separately; see [normal and certified stopping](early-stopping.md).
The 0.2.10 frozen sources and results above remain unchanged and are not pooled with that follow-up.
