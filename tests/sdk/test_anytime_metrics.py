import pytest
from examples.sdk.hexaly_study.trajectory import anytime_metrics


def test_integral_is_stepwise_and_excludes_late_and_worsening_observations():
    row = {
        "budget_s": 10,
        "trace": [
            {"seconds": 1, "objective": 10},
            {"seconds": 3, "objective": 5},
            {"seconds": 4, "objective": 8},
            {"seconds": 7, "objective": 0},
            {"seconds": 11, "objective": -5},
        ],
    }
    result = anytime_metrics(row, 0)
    assert result["normalized_gap_integral"] == pytest.approx(0.5)
    assert result["score_at_budget"] == 0 and result["time_to_target_s"] == 7
    assert result["improvements"] == 2 and result["first_improvement_s"] == 3


def test_gain_objectives_and_unreached_targets_use_correct_direction():
    row = {"budget_s": 10, "trace": [{"seconds": 0, "objective": -10}, {"seconds": 5, "objective": -5}]}
    result = anytime_metrics(row, 0, maximize=True)
    assert result["normalized_gap_integral"] == pytest.approx(0.75)
    assert result["score_at_budget"] == -5 and result["time_to_target_s"] is None


def test_missing_observations_and_already_achieved_target_are_explicit():
    assert anytime_metrics({"budget_s": 10, "trace": []}, 0)["score_at_budget"] is None
    result = anytime_metrics({"budget_s": 10, "trace": [{"seconds": 2, "objective": 0}]}, 0)
    assert result["normalized_gap_integral"] == pytest.approx(0.2)
    assert result["first_improvement_s"] is None
