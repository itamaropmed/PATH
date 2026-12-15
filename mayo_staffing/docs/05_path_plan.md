# 05 · PATH plan for Mayo staffing

## Blocks and paths

- **Block** = one (technologist, pay week): 130 placeable people × 24 Wed–Tue weeks = 3120 blocks.
  Yonatan's PoC already models one Hexaly list per (tech, week) (`big_ind = week × n_techs + tech`), so this
  decomposition matches the problem's natural grain.
- **Path** = that person's set of sub-shifts for that week, feasible on its own. Every per-person rule inside a week
  is checked while generating:
  - skills, shift lengths, availability and PTO;
  - overlap and rest gaps;
  - weekly hours and shift caps;
  - max consecutive days and nights;
  - the 8h/10h and weekend/weekday dependencies;
  - forbidden AM→PM pairs;
  - required linked groups inside the week;
  - mandatory pins for that person.
- **Path cost** = that person-week's share of the soft terms: min weekly hours deficit, over-cap hours, days off,
  Mon+Fri, block continuity, preferences.

## Hyperedges (the master's coupling)

- **Coverage:** each sub-shift `{shift}__{i}` gets at most `headcount` chosen paths through it. Shortfall is priced by
  priority, P1 ≫ P2 ≫ P3, mirroring the lexicographic order.
- **Cross-week person rules:**
  - consecutive-day runs across a week boundary;
  - rest gaps from Tuesday night into Wednesday;
  - the 2-week hours cap (`hours_carry_over` 0.2);
  - fairness windows of 14 and 28 days (12Hr weekends, Blue weekends, on-call, Fri AM 12h).

  Each couples a person's adjacent blocks.
- **Required linked groups across weeks** (call weeks and weekend pairs that straddle Tuesday/Wednesday) tie two
  blocks.

## Generators

- **Production engine as a generator:** run `staff_rostering` with a short limit on a window (one or two weeks and a
  subset of people), with the rest fixed, using `baseline_plan` as a warm start. Each solution is split into paths.
- **LNS / CP-SAT per week:** relax a set of people × one week and re-solve exactly with the coverage duals from the
  master.
- **Pricing:** for one person-week, find the cheapest path given the master's coverage duals. This is a small
  shortest-path / knapsack over that week's eligible sub-shifts (about 20–60 per person per week).
- **Seed paths** from the baseline output, so the master starts at production's schedule.

## Comparison

- Score every PATH schedule with `tools/prod_score.py`, so the objective vector is production's own, and check it
  with `tools/validate.py`.
- Match the time and cores of production runs; seeds 0–4; win/tie/loss on the first differing lexicographic term,
  with Wilcoxon tests.
- Report the 24-week run and per-4-week windows.
