# Reuth rehab scheduling study

Study workspace for the Reuth (and Beit Loewenstein) rehab CP-SAT scheduler.
Created 2026-10-25 from Nitzan Palgi's onboarding notes, the rules/objectives map and the
`svc-algo-optimizations` repo.

## Layout

| Path | Contents |
|---|---|
| `docs/nitzan_onboarding_2026-10-25.md` | Engine, run commands, S3 locations for inputs/outputs, team skills |
| `docs/reuth_rules.md` | **The Reuth rules as the code implements them**: hard rules, goals and their order, weights, constants |
| `docs/reuth_bl_rules_map.md` | Where every Reuth/BL rule and objective lives: code, BFF, Notion, Jira, unconfirmed rules |
| `code/svc-algo-optimizations/` | The algo repo (CP-SAT model under `rehabilitation_allocation/rehab_cpsat/`) |
| `code/svc-rehab-bff/` | The Reuth BFF, which holds the Reuth site rules (`app/services/algo_input_transformation/`) |
| `data/runs_2026-10-29/` | Algo run history snapshot (379 runs, prod + dev); see `data/README.md`. Owner-only permissions |
| `runs/` | Our own experiment runs and results |

## Where to start reading

1. `docs/reuth_bl_rules_map.md`, sections 1 and 4
2. `code/svc-algo-optimizations/rehabilitation_allocation/rehab_cpsat/MODEL.md` (partly stale, verify against code)
3. `code/svc-algo-optimizations/rehabilitation_allocation/rehab_cpsat/model/objective.py`
4. `code/svc-rehab-bff/app/services/algo_input_transformation/reuth_constants.py` and `reuth_policy.py`

## Environment (not set up yet)

- The repo needs Python >= 3.14; energy2 has 3.9 system Python and conda. Use `uv` to get 3.14.
- `models`, `opmed-utils`, `service-utils`, `logging-utils` come from Opmed's private AWS CodeArtifact index,
  which needs a token generated with AWS credentials:
  `aws codeartifact get-authorization-token --region us-east-1 --domain opmed --domain-owner 975050026477 --query authorizationToken --output text`
- CP-SAT comes from `ortools==9.15.6755` on public PyPI. Hexaly is not needed for rehab.

## Notes

- Engine is CP-SAT; Hexaly is legacy for rehab.
- `data/` contains real patient information. Keep its permissions owner-only.

## Running the solver (Docker, production code path)

Image `reuth-algo:83f41f9` is built from `docker/Dockerfile`, a mirror of the repo's `Dockerfile` (main `83f41f9`):
same stages and Python 3.14, the exact public package versions from `uv.lock` (`docker/requirements-public.txt`),
and the four Opmed packages from `code/pkgs/` at the tags the lock pins (models 7.6.1, service-utils 1.6.1,
opmed-utils 1.4.6, logging-utils 1.1.2). No changes to the repo.

```bash
# rebuild
docker build -f docker/Dockerfile --target production -t reuth-algo:83f41f9 .
# one solve, in the background: input dir, run name, seconds, workers, site
docker/solve.sh data/runs_2026-10-29/<...>/<timestamp> my-run 7200 16 ramat-gan
# compare aggregate numbers with production's output
python3 docker/compare.py prod=<...>/output.json mine=runs/my-run/response.json
```

`solve.sh` calls `observe_dispatch(_dispatch, 'rehabilitation', ...)`, the same entry point as the queue listener
and Dev Solve, with production's settings (`SOLVER_CPU_BUDGET` = workers, `MAX_REHAB_SOLVER_TIME` = seconds + 1000).
Nothing is written to S3 or MongoDB. Each run folder has `run.json`, `solver.log`, `response.json`, `exit_code`.
