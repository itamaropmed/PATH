import json
import os
from pathlib import Path
import random
import subprocess
import threading

import pytest

from pathopt import PackingModel
from pathopt.budget import Budget
from pathopt.errors import BudgetExpired, ConfigurationError
from pathopt.packing_native import native_packing


@pytest.fixture
def packing_binary():
    path = Path(
        os.environ.get(
            "PATHOPT_PACKING_BIN",
            Path(__file__).resolve().parents[2] / "native/pathopt-core/target/release/pathopt-packing",
        )
    )
    if not path.is_file():
        pytest.skip("build native/pathopt-core for native packing tests")
    return str(path)


def test_native_chain_improves_and_independently_validates(packing_binary):
    data = PackingModel(sizes=((6,), (4,), (5,), (5,)), capacities=(10,))
    result = native_packing(data, [[0], [1, 2], [3]], Budget.seconds(1, 2), 42, executable=packing_binary)
    assert result["improvements"][-1]["objective"] == 2
    assert result["workers"] == 2 and result["proof_scope"] == "none"
    assert data.evaluate(result["improvements"][-1]["bins"]) == 2


def test_native_random_vector_conflict_states_keep_full_invariants(packing_binary):
    rng = random.Random(72)
    for _ in range(12):
        data = PackingModel(
            sizes=tuple(tuple(rng.randrange(1, 8) for _ in range(3)) for _ in range(25)),
            capacities=(10, 10, 10),
            conflicts=tuple((i, i + 1) for i in range(24) if rng.random() < 0.2),
        )
        initial = data.first_fit()
        result = native_packing(
            data, initial, Budget.seconds(0.3), rng.getrandbits(64), executable=packing_binary
        )
        previous = len(initial)
        for event in result["improvements"]:
            count = data.evaluate(event["bins"])
            assert count == event["objective"] and count <= previous
            previous = count


def test_native_limits_bad_request_and_cancellation(packing_binary):
    data = PackingModel(sizes=((6,), (4,)), capacities=(10,))
    signal = threading.Event()
    signal.set()
    with pytest.raises(BudgetExpired):
        native_packing(data, [[0, 1]], Budget.seconds(1, cancelled=signal), 0, executable=packing_binary)
    with pytest.raises(ConfigurationError):
        native_packing(data, [[0, 1]], Budget.seconds(1), 0, executable="/does/not/exist")
    wire = dict(
        schema_version=1,
        sizes=[[6], [4]],
        capacities=[10],
        conflicts=[],
        bins=[[0, 0]],
        seed=0,
        workers=1,
        time_limit_ms=1,
    )
    process = subprocess.run([packing_binary], input=json.dumps(wire), capture_output=True, text=True)
    assert process.returncode == 2 and "error" in json.loads(process.stderr)


def test_native_generator_runs_through_hypergraph_bank(packing_binary):
    result = PackingModel(sizes=((6,), (4,), (5,), (5,)), capacities=(10,)).solve(
        3, workers=4, native=True, native_executable=packing_binary, stop_when_proven=False
    )
    assert result.selected and not result.errors
    assert result.objective.raw["bins"] == 2
    assert result.diagnostics["selector"]["hypergraph"]["nodes"] > 0


def test_native_response_cannot_fake_coverage_or_ignore_a_running_deadline(tmp_path):
    import sys
    import time
    from pathopt.errors import ValidationError

    bad = tmp_path / "bad-native"
    bad.write_text(
        "#!"
        + sys.executable
        + '\nimport sys,json\njson.load(sys.stdin)\nprint(json.dumps(dict(schema_version=1,workers=1,proof_scope="none",improvements=[dict(objective=1,bins=[[0]])])))\n'
    )
    bad.chmod(0o700)
    data = PackingModel(sizes=((6,), (4,)), capacities=(10,))
    with pytest.raises(ValidationError):
        native_packing(data, [[0, 1]], Budget.seconds(1), 0, executable=str(bad))
    bad.write_text("#!" + sys.executable + "\nimport sys,time\nsys.stdin.read()\ntime.sleep(10)\n")
    started = time.monotonic()
    with pytest.raises(BudgetExpired):
        native_packing(data, [[0, 1]], Budget.seconds(0.1), 0, executable=str(bad))
    assert time.monotonic() - started < 1
