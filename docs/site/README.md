# PATH documentation and product website

Claude's documentation is preserved in `index.html` and expanded with six guided tutorials. The matching product site and persistent account/license portal source live under `web/portal`.

Tutorial sources are `tutorials.json` and the runnable scripts in `examples/sdk/tutorials`. The examples teach variables, units, constraints, weighted objectives, path blocks, three scheduling problems, five generation interfaces and real bank-size exploration. SDK regression checks cover the teaching models, all five generators and honest inconclusive calibration behavior.

Benchmark statements are restricted to the recorded 2026-12-01 development screen: aircraft `airland9`, RCPSP `RG300_77`, and flow shop `tai50_10` had better median cutoff objectives than both comparison implementations. These are instance-specific three-seed observations from the historical SDK/harness, not claims that the tutorial's tiny synthetic model reproduces those scores or that whole families are won.

The web source includes original product/solution pages, all 76 catalogue entries with 15 runnable statuses, journal articles, release notes, downloads and licensing/account management. See `web/portal/PRODUCT_SITE.md` for local testing, the permission model and explicit feature gaps. The portal distributes owner-provided .dat files; runtime enforcement, license signing, automated email, payment, public cloud compute and additional language APIs are separate work.

Reference navigation inspected on 2026-12-01: https://www.hexaly.com/ , https://www.hexaly.com/docs/last/tutorials/index.html , https://www.hexaly.com/registration , https://www.hexaly.com/login and https://www.hexaly.com/pricing . The PATH content and implementation are original.
