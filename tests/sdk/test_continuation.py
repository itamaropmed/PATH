import copy
import itertools
import json
from pathlib import Path
import subprocess
import sys

import pytest

from pathopt import CarSequencing, SocialGolfer
from pathopt.discrete_native import NativeDiscreteGenerator
from pathopt.errors import ConfigurationError


@pytest.fixture
def binary():
    path = Path(__file__).resolve().parents[2] / "native/pathopt-core/target/release/pathopt-discrete"
    if not path.is_file():
        pytest.skip("build optional native binary")
    return str(path)


def car():
    return CarSequencing(
        counts=(2, 2, 2), options=((1, 1, 0), (0, 1, 1), (1, 0, 1)), limits=(1, 1, 1), windows=(3, 3, 3)
    )


def wire(instance, workers=2, ms=10):
    initial = instance.initial()
    return dict(
        schema_version=2,
        instance=dict(instance.model_dump(mode="json"), family=instance.family),
        solution=[initial] if instance.family == "car" else initial,
        workers=workers,
        seed=17,
        time_limit_ms=ms,
        move_limit=100000,
        continuation=None,
    )


def call(binary, request):
    return json.loads(
        subprocess.run([binary], input=json.dumps(request), capture_output=True, text=True, check=True).stdout
    )


@pytest.mark.parametrize("instance", [car(), SocialGolfer(groups=3, group_size=3, weeks=6)])
def test_continuations_resume_valid_trajectories(instance, binary):
    request = wire(instance)
    first = call(binary, request)
    request.update(solution=first["solution"], continuation=first["continuation"])
    second = call(binary, request)
    assert second["schema_version"] == 2 and second["proof_scope"] == "none"
    assert (
        instance.evaluate(second["solution"][0] if instance.family == "car" else second["solution"])
        == second["objective"]
        <= first["objective"]
    )
    for before, after in zip(first["continuation"]["workers"], second["continuation"]["workers"]):
        assert after["iterations"] >= before["iterations"] and after["rng_state"] > 0
        assert after["local_best"] <= instance.evaluate(
            after["solution"][0] if instance.family == "car" else after["solution"]
        )


def test_zero_time_preserves_saved_rng_and_progress(binary):
    instance = car()
    request = wire(instance, workers=1)
    first = call(binary, request)
    request.update(solution=first["solution"], continuation=first["continuation"], time_limit_ms=0)
    second = call(binary, request)
    assert second["continuation"] == first["continuation"]
    assert second["moves"] == 0 and second["proof_scope"] == "none"


def test_bad_continuation_bindings_and_histories_fail(binary):
    request = wire(car())
    state = call(binary, request)["continuation"]
    bad = []
    for key, value in [("rng_state", 0), ("stale", 8001), ("iterations", 10**12 + 1), ("local_best", -1)]:
        changed = copy.deepcopy(state)
        changed["workers"][0][key] = value
        bad.append(changed)
    changed = copy.deepcopy(state)
    changed["instance"]["limits"][0] = 0
    bad.append(changed)
    changed = copy.deepcopy(state)
    changed["workers"].pop()
    bad.append(changed)
    changed = copy.deepcopy(state)
    changed["workers"][0]["solution"][0] = [0] * 6
    bad.append(changed)
    for invalid in bad:
        out = subprocess.run(
            [binary], input=json.dumps(dict(request, continuation=invalid)), text=True, capture_output=True
        )
        assert out.returncode != 0
    out = subprocess.run(
        [binary],
        input=json.dumps(dict(request, schema_version=1, continuation=state)),
        text=True,
        capture_output=True,
    )
    assert out.returncode != 0


def test_checkpoint_owns_state_and_rejects_corruption_transactionally(binary):
    instance = car()
    generator = NativeDiscreteGenerator(
        instance, instance.build(), instance.initial(), binary, continuation=True
    )
    generator.continuation = generator.validate_continuation(call(binary, wire(instance))["continuation"])
    state = generator.checkpoint_state()
    state["continuation"]["workers"][0]["rng_state"] = 0
    assert generator.continuation["workers"][0]["rng_state"] != 0
    before = generator.checkpoint_state()
    with pytest.raises(ConfigurationError):
        generator.restore_state(state)
    assert generator.checkpoint_state() == before
    reset = NativeDiscreteGenerator(
        instance, instance.build(), instance.initial(), binary, continuation=False
    )
    with pytest.raises(ConfigurationError):
        reset.restore_state(before)
    generator.restore_state(before)
    before["continuation"]["workers"][0]["solution"][0][0] = 100
    assert generator.continuation["workers"][0]["solution"][0][0] != 100


def test_sdk_continues_and_has_reset_ablation(binary):
    instance = car()
    optimum = min(instance.evaluate(p) for p in set(itertools.permutations(instance.initial())))
    assert optimum > instance.lower_bound()  # Avoid a trivial early stop masking continuation.
    result = instance.solve(
        1.5, workers=2, generation="native", executable=binary, native_slice_s=0.04, native_continuation=True
    )
    d = result.raw.diagnostics["native_discrete"]
    assert not result.errors and instance.evaluate(result.solution) == result.objective
    assert d["resumed_calls"] >= 1 and d["retained_workers"] == 2
    assert d["native_elapsed_ms"] >= 0 and d["native_requested_ms"] > 0
    reset = instance.solve(0.5, workers=2, generation="native", executable=binary, native_continuation=False)
    assert not reset.errors and reset.raw.diagnostics["native_discrete"]["resumed_calls"] == 0


def test_prefix_car_evaluator_matches_literal_window_oracle():
    for q in range(1, 7):
        instance = CarSequencing(
            counts=(2, 2, 2), options=((1, 0), (0, 1), (1, 1)), limits=(q // 2, q // 2), windows=(q, q)
        )
        for point in set(itertools.permutations(instance.initial())):
            expected = sum(
                max(0, sum(instance.options[c][o] for c in point[i : i + q]) - q // 2)
                for o in range(2)
                for i in range(7 - q)
            )
            assert instance.evaluate(point) == expected


def test_path_native_runs_with_hexaly_imports_blocked(binary):
    code = """import sys,importlib.abc
class Block(importlib.abc.MetaPathFinder):
 def find_spec(self,name,path=None,target=None):
  if name=="hexaly" or name.startswith("hexaly."):raise AssertionError("PATH imported Hexaly")
sys.meta_path.insert(0,Block())
from pathopt import CarSequencing
c=CarSequencing(counts=(2,2),options=((0,),(1,)),limits=(1,),windows=(2,))
r=c.solve(1,generation="native",executable=sys.argv[1],native_continuation=True);assert not r.errors and c.evaluate(r.solution)==r.objective
"""
    out = subprocess.run([sys.executable, "-c", code, binary], capture_output=True, text=True, timeout=10)
    assert out.returncode == 0, out.stderr


def test_public_discrete_checkpoint_restores_continuation(binary, tmp_path):
    instance = car()
    checkpoint = str(tmp_path / "native.json")
    kwargs = dict(
        workers=2, generation="native", executable=binary, native_slice_s=0.04, native_continuation=True
    )
    first = instance.solve(0.6, checkpoint_path=checkpoint, **kwargs)
    resumed = instance.solve(0.6, resume_from=checkpoint, **kwargs)
    assert not first.errors and not resumed.errors
    before = first.raw.diagnostics["native_discrete"]
    after = resumed.raw.diagnostics["native_discrete"]
    assert after["calls"] > before["calls"] and after["resumed_calls"] > before["resumed_calls"]
    assert resumed.objective <= first.objective


def test_discrete_precancellation_returns_status_without_starting_search():
    import threading
    from pathopt import Status

    cancellation = threading.Event()
    cancellation.set()
    result = car().solve(1, generation="algebraic", cancel=cancellation)
    assert result.status == Status.CANCELLED and result.solution is None and result.raw.proof_scope == "none"


def test_changed_worker_allowance_resets_only_trajectory_memory(binary):
    import random
    from types import SimpleNamespace
    from pathopt.budget import Budget
    from pathopt.registry import default_registry

    instance = car()
    built = instance.build()
    problem, adapter = built.model.problem(default_registry())
    generator = NativeDiscreteGenerator(instance, built, instance.initial(), binary, continuation=True)
    generator.continuation = generator.validate_continuation(
        call(binary, wire(instance, workers=2))["continuation"]
    )
    ctx = SimpleNamespace(adapter=adapter, problem=problem, incumbent=(), rng=random.Random(17))
    proposals = list(generator.generate(ctx, Budget.seconds(0.4, workers=1)))
    assert proposals and generator.continuation_resets == 1 and generator.resumed_calls == 0
    assert len(generator.continuation["workers"]) == 1
