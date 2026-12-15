# 01 · Sources

| What | Where | Notes |
|---|---|---|
| Gen2 input, 24 weeks | Slack DM from Benjy Wexler, 2026-12-14 → `data/raw/ukg_poc_input_24w.json` | 7360 shifts, 132 staff, plan "UKG local 2026-11-04 +24w" |
| Production output for it | same → `data/raw/ukg_poc_output_24w.json` | Gen2 output of the production engine; the baseline schedule |
| Readable input | same → `data/raw/UKG_24w_algo_input.xlsx` | Sheets: Overview, **Constraints vs Notion**, Weekly template, Staff, Rules, Policy groups, Linked shifts, Dependencies, Demand per day, PTO, UKG pins, All shifts |
| Readable schedule | same → `data/raw/UKG_24w_schedule_output.xlsx` | |
| Yonatan's Excels | same → `data/raw/OpMed Tech List.xlsx`, `Original Skills.xlsx`, `2026 Tech Vacation.xlsx`, `Holiday Shift Assignment.xlsx` | Blue techs are the blue-font names in Original Skills |
| Yonatan's PoC | `Greatmix-AI/yharel-poc` (zip downloaded 2026-12-15) → `code/yharel-poc/mayo_radio/` | Hexaly list model per (tech, week); `hexaly_mayo12.py`, `rotations_assignments_8_10.py`, `finalize_8_10.py` |
| Production engine | `Greatmix-AI/svc-algo-optimizations` main 2591c0c → `code/svc-algo-optimizations/staff_rostering_optimization/` | Hexaly 15.0.20261203; Gen2 converter in `gen2_converter/` |
| Requirement list | Notion "Staffing Mayo Requirements Support (Final)" (`3f63e1f18171810898a0dae6937db5a9`) | Not reachable by the Notion connector (guest access); its content is mirrored row by row in the xlsx "Constraints vs Notion" sheet |
| Discovery & Scheduler Guide | Notion `3fa3e1f18171817a99c8f52f68836a57` | Same access limit |

## Caveats from Benjy

- Nobody has entered all constraints into the app yet and the hospital data stream is still being finalized, so
  this I/O is a reconstruction, not a verified production run.
- Rules come from UKG/WFI (via Nitzan's sync) where present, from Yonatan's PoC where UKG has nothing, and from the
  Notion page for max consecutive days.
- It is a little out of date; few changes are expected.

## Data handling

The JSON uses UUIDs, but the Excels and PoC code carry staff names and initials, vacations and holidays. Everything
under `data/` and `code/yharel-poc/` stays owner-only on energy2 and never goes into git.
