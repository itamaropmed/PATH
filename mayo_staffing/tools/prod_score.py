"""Score a Gen2 staffing output with the production model's own objective vector, without searching.

Builds the production Hexaly model for the input, loads the schedule as the current solution and
evaluates it in constraint-checker mode, so PATH and production schedules are compared on the same terms.

    python tools/prod_score.py --input data/raw/ukg_poc_input_24w.json --schedule runs/prod/t300-s0/output.json
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from prod_run import prepared_request  # noqa: E402
from staff_rostering_optimization.find_provider_enrichment import evaluate_current_solution  # noqa: E402
from staff_rostering_optimization.staff_rostering import staff_rostering  # noqa: E402


def assigned_pairs(schedule: dict) -> set[tuple[str, str]]:
    return {
        (staff_id, shift_id)
        for by_staff in schedule['assignments_by_day'].values()
        for staff_id, shift_ids in by_staff.items()
        for shift_id in shift_ids
    }


def score(raw_input: dict, schedule: dict) -> dict:
    wanted = assigned_pairs(schedule)
    _, _, prepared = prepared_request(raw_input)

    def evaluate(*, optimizer, staff_shift_assignment, objectives, **_):
        unknown = set(wanted)
        for staff_id, by_shift in staff_shift_assignment.items():
            for shift_id, var in by_shift.items():
                if isinstance(var, int):
                    continue
                pair = (staff_id, shift_id)
                var.value = 1 if pair in wanted else 0
                unknown.discard(pair)
        evaluate_current_solution(optimizer)
        return {
            'status': str(optimizer.solution.status),
            'objective': {name: optimizer.solution.get_value(o['value']) for name, o in objectives.items()},
            'pairs_not_in_model': sorted(f'{s}|{h}' for s, h in unknown),
        }

    return staff_rostering(prepared, find_provider_callback=evaluate)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--schedule', required=True, type=Path)
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    result = score(json.loads(args.input.read_text()), json.loads(args.schedule.read_text()))
    text = json.dumps(result, indent=1, default=str)
    (args.out or args.schedule.with_name('prod_score.json')).write_text(text)
    print(json.dumps({'status': result['status'], 'pairs_not_in_model': len(result['pairs_not_in_model'])}))


if __name__ == '__main__':
    main()
