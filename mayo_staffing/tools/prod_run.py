"""Run Opmed's production staff-rostering engine (Hexaly) on a Gen2 staffing input.

Same code path as staff_rostering_optimization/scripts/run_large_complex.py, with a time limit,
thread count and seed, and the production objective vector saved next to the Gen2 output.

    python tools/prod_run.py --input data/raw/ukg_poc_input_24w.json --out runs/prod/t300-s0 --time 300 --seed 0
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

APP = Path(os.environ.get('ALGO_ROOT', '/app'))
sys.path.insert(0, str(APP))

from models.staff_rostering import StaffRosteringInput, StaffRosteringResponse  # noqa: E402
from models.staff_rostering.staff_rostering_response import ResultsMetadata  # noqa: E402
from staff_rostering_optimization.gen2_converter.input_converter import convert_gen2_to_staff_rostering_input  # noqa: E402
from staff_rostering_optimization.gen2_converter.input_models import Gen2Input  # noqa: E402
from staff_rostering_optimization.gen2_converter.output_converter import convert_staff_rostering_response_to_gen2  # noqa: E402
from staff_rostering_optimization.gen2_converter.violation_analyzer import build_gen2_violation_report  # noqa: E402
from staff_rostering_optimization.model.builder import StaffRosteringModelBuilder  # noqa: E402
from staff_rostering_optimization.preprocessing.input_preparation import prepare_input  # noqa: E402
from staff_rostering_optimization.staff_rostering import staff_rostering  # noqa: E402


def prepared_request(raw: dict):
    durations = sorted(
        {
            (datetime.fromisoformat(s['end_time']) - datetime.fromisoformat(s['start_time'])).total_seconds() / 3600
            for s in raw['shifts']
        }
    )
    for member in raw['staff']:
        if not member.get('possible_durations'):
            member['possible_durations'] = durations
    gen2_input = Gen2Input.model_validate(raw)
    rostering_input = StaffRosteringInput.model_validate(convert_gen2_to_staff_rostering_input(gen2_input))
    return gen2_input, rostering_input, prepare_input(rostering_input, with_merge_redundant_shifts=False)


def patch_solver_params(time_limit: int, seed: int, threads: int, progress_path: Path) -> None:
    original = StaffRosteringModelBuilder._configure_solver_params

    def configure(self) -> None:
        original(self)
        self.optimizer.param.time_limit = time_limit
        self.optimizer.param.seed = seed
        if threads:
            self.optimizer.param.nb_threads = threads
        self.optimizer.param.time_between_displays = 5
        log = progress_path.open('w')
        started = time.perf_counter()
        names = list(self.objectives)

        def tick(optimizer, _cb_type) -> None:
            values = [optimizer.solution.get_value(self.objectives[n]['value']) for n in names]
            log.write(json.dumps({'t': round(time.perf_counter() - started, 1), 'obj': values}) + '\n')
            log.flush()

        from hexaly.optimizer import HxCallbackType

        self.optimizer.param.time_between_ticks = 5
        self.optimizer.add_callback(HxCallbackType.TIME_TICKED, tick)
        (progress_path.parent / 'objective_names.json').write_text(json.dumps(names, indent=1))

    StaffRosteringModelBuilder._configure_solver_params = configure


def skip_compatibility_scoring() -> None:
    StaffRosteringModelBuilder._compute_compatibility_score = lambda self, optimizer, assigned: {}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--time', type=int, default=30, help='solver seconds (production default 30)')
    parser.add_argument('--seed', type=int, default=0)
    parser.add_argument('--threads', type=int, default=0, help='0 = Hexaly default')
    parser.add_argument('--with-compatibility', action='store_true',
                        help='also compute the per-assignment compatibility scores (slow: ~1.4 s per assignment)')
    parser.add_argument('--no-improve-stop', type=int, default=None, help='override rules.no_improve_stop_seconds')
    args = parser.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    raw = json.loads(args.input.read_text())
    if args.no_improve_stop is not None:
        raw['rules']['no_improve_stop_seconds'] = args.no_improve_stop
    gen2_input, rostering_input, prepared = prepared_request(raw)
    if not args.with_compatibility:
        skip_compatibility_scoring()
    patch_solver_params(args.time, args.seed, args.threads, args.out / 'progress.jsonl')

    started = time.perf_counter()
    result = staff_rostering(prepared)
    wall = time.perf_counter() - started

    roster = result.get('staff_rostering_roster', {})
    capacity_overruns, unfilled = build_gen2_violation_report(gen2_input, roster, result.get('capacity_overruns', []))
    response = StaffRosteringResponse(
        metadata=ResultsMetadata(status=result.get('status')), staff_rostering=roster, request_body=rostering_input
    )
    gen2_output = convert_staff_rostering_response_to_gen2(
        response,
        capacity_overruns=capacity_overruns,
        unfilled_shift_reasons=unfilled,
        compatibility_score=result.get('compatibility_score', {}),
    )
    (args.out / 'output.json').write_text(json.dumps(gen2_output.model_dump(mode='json'), default=str))
    summary = {
        'input': str(args.input),
        'status': str(result.get('status')),
        'time_limit_s': args.time,
        'seed': args.seed,
        'threads': args.threads,
        'wall_s': round(wall, 1),
        'kpis': gen2_output.model_dump(mode='json').get('kpis'),
        'objective': result.get('objective', {}),
    }
    (args.out / 'result.json').write_text(json.dumps(summary, indent=1, default=str))
    print(json.dumps({k: summary[k] for k in ('status', 'wall_s', 'kpis')}, default=str))


if __name__ == '__main__':
    main()
