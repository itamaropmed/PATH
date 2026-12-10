"""Process boundary for plugins which do not explicitly opt into cooperative inline execution."""

from __future__ import annotations

import multiprocessing as mp

import cloudpickle

from .budget import Budget
from .errors import BudgetExpired, ConfigurationError, WorkerTimeout


def _worker(connection, payload, deadline, workers, kind):
    try:
        plugin, context, bank, warm = cloudpickle.loads(payload)
        budget = Budget(deadline, workers)
        if kind == "generator":
            output = []
            for candidate in plugin.generate(context, budget):
                if budget.expired or len(output) >= 256:
                    break
                output.append(candidate)
        else:
            output = plugin.solve(context, bank, budget, warm)
        connection.send_bytes(cloudpickle.dumps((True, plugin, context.rng.getstate(), output)))
    except BudgetExpired:
        connection.send_bytes(cloudpickle.dumps(("deadline", "optimizer worker exhausted its search slice")))
    except BaseException as e:
        connection.send_bytes(cloudpickle.dumps((False, type(e).__name__ + ": " + str(e))))
    finally:
        connection.close()


def isolated_call(plugin, context, budget, kind, bank=(), warm=()):
    budget.check()
    try:
        payload = cloudpickle.dumps((plugin, context, bank, warm))
    except Exception as e:
        raise ConfigurationError(
            "plugin/context cannot be serialized for isolation; use a serializable plugin "
            "or explicitly choose cooperative inline execution"
        ) from e
    parent, child = mp.get_context("spawn").Pipe(duplex=False)
    process = mp.get_context("spawn").Process(
        target=_worker, args=(child, payload, budget.deadline, budget.workers, kind)
    )
    process.start()
    child.close()
    try:
        while not budget.expired:
            if parent.poll(min(0.01, budget.remaining)):
                try:
                    result = cloudpickle.loads(parent.recv_bytes())
                except EOFError as e:
                    raise RuntimeError("optimizer worker exited without a result") from e
                if result[0] == "deadline":
                    raise WorkerTimeout(result[1])
                if not result[0]:
                    raise RuntimeError("optimizer worker failed: " + result[1])
                _, updated, state, output = result
                context.rng.setstate(state)
                return updated, output
            if not process.is_alive():
                raise RuntimeError(f"optimizer worker exited with code {process.exitcode}")
        if budget.cancelled.is_set():
            raise BudgetExpired("cancelled")
        raise WorkerTimeout("optimizer worker exceeded its allocated deadline (including startup)")
    finally:
        parent.close()
        if process.is_alive():
            process.terminate()
        process.join(timeout=0.1)
        if process.is_alive():
            process.kill()
            process.join(timeout=0.1)
