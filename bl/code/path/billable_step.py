"""Production's billable-days presolve step, searched by PATH's CP-SAT thread and ALNS walkers instead of one CP-SAT
solve. Same model, same step objective (ceiling - billable days), same budget, same floor; only the search differs."""

from __future__ import annotations

import ctypes
import ctypes.util
import gc
import queue
import threading
import time
from collections import Counter

from logging_utils import get_logger
from ortools.sat.python import cp_model

from path.cpsat_runner import CpThread

ALNS_TEMPERATURE = (0.5, 0.05)
LNS_SECONDS = 10

logger = get_logger()


def release(thread: CpThread, walkers: list) -> None:
    """Free the step's CP-SAT solvers before the main phase starts: their threads keep them in reference cycles,
    and glibc keeps freed native memory unless trimmed."""
    thread.solver = None
    thread.thread = None
    for walker in walkers:
        walker.thread = None
        walker.cur = None
    walkers.clear()
    gc.collect()
    libc = ctypes.util.find_library('c')
    if libc and hasattr(ctypes.CDLL(libc), 'malloc_trim'):
        ctypes.CDLL(libc).malloc_trim(0)


def path_billable_step(inst, cores: int, seed: int, say=print):
    """A drop-in for ``billable_presolve._maximize_and_floor`` that searches the 'billable-days' step with PATH."""
    from path.path_runner import Neighbourhoods, Walker, schedule_hints_vals

    def factory(built, maximize_and_floor):
        def step(model, solver, terms, ceiling, label, budget):
            if label != 'billable-days':
                return maximize_and_floor(model, solver, terms, ceiling, label, budget)
            started = time.monotonic()
            model.Minimize(ceiling - sum(terms))
            base_proto = cp_model.CpModel()
            base_proto.Proto().copy_from(model.Proto())
            base_proto = base_proto.Proto()
            deadline = started + budget - LNS_SECONDS
            state = {'stop': False, 'best': (float('inf'), None)}
            lock = threading.Lock()

            def record(obj, src):
                with lock:
                    if obj >= state['best'][0] - 1e-9:
                        return False
                    state['best'] = (obj, None)
                say(f'billable step {src}: {ceiling - obj:.0f} billable days')
                return True

            walker_out: queue.Queue = queue.Queue()
            cp_workers = max(1, cores // 2)
            walkers_n = max(2, (cores - cp_workers) // 4)
            thread = CpThread(0, built, base_proto, solver.parameters, cp_workers, seed, started, deadline,
                              lambda th, obj: record(obj, 'cpsat'))

            def global_best():
                with thread.lock:
                    o, v = thread.latest
                best = (o, v) if v is not None else None
                while True:
                    try:
                        wo, wv = walker_out.get_nowait()
                    except queue.Empty:
                        break
                    state.setdefault('walker', (wo, wv))
                    if wo < state['walker'][0]:
                        state['walker'] = (wo, wv)
                w = state.get('walker')
                if w is not None and (best is None or w[0] < best[0]):
                    best = w
                return best

            ctx = {'seed': seed, 't0': started, 'seconds': budget, 'deadline': deadline, 'state': state,
                   'built': built, 'inst': inst, 'nb': Neighbourhoods(inst), 'base_proto': base_proto,
                   'global_best': global_best, 'alns_workers': max(2, (cores - cp_workers) // walkers_n),
                   'lns_seconds': LNS_SECONDS, 'lns_size': 20, 'lns_min': 6, 'lns_max': 60,
                   't_start': ALNS_TEMPERATURE[0], 't_end': ALNS_TEMPERATURE[1], 'record': record, 'out': walker_out}
            walkers = [Walker(i, ctx) for i in range(walkers_n)]
            thread.start()
            for w in walkers:
                w.thread.start()
            while time.monotonic() < deadline - 1:
                time.sleep(1)
            state['stop'] = True
            thread.halt()
            thread.thread.join(timeout=60)
            for w in walkers:
                w.thread.join(timeout=60)
            best = global_best()
            bound = thread.bound
            stats = dict(sum((w.stats for w in walkers), start=Counter()))
            release(thread, walkers)
            proven = bound is not None and best is not None and best[0] <= bound + 1e-9
            if best is None:
                logger.warning('presolve %s (PATH): no schedule found in %.2fs, no floor applied', label, budget)
                return None, False

            floor = int(round(ceiling - best[0]))
            model.Add(sum(terms) >= floor).WithName(f'{label.replace("-", "_")}_floor')
            model.ClearHints()
            for i, v in schedule_hints_vals(built, best[1]):
                model.Proto().solution_hint.vars.append(i)
                model.Proto().solution_hint.values.append(v)
            logger.info(
                'presolve %s (PATH): allocated=%.2fs spent=%.2fs floor=%s upper_bound=%s of %s patient-days '
                'walkers=%s alns=%s proof=%s',
                label, budget, time.monotonic() - started, floor,
                None if bound is None else int(ceiling - bound), ceiling, walkers_n, stats,
                'proven' if proven else 'feasible-floor',
            )
            return floor, proven

        return step

    return factory
