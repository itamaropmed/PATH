# What Opmed runs on BL today (as of 10 Nov 2026)

## Engine and model
- **Engine:** CP-SAT. Hexaly is legacy for rehab (Nitzan, 25 Oct).
- **Model:** `svc-algo-optimizations` `main`, which since 26–28 Oct includes:
  - AL-1233 (#627): weekly day cap may be exceeded without costing anyone a billable day, plus known billable floors;
  - AL-1253 (#629): shorter catalog lengths;
  - AL-1254–1258 (#630, #632): lunch 15 min, gym/pool preparation, PatientList admissions;
  - AL-1210 (#621, #625): the 19 Oct fixes and the offline delivery tooling;
  - AL-1278 (#645): a co-led group runs with any free leader.
- **Path:** offline only. `run_bl_cpsat` converts the CSV export and solves through the production dispatch. BL has **no BFF/prod pipeline** yet, so there are no BL runs in `opmed-history-reports`. Nothing enables BL on prod-IL (the worker has 6 GiB).
- **Where it runs:** Dev Solve in dev-US (GitHub Action `dev-solve.yml`, custom S3 fixture). Runs use **16 workers, 15 CPU and 24 GiB** (going to 28 GiB), for **3 h** for the delivered week.

## Known results
- **Delivered schedule, 18–22 Oct ("the client's real week"):**
  - solved with the AL-1233/AL-1253 stack;
  - the soft day cap gives **+5 billable days, 226 → 231**, and no patient loses a day within their cap;
  - 33 patient-days are above their cap (informational `weekly_day_cap`);
  - a 30-minute feasibility search could not reach **242** billable days on that input, which is why the "keep maximising above a known floor" fix exists.
- **Model size, 18–22 Oct:** 84,464 variables after presolve with the soft cap, vs 68,205 with the hard cap (+24%). Both 3-h runs on 16 GiB were OOMKilled about 20 minutes into the final phase (DEVOPS-926).
- **Not proven:** the billable-days count is not proven optimal on BL; on Reuth it is.

## PATH on BL (Nitzan, since 31 Oct)
- **31 Oct:**
  - he reproduced PATH in Opmed's environment on Reuth's last three weeks: "consistently reaches excellent results within minutes";
  - **BL crashed**, though "it's the same model". His guess is that a BL condition Reuth never exercises isn't implemented in PATH.
- **1–2 Nov:**
  - branch `exp/path-study-bl` puts PATH on the BL model;
  - PATH also searches production's billable-days presolve step;
  - memory fixes.
- **2 Nov (DEVOPS-975):** PATH on BL inputs grows in memory over 3+ hours. **6 runs OOMKilled at 24 GiB**. **The one run that finished beat the current CP-SAT result.** The Dev Solve limit is being raised to 28 GiB (opmed-charts #1152, awaiting DevOps).
- **Artifacts:** `s3://<dev history bucket>/path_study/<input-sha12>/seed-<n>/` (`result.json`, `schedule.json`, `feasibility.json`, `progress.log`).
- **Not known yet:** which weeks, the CP-SAT numbers his PATH run beat, and whether the crash is fixed. Ask Nitzan.

## Dev Solve concurrency
The team shares a cap of 3 Dev Solve runs (DEVOPS-931 asks for 20). A BL benchmark holds a slot for 1.5–3 h. energy1 and energy2 avoid that queue.

## PATH on Reuth in production (Itamar, 10 Nov 2026)
- Itamar reports that PATH on Reuth is now in production and Nitzan uses it.
- Not visible in the repo as of `main` `5cd902d` (10 Nov): there is no `path/` folder and no PATH commit on `main`. The PATH code is on `exp/path-study`, `exp/path-flex-groups` (4 Nov) and `feature/reuth-path-benchmark-20261031`.
- To pin down: which branch or commit and image serve Reuth with PATH in prod, its settings (cores, time, seed), and how it is switched on (Dev Solve's `devrun_fixture` path, or another entry point). For BL, start from that code, not from the 2 Nov `exp/path-study-bl`.
