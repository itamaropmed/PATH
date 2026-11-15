# Sources: Nitzan's messages and tickets on BL

| Date | Where | What |
|---|---|---|
| 25 Oct 11:12 | DM | All Claude skills (`Greatmix-AI/claude-marketplace`, `skills/`); Dev Solve skill `/algo-trigger-run-on-dev` |
| 25 Oct 11:14 | DM ([link](https://opmedai.slack.com/archives/D0A4EMYTC9G/p1792919694798769)) | **S3 paths:** the BL raw export `s3://opmed-raw-data-il/clalit/IN/rehab/IN/` (prod account; patient data); no BL runs in history-reports; Soroka and surgery paths |
| 25 Oct 11:16 | DM ([link](https://opmedai.slack.com/archives/D0A4EMYTC9G/p1792919774303509)) | **Use CP-SAT, not Hexaly**, for rehab; engine selection; `MAX_REHAB_SOLVER_TIME`; `run_bl_cpsat` |
| 25 Oct 11:24 | DM | The rules map md (`reuth_bl_rules_map.md`, copied here) |
| 29 Oct 21:29 | DM | "Maybe on Beit Loewenstein it will be more significant, where we don't prove the billable days optimal"; asked how the bound is computed |
| 31 Oct 20:11, 21:39 | DM | Reproduced PATH; excellent results on Reuth's last 3 weeks; **BL crashes** (a BL condition not implemented in PATH?) |
| 20 Oct | #devops, DEVOPS-926 | BL soft day cap: 226 → 231 billable days on 18–22 Oct; 84k vs 68k variables; OOM at 16 GiB → 24 GiB; prod-IL worker 6 GiB |
| 21 Oct | #devops, DEVOPS-931 | Dev Solve concurrency 3 → 20 |
| 21 Oct | #hermes, PR #630 | Lunch 15 min in 12:00–13:15, gym prep 15 / pool 30, PatientList admissions (AL-1254/55/56) |
| 21 Oct | #hermes, PR #632 | Gym and pool prep only from GroupList (AL-1258) |
| 19–20 Oct | #hermes, PRs #621, #625 | 19 Oct BL fixes (prep header, CSV ambiguity, PT hard cap, group weekly cap, own-group block); offline delivery tooling; parallel group sessions |
| 26 Oct | #hermes, PRs #627, #629 | AL-1233 over-cap billable days and known floors ("produced the schedule we delivered"); AL-1253 shorter lengths |
| 28 Oct | #hermes, PR #645 | Co-led groups (AL-1278); Loewenstein validators |
| 2 Nov | #devops, DEVOPS-975 ([link](https://opmedai.slack.com/archives/C06QPLGL0KZ/p1793624705263909)) | **PATH on BL inputs:** 6 runs OOM at 24 GiB, the one that finished beat CP-SAT; limit → 28 GiB (opmed-charts #1152) |

**Repo branches** (`Greatmix-AI/svc-algo-optimizations`): `exp/path-study`, `exp/path-study-bl`, `exp/path-study-3b`, `exp/path-flex-groups` (all Nitzan's, 1–4 Nov).
