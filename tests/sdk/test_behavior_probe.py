from collections import Counter
import time

import pytest

from pathopt import CarSequencing
from examples.sdk.hexaly_study.blackbox_dynamics import SnapshotTrace, perturb, validate_config


def test_probe_perturbation_preserves_multiplicities_and_owns_input():
    original = [0, 0, 1, 1, 2, 2]
    result = perturb(original, 7)
    assert result == perturb(original, 7) and Counter(result) == Counter(original)
    assert original == [0, 0, 1, 1, 2, 2]
    assert perturb([1], 7) == [1]


def test_probe_workers_and_time_validation():
    config = dict(workers=4, seconds=8, split_seconds=4, seeds=[0, 1], swaps=3)
    validate_config(config)
    for invalid in [
        dict(config, workers=True),
        dict(config, workers=0),
        dict(config, seconds=float("nan")),
        dict(config, split_seconds=8),
        dict(config, seeds=[0, 0]),
        dict(config, swaps=True),
    ]:
        with pytest.raises(ValueError):
            validate_config(invalid)


def test_probe_snapshots_are_best_observations_not_all_moves():
    instance = CarSequencing(counts=(2, 2), options=((0,), (1,)), limits=(1,), windows=(2,))
    trace = SnapshotTrace(instance, time.monotonic())
    trace.record([0, 0, 1, 1], "seed")
    trace.record([0, 1, 0, 1], "improved")
    trace.record([1, 1, 0, 0], "worse")
    assert len(trace.snapshots) == 2 and trace.best == 0
    assert trace.snapshots[1]["normalized_hamming"] == 0.5
