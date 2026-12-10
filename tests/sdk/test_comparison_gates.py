import pytest

from examples.sdk.hexaly_study.comparison import summarize


def rows():
    return [
        {
            "instance": "case",
            "method": method,
            "seed": seed,
            "workers": 4,
            "budget_s": 10,
            "sha256": "same",
            "errors": [],
            "trace": [{"seconds": 1, "objective": score + seed}, {"seconds": 11, "objective": 0}],
        }  # Late improvements cannot establish a win.
        for method, score in (("PATH", 10), ("CP", 12), ("HX", 14))
        for seed in range(3)
    ]


def test_complete_matched_results_have_trace_based_cutoff_scores():
    result = summarize(rows(), "PATH", ("CP", "HX"))
    assert result["strict_joint_wins"] == 1
    assert result["rows"][0]["methods"]["PATH"]["median"] == 11


@pytest.mark.parametrize("mutation", ["missing", "duplicate", "error"])
def test_partial_success_or_duplicate_seed_is_not_a_joint_win(mutation):
    data = rows()
    if mutation == "missing":
        data.pop()
    elif mutation == "duplicate":
        data[-1]["seed"] = 1
    else:
        data[-1]["errors"] = ["solver failure with retained seed"]
    result = summarize(data, "PATH", ("CP", "HX"))
    assert result["strict_joint_wins"] == 0 and result["complete_cases"] == 0


@pytest.mark.parametrize("field,value", [("workers", 8), ("budget_s", 20), ("sha256", "different")])
def test_mismatched_comparison_is_rejected(field, value):
    data = rows()
    data[-1][field] = value
    with pytest.raises(ValueError, match="cannot compare"):
        summarize(data, "PATH", ("CP", "HX"))


def test_optimistic_stored_cutoff_score_is_rejected():
    data = rows()
    data[0]["objective_at_budget"] = 0
    with pytest.raises(ValueError, match="disagrees"):
        summarize(data, "PATH", ("CP", "HX"))
