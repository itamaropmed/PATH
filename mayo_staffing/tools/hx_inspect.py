"""Operator histogram and size of the production Hexaly model for a Gen2 input."""
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from prod_run import prepared_request  # noqa: E402
from staff_rostering_optimization.staff_rostering import staff_rostering  # noqa: E402

raw = json.loads(Path(sys.argv[1]).read_text())
_, _, prepared = prepared_request(raw)


def inspect(*, optimizer, staff_shift_assignment, objectives, **_):
    model = optimizer.model
    print('API', [a for a in dir(model) if not a.startswith('_')])
    n = model.nb_expressions
    ops = Counter()
    sample = None
    for i in range(n):
        e = model.get_expression(i)
        ops[str(e.operator)] += 1
        if sample is None and e.nb_operands > 1:
            sample = e
    print('expressions', n, 'constraints', model.nb_constraints, 'objectives', model.nb_objectives,
          'decisions', model.nb_decisions)
    for op, c in ops.most_common():
        print(' ', c, op)
    print('EXPR API', [a for a in dir(sample) if not a.startswith('_')])
    print('objective names', list(objectives)[:12], '...', len(objectives))
    first = next(iter(objectives.values()))
    print('objective entry keys', list(first))
    vars_ = sum(1 for by in staff_shift_assignment.values() for v in by.values() if not isinstance(v, int))
    print('assignment vars', vars_)
    return {}


staff_rostering(prepared, find_provider_callback=inspect)
