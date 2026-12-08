# Cooperative job-shop search — SDK 0.2.12 / Rust 0.1.8

PATH now supports a run-owned complete-model proof source alongside its ordinary candidate bank,
hypergraph/global master and independent final validation. This is an opt-in job-shop strategy; it
is not a native-only solver result and it never calls Hexaly. CP-SAT is an explicit PATH backend.
The existing default portfolio is preserved while broader evidence is collected.

## Use

```python
from pathopt import PluginSpec, load_schedule

model = load_schedule("job-shop-scheduling-problem-jssp", "ft20.txt")
result = model.solve(
    seconds=12, workers=4, seed=0,
    generators=(PluginSpec(
        name="mode_schedule_jobshop_cooperative",
        parameters={"native_fraction": 0},  # CP-only generation ablation
    ),),
    capture_hypergraph=True,
)
print(result.objective.raw, result.proof_scope, result.elapsed_s)
```

Use `jobshop_cooperative=True, native_executable="/trusted/path/pathopt-jobshop"` instead of explicit
generators for the default Rust critical-block warm-up followed by complete CP search. Explicit plugin
parameters also accept `native_fraction` (default 0.2), `native_max_s` (0.6), `native_policy`
(`adjacent`, `critical_blocks`, `critical_boundary`), `strict_improvement` (False), and
`compact_model` (False). The boundary and compact variants remain experimental; neither is automatically selected from
the best result on each instance. `examples/sdk/jobshop_cooperative.py` runs without a native binary.

All native and CP stages run sequentially under the same worker ceiling. Candidate proposals enter
the normal PATH bank and complete-solution validator. Selection can recombine compatible paths.
The generator's complete CP model fixes no machine order, operation start or operation mode. It
retains a validated incumbent ceiling; the optional strict variant asks for a smaller makespan.
Only an original-model OPTIMAL result, or complete strict-improvement infeasibility with an already
validated incumbent, can establish a stronger original makespan certificate. Restricted-bank or
neighborhood infeasibility cannot. Timeouts and UNKNOWN do not create certificates.

The source binds to one exact problem fingerprint. Restoring a checkpoint revalidates its candidate
and discards proof claims. Registry bindings are run-owned; reusing an application registry cannot
reuse another problem's certificate. Unsupported flexible machines, releases, deadlines, consumable
resources, non-unary capacities, extra rules/objectives and permutation variants are refused. A
complete-model INFEASIBLE result without an incumbent currently remains a diagnostic on a
NO_FEASIBLE_SOLUTION return; it is not presented as a finite optimum or a new public status.

## Budget and convergence changes

`ModeScheduleModel.solve(checkpoint_interval_s=...)` now allows finite positive checkpoint durations.
The cooperative strategy defaults to intervals up to twelve seconds rather than repeatedly restarting
its complete search after very short slices. Other defaults retain their previous intervals.
A quick seed generator returns its unused allowance to later generators in the same checkpoint.
The engine checks for a new certificate even if the primal objective did not change.
Overall deadlines, validation reserve, master allocation, cancellation and cleanup still apply.
`stop_when_proven=False` disables the wrapper's certificate-based early termination.

## Six-case comparison — 108 completed trials

[Complete compact evidence](evidence/jobshop-cooperative-20261208.json) includes every trial, trace,
source/configuration hashes, input hashes, errors, cutoff quality, API time, proof scope and independent
final-schedule replays. All 108 final schedules passed local replay against original public inputs.
All trials completed without recorded errors. Energy1 ran methods sequentially with a four-worker
ceiling, twelve-second limits, three seeds and rotated method order. Common seed construction,
model building, bank work and validation are timed; license waits are outside each method's solve.

These six public cases were already used during development. There is no held-out, all-family,
statistical-significance or all-76 claim. The frozen `source-v2` implementation predates the optional
compact-model and boundary-policy additions; those were not used in this comparison. The initial
launch supplied the wrong license environment-variable name and was aborted after 22 partial trial
records. Its logs/results remain on Energy1 and are excluded from the corrected comparison rather
than counted as PATH wins. The corrected launch uses `HX_LICENSE_PATH`; license contents are never
read or copied by the runner or committed.

Median makespan at the cutoff:

| Case | Existing PATH | Rust + complete CP | Strict CP hybrid | PATH CP-only | Standalone CP-SAT | Structured Hexaly |
|---|---:|---:|---:|---:|---:|---:|
| ft10 | 944 | 930 | 930 | 930 | 930 | 940 |
| ft20 | 1165 | 1165 | 1165 | 1165 | 1165 | 1175 |
| la36 | 1292 | 1268 | 1268 | 1268 | 1268 | 1291 |
| la09 | 951 | 951 | 951 | 951 | 951 | 951 |
| la06 | 926 | 926 | 926 | 926 | 926 | 926 |
| orb05 | 887 | 887 | 887 | 887 | 887 | 898 |

Median end-to-end API seconds for the non-strict policies and competitors:

| Case | Existing PATH | Rust + complete CP | PATH CP-only | Standalone CP-SAT | Structured Hexaly |
|---|---:|---:|---:|---:|---:|
| ft10 | 11.4110 | 4.2221 | 4.0669 | 5.5017 | 12.0219 |
| ft20 | 11.4210 | 3.4911 | 2.8829 | 3.4868 | 12.0163 |
| la36 | 11.4325 | 4.8209 | 4.9121 | 5.7117 | 12.0245 |
| la09 | 0.2826 | 0.0846 | 0.0850 | 0.0396 | 0.2105 |
| la06 | 0.2605 | 0.0781 | 0.0826 | 0.0304 | 0.2106 |
| orb05 | 11.4166 | 2.9945 | 1.7194 | 1.6369 | 12.0218 |

PATH CP-only matches CP-SAT's score and returns a global certificate in all eighteen runs. The
Rust warm-up hybrid certifies seventeen of eighteen; strict improvement certifies sixteen. PATH
CP-only has lower median API time than standalone CP-SAT on three cases and higher time on three;
CP-SAT remains especially faster on the easy cases. Against this Hexaly model, PATH CP-only has
four strict quality wins and two ties, and lower API time on six. Shared-server timing, solver seed
streams, schedules, and different stopping behavior limit causal speed claims. Differences do not
establish that the Rust warm-up adds value; the CP-only ablation is essential.

The earlier 90-trial native study and 0.2.11 stopping studies remain separate evidence. Do not pool
phases or choose the best method per case to invent a single PATH win count.

## Experimental native boundary policy

The new Rust `critical_boundary` policy examines adjacent pairs at both ends of tight critical
machine blocks, periodically returning to the broader insertion neighborhood. Every proposal still
receives an exact DAG/cycle/makespan evaluation; the original feasible best remains protected. This
is an original variant inspired by published [critical-block tabu search](https://doi.org/10.1287/mnsc.42.6.797),
not a reproduction of the paper or a proprietary solver.

A local native-only pilot (three seconds, one thread, seeds 0/1/2) reports median ft10 makespan
943 for broad blocks versus 945 for boundary moves; ft20 improves from 1178 to 1165. All returned
improvements were independently decoded and validated. More iterations reflect a smaller neighborhood,
not an equivalent unit of search work. [Pilot evidence](evidence/jobshop-boundary-pilot-20261208.json)
retains all outcomes. Mixed results keep this policy opt-in; no full-SDK/vendor speed claim follows.
The HTTP service offers `strategy="boundary"` with a server-owned binary.

## Experimental compact original encoding

`mode_cp_model(..., compact_jobshop=True)` uses mandatory intervals, machine no-overlap constraints,
precedence-derived head/tail windows and a validated incumbent horizon. All original machine orders
remain free. The cooperative generator selects it with `compact_model=True`. Other variants retain
the general encoding. Tiny exhaustive machine-order tests compare both encodings with and without
incumbents and check original infeasibility. A [local single-seed probe](evidence/jobshop-compact-pilot-20261208.json) roughly halved variables and
reduced constraints by two-thirds, but solve times were slightly slower on its three examples. It
therefore remains opt-in and is not used to strengthen only PATH's comparator model.

The catalogue remains sixteen executable runners and sixty implementation gaps. This work improves
one supported problem family; production bridge parity and service durability remain separate gates.


## Final-source release confirmation — 54 further trials

[Release evidence](evidence/jobshop-cooperative-release-20261208.json) repeats the six cases with
three seeds, twelve-second limits and four-worker ceilings, using PATH CP-only, standalone CP-SAT
and structured Hexaly. All critical Python/Rust/runner source hashes exactly match release commit
`bf4cbcb`. The optional compact model and native boundary policy are not used. All 54 final schedules
passed independent local replay, every input hash matched, there were no recorded errors, and the
Energy1 study process finished. This is a separate confirmation, not pooled with the earlier phase.

All eighteen PATH runs and all eighteen standalone CP-SAT runs returned global optimum certificates.
Hexaly's medians remain 940, 1175, 1291, 951, 926 and 898 on ft10, ft20, la36, la09, la06 and orb05
respectively; PATH's corresponding medians remain 930, 1165, 1268, 951, 926 and 887. Thus the same
four quality wins/two ties against this Hexaly model, and six quality ties against CP-SAT, repeat.

Median public-API seconds (including setup, cleanup and final validation):

| Case | PATH CP-only | Standalone CP-SAT | Structured Hexaly |
|---|---:|---:|---:|
| ft10 | 4.0065 | 5.3021 | 12.0189 |
| ft20 | 3.5914 | 2.6279 | 12.0193 |
| la36 | 4.2679 | 4.3228 | 12.0144 |
| la09 | 0.0782 | 0.0415 | 0.1957 |
| la06 | 0.0731 | 0.0282 | 0.1951 |
| orb05 | 1.7749 | 1.8021 | 12.0214 |

The ft10 median is about 24% lower than standalone CP-SAT. CP-SAT is faster on ft20 and the two
easy cases; la36/orb05 differences are small and should be treated as near ties on this shared
server. In particular, ft20 reverses the first phase's timing ordering. These observations do not
establish a universal speed win, an independent Rust advantage, or all-family superiority. Across
the two corrected phases, 162 final schedules passed original replay; the aborted launch remains
separate. The existing default PATH portfolio is not automatically replaced with the best variant.
