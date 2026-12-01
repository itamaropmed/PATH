# PATH documentation and product website

Claude's documentation is preserved in `index.html` and expanded with six guided tutorials. The matching product site and persistent account/license portal source live under `web/portal`.

Tutorial sources are `tutorials.json` and the runnable scripts in `examples/sdk/tutorials`. The examples teach variables, units, constraints, weighted objectives, path blocks, three scheduling problems, five generation interfaces and real bank-size exploration. SDK regression checks cover the teaching models, all five generators and honest inconclusive calibration behavior.

Benchmark statements are restricted to the recorded 2026-12-01 development screen: aircraft `airland9`, RCPSP `RG300_77`, and flow shop `tai50_10` had better median cutoff objectives than both comparison implementations. These are instance-specific three-seed observations from the historical SDK/harness, not claims that the tutorial's tiny synthetic model reproduces those scores or that whole families are won.

The web source includes original product/solution pages, all 76 catalogue entries with 15 runnable statuses, journal articles, release notes, downloads and licensing/account management. See `web/portal/PRODUCT_SITE.md` for local testing, the permission model and explicit feature gaps. The portal distributes owner-provided .dat files; runtime enforcement, license signing, automated email, payment, public cloud compute and additional language APIs are separate work.

Reference navigation inspected on 2026-12-01: https://www.hexaly.com/ , https://www.hexaly.com/docs/last/tutorials/index.html , https://www.hexaly.com/registration , https://www.hexaly.com/login and https://www.hexaly.com/pricing . The PATH content and implementation are original.

## Detailed benchmark example pages — 2 December 2026

Every pinned entry now has its own problem/data/model explanation, decision-variable table, objective, constraints, PATH decomposition, validation notes and Python/C/C++/Java/C# code tabs. `template-library.json` is the reviewed source. C-family and Java examples are process adapters to the same Python model, not native bindings.

There are 22 runnable synthetic teaching examples and 54 explicit non-solving blueprints. This is distinct from the unchanged 15/76 public benchmark-runner coverage. Small p-median, bounded conflicts/facility/knapsack and numerical examples are not promoted to public-dataset acceptance. Blueprints inspect their contracts with `--describe` and reject normal solves with exit code 4.

All 76 Python inspections/solves and 24 compiled language integration checks passed locally. See `docs/sdk/evidence/template-library-20261202.json` for the complete check record and its scope. Model sources live in `examples/sdk/catalogue_library`; shared safe-argument launchers are in `examples/sdk/languages`. The public website ZIP files contain the same model source shown in the code tab plus launchers and a README.
