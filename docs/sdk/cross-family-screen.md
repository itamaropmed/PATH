# Cross-family development screening — 2026-12-01

This is a public-data development screen of 12 supported configurations, not all 76 templates or a production robustness certification. Each case uses three seeds (0, 1, 2), six seconds per solver, eight declared workers, except advertising with one worker for every solver. Method order rotates between seeds. One instance per family is insufficient to establish family-wide superiority.

PATH 0.2.4 / native 0.1.2, OR-Tools 9.15.6755, licensed Hexaly 15.0.20261109. Compared implementations use the original SDK comparison models, not vendor-tuned benchmark reproductions. Generic Rust bank bounds apply only to compatible additive bank models; this screen does not isolate their performance impact on all domain pipelines.

Values below are medians of independently validated trace objectives observed by the six-second cutoff. Advertising maximizes profit; the other families minimize their own objectives. Do not compare objective magnitudes across families. Seed-only fallback incumbents are retained and identified in the machine-readable evidence, not represented as solver-found improvements.

| Family | Instance | PATH | CP-SAT | Hexaly |
|---|---|---:|---:|---:|
| Advertising | `ad_campaign_50x100.txt` | 3,688.8 | 3,544.885 | 3,637.008 |
| Aircraft landing | `airland9.txt` | 6,761.01 | 10,281.55 | 7,270.13 |
| Batch scheduling | `5_2-000.nfb` | 469 | 469 | 469 |
| Scalar packing | `csBB125_7.txt` | 469 | unsupported | 468 |
| Vector packing | `model_a2_5_first_fit.txt` | 25 | 30 | 25 |
| RCPSP | `RG300_77.rcp` | 853 | 888 | 857 |
| Job shop | `ft10.json` | 938 | 930 | 954 |
| Flow shop | `tai50_10.txt` | 3,025 | 3,731 | 3,097 |
| Flexible job shop | `Mk02.fjs` | 29 | 27 | 29 |
| Parallel machines | `p_cmax-n120-m3.txt` | 38,447 | 38,447 | 38,447 |
| Open shop | `tai55_1.txt` | 262 | 262 | 262 |
| Multimode RCPSP | `j3019_2.mm` | 21 | 21 | 21 |

On median objectives: versus Hexaly, five wins, six ties, one loss; versus CP-SAT, five wins, four ties, two losses and one unsupported case. These are per-instance development observations, not significance tests or a replacement for the historical scorecard. Aircraft, project, job-shop and other results vary across seeds.

The CP-SAT assignment packing formulation exceeds its configured matrix-size limit on `csBB125_7`. Its common seed is excluded from CP-SAT comparisons. Advertising CP-SAT uses the explicitly quantized profit formulation (reported error bound 0.00005); the original profit evaluator determines displayed values.

The host has 256 CPUs; observed one-minute load ranged from 191.69 to 304.17. All implementations include setup/validation overhead. Maximum observed elapsed time was 8.454 seconds. Late observations are excluded from the cutoff score. An equal final objective does not imply equal speed or proof strength: several CP-SAT/Hexaly cases prove optimality and terminate early while PATH continues searching.

[Machine-readable observations](evidence/cross-family-screen-20261201.json) preserve per-seed values, statuses, errors, elapsed times, seed-only flags and the full-record hash. Full raw traces, source hashes, manifests and guarded study runners are retained under the dated local study artifacts and `~/studies/path_cross_family_20261201` on Energy1. No licenses, proprietary solver implementation or patient data are included.

Next performance targets are scalar packing, job-shop search, flexible-job-shop consistency, reliable stopping with independent global bounds, and multi-instance held-out comparisons. Routing/assignment have tiny exact reference tests in this release; they are not scalable public benchmark evidence. Remaining catalogue families still require explicit model, validator and benchmark gates.
