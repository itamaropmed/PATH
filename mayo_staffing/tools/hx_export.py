"""Export the production Hexaly model of a Gen2 input as a flat expression graph for tools/hx_cpsat.py.

Writes <out>/model.npz with one row per Hexaly expression, in creation order (operands always come first):
    op        operator code (see OPS)
    start     offset of the expression's operands in `operands` (length n_expr + 1)
    operands  operand expression indices
    const     constant value (NaN when the expression isn't a constant)
plus `constraints` (expression indices that must hold) and `objectives` (expression indices, in priority order), and
<out>/meta.json with the objective names and directions and, for every assignment decision, its staff and sub-shift.

    python tools/hx_export.py --input data/raw/ukg_poc_input_24w.json --out runs/hx/full
"""

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from prod_run import prepared_request  # noqa: E402
from staff_rostering_optimization.staff_rostering import staff_rostering  # noqa: E402

OPS = ['CONST', 'BOOL', 'SUM', 'SUB', 'PROD', 'MAX', 'MIN', 'EQ', 'NEQ', 'GEQ', 'LEQ', 'GT', 'LT', 'AND', 'OR', 'NOT',
       'IF', 'ABS', 'INT', 'FLOAT', 'XOR']


def export(model, staff_shift_assignment, objectives, out: Path, log) -> None:
    n = model.nb_expressions
    op = np.zeros(n, dtype=np.int8)
    const = np.full(n, np.nan)
    start = np.zeros(n + 1, dtype=np.int64)
    operands: list[int] = []
    code = {name: i for i, name in enumerate(OPS)}
    unknown = set()
    t0 = time.monotonic()
    for i in range(n):
        e = model.get_expression(i)
        name = str(e.operator).rpartition('.')[2]
        if name not in code:
            unknown.add(name)
            code[name] = len(OPS)
            OPS.append(name)
        op[i] = code[name]
        start[i] = len(operands)
        if name == 'CONST':
            const[i] = e.get_double_value() if e.is_double() else e.get_int_value()
        else:
            for j in range(e.nb_operands):
                operands.append(e.get_operand(j).index)
        if i % 1_000_000 == 0:
            log(f'  {i}/{n} expressions, {time.monotonic() - t0:.0f}s')
    start[n] = len(operands)
    if unknown:
        log(f'  operators outside the known list: {sorted(unknown)}')
    constraints = np.array([model.get_constraint(i).index for i in range(model.nb_constraints)], dtype=np.int64)
    names = list(objectives)
    objective_idx = np.array([objectives[k]['value'].index for k in names], dtype=np.int64)
    decisions = {}
    for staff_id, by_shift in staff_shift_assignment.items():
        for shift_id, var in by_shift.items():
            if not isinstance(var, int):
                decisions[str(var.index)] = [staff_id, shift_id]
    constraint_names = {}
    for i in range(model.nb_constraints):
        c = model.get_constraint(i)
        if c.is_named():
            constraint_names[str(c.index)] = c.name[:300]
    np.savez_compressed(out / 'model.npz', op=op, start=start, operands=np.array(operands, dtype=np.int64),
                        const=const, constraints=constraints, objectives=objective_idx)
    (out / 'meta.json').write_text(json.dumps({
        'ops': OPS, 'objective_names': names,
        'objective_directions': [str(objectives[k]['direction']) for k in names],
        'decisions': decisions, 'constraint_names': constraint_names,
    }))
    log(f'  exported {n} expressions, {len(operands)} operand links, {len(constraints)} constraints, '
        f'{len(decisions)} assignment decisions in {time.monotonic() - t0:.0f}s')


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    _, _, prepared = prepared_request(json.loads(args.input.read_text()))

    def callback(*, optimizer, staff_shift_assignment, objectives, **_):
        export(optimizer.model, staff_shift_assignment, objectives, args.out, lambda m: print(m, flush=True))
        return {}

    staff_rostering(prepared, find_provider_callback=callback)


if __name__ == '__main__':
    main()
