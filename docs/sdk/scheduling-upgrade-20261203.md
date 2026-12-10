# Native scheduling development — 2026-12-03

SDK 0.2.8 / native 0.1.5 adds opt-in RCPSP search policies and a bounded complementary-policy portfolio. Standalone PATH never calls Hexaly. All proposals still pass the original independent schedule validator, candidate-bank admission and exact restricted-bank master. HTTP service coverage remains routing and Max-Cut; these scheduling additions are library/plugin interfaces.

## Five-case RCPSP comparison

Sixty full-SDK trials: five public RG300 instances, seeds 0–2, twenty seconds and eight workers per method. Compare the previous native kernel, the upgraded diversified native kernel, the existing exact CP-SAT interval/cumulative formulation, and the licensed original Hexaly interval formulation. Method order rotates between seeds. Input, construction, native startup, validation and master time are accounted for by the experiment; input parsing/imports precede the timed solve. Scores are trace observations by the cutoff; late final observations do not establish a score.

| Instance | Previous native PATH | Diversified native PATH | CP-SAT | Hexaly |
|---|---:|---:|---:|---:|
| RG300_109 | 1,099 | **1,079** | 1,154 | 1,091 |
| RG300_295 | **878** | 891 | 904 | 894 |
| RG300_235 | 870 | **868** | 881 | 872 |
| RG300_409 | 282 | **280** | 290 | 289 |
| RG300_171 | **192** | 193 | 195 | 195 |

The upgraded policy strictly beats both tested competitors on all five median scores; the previous native policy does so on four. The upgraded policy improves the previous native median on three cases and regresses on two. Its gains against Hexaly range from 0.34% to 3.11%; this does not justify replacing the old policy everywhere.

The five filenames originate from the earlier reproducible random sample of 480 RG300 inputs. RG300_109 and RG300_295 were used for the new kernel's development pilot; the other three were additional configuration evaluations after the policy was selected. They are previously known benchmark instances, not unseen problem families or a broad independent test set. The earlier 60-second default-PATH study used a different search pipeline and remains unchanged; these results do not retroactively replace it.

The native-only pilot contained twelve trials with a six-second helper budget and eight workers. It favored the new policy on RG300_109 but not RG300_295 by median. That led to retaining some workers on the old search. Native-only timings exclude normal SDK bank/master work and are not headline SDK comparisons.

### What changed

The project kernel reuses resource-profile allocation and polls the deadline inside long feasibility scans. Optional diversified search adds sequence insertion, elite-rank recombination, backward scheduling and randomized longest-tail starts. The elite pool retains at most eight schedules. Some workers retain the earlier start-priority perturbation policy, and all share a best native incumbent. The final returned schedules are checked again by Python before becoming bank candidates. Native analytic bounds are independently recomputed before they can stop generation; bank proofs remain bank-scoped.

```python
result = project.solve(
    seconds=20, workers=8, native=True, native_adaptive=True,
)
```

Build `pathopt-project` and set `PATHOPT_PROJECT_BIN`. The Python-only default remains available and unchanged.

## Complementary-policy follow-up

The SDK also provides `native_portfolio=True`: split the same total worker ceiling between the original and diversified native policies, validate both policies' results, and send the latest incumbent to both in the next slice. This is inter-slice cooperation, not LP dual pricing. With eight workers the two subprocesses receive four workers each; the diversified subprocess itself retains one worker on the earlier policy. Single-worker configurations alternate policies between slices.

```python
result = project.solve(
    seconds=20, workers=8, native=True, native_portfolio=True,
)
```

The follow-up selects RG300_109, RG300_295 and RG300_235 after inspecting the initial policy tradeoffs. It is explicitly exploratory. It repeats CP-SAT and Hexaly under the same twenty-second/eight-worker/three-seed configuration. Its scores must not be pooled with the earlier phase to choose a post-hoc best score.

| Instance | PATH native portfolio | CP-SAT | Hexaly |
|---|---:|---:|---:|
| RG300_109 | **1,078** | 1,157 | 1,091 |
| RG300_295 | **884** | 904 | 892 |
| RG300_235 | **869** | 883 | 872 |

The portfolio strictly beats both tested competitors on all three median scores. This supports offering it as an optional complementary policy, not a claim that it always beats either component: compare policies within a fresh matched study rather than pooling the best outcome across these phases.

## Job-shop experiment: performance gate not passed

Thirty-six full-SDK trials: ft10, ft20 and la36; seeds 0–2; fifteen seconds and eight workers. The experiment connects the existing Rust critical-path tabu kernel to normal job-block candidates and the exact PATH scheduling master. Decoding independently verifies the machine partition, original precedence, absence of cycles, resource capacities and objective. Releases, deadlines, multiple machine alternatives, nonrenewable consumption and common-permutation variants are refused.

| Instance | Default PATH | Experimental native PATH | CP-SAT | Hexaly structured |
|---|---:|---:|---:|---:|
| ft10 | **930** | 945 | **930** | 940 |
| ft20 | **1,165** | 1,554 | **1,165** | 1,175 |
| la36 | **1,268** | 1,292 | **1,268** | 1,281 |

CP-SAT proves the displayed optima in this comparison. The experimental kernel is worse than the existing PATH portfolio on all three median scores. It is retained as an explicit `mode_schedule_jobshop_native` plugin for further research; a proposed convenience flag was removed before release, and the existing defaults remain unchanged. These results do not demonstrate a native job-shop performance improvement. The default PATH results at fifteen seconds/eight workers are not a controlled improvement over the earlier twelve-second/four-worker screen.

## Reproducibility, service hardening and limits

The service shutdown path now retains its process reference during concurrent reaping and records successful process-group termination so that cancellation/close does not signal a stale group identifier twice. Deterministic regressions cover both cases. Checkpoint tests bind native search policies and validate restored counters without partial mutation. Worker-allocation tests verify that portfolio budgets sum to the supplied ceiling and each job-shop subprocess receives one worker.

The comparison utility rejects unequal input hashes, budgets or worker ceilings and does not count incomplete/failed seed sets as wins. It recomputes cutoff scores from traces rather than trusting an optimistic stored final value.

All studies ran sequentially on shared Energy1, with 256 logical CPUs. The first RCPSP phase recorded one-minute loads of 266.63–339.55 and a maximum elapsed-time overrun of 0.060 seconds. These are quality/development observations, not dedicated-host speed estimates, statistical significance tests or reproductions of vendor-tuned benchmark configurations. No claim covers all 76 catalogue entries or all RCPSP variants. The public runner count remains fifteen.

The first two frozen search snapshots identify as SDK 0.2.7/native 0.1.4 development code, before the release version bump; the portfolio snapshot uses SDK 0.2.8/native 0.1.5. Frozen sources and binary hashes identify the actual implementations. Subsequent release changes add checkpoint/bound validation, correct leaf worker accounting, and keep the job-shop plugin explicitly experimental without changing the evaluated search kernel. The prototype job-shop convenience flag exists only in its frozen study snapshot.

[Machine-readable evidence](evidence/scheduling-upgrade-20261203.json) retains all 123 full-SDK trial records, the twelve kernel-pilot rows, configurations, objective traces, bound changes/endpoints, proof scopes, errors, source/binary hashes and local full-record hashes. Consecutive unchanged bound observations are compressed in Git; the hashed full local/server records retain every observation. Every full-SDK trial completed without recorded errors. Across all three phases, the maximum elapsed-time overrun was 0.120 seconds; only trace observations at or before the scoring cutoff are counted. For example, the portfolio follow-up CP-SAT medians are 1,157 and 883 on RG300_109/RG300_235 after excluding late improvements, rather than the more optimistic final-return values. The common model validator checks original objective/feasibility; no cross-method score conversion is used. The three-trial development smoke is retained on the server separately.

Raw public-data observations, configurations, frozen sources and build logs remain under Energy1 `~/studies/path_project_upgrade_20261203`, `~/studies/path_jobshop_upgrade_20261203`, and `~/studies/path_project_portfolio_20261203`. Full local records are in the workspace folder `PATH solver development 20261203`. No license contents or private client inputs are committed.
