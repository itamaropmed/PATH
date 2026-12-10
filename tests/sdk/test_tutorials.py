"""Published tutorials must exercise the real SDK rather than illustrative pseudo-APIs."""

from examples.sdk.tutorials import aircraft, explore_alpha, flowshop, generators, project


def test_teaching_models_and_independent_validation():
    landing = aircraft.run(1)
    assert landing.objective == 0
    schedule = project.run(1)
    assert schedule.objective.raw["makespan"] == 7
    flow = flowshop.run(1)
    assert flow.solution is not None


def test_all_five_generator_contracts():
    results = generators.run(0.3)
    assert len(results) == 5
    assert all(not result.errors and result.objective is not None for result in results)


def test_calibration_tutorial_handles_insufficient_evidence(tmp_path):
    result = explore_alpha.run(0.6, tmp_path / "exploration.json")
    assert result.status in {"inconclusive", "provisional", "validated"}
    assert (tmp_path / "exploration.json").exists()
    if result.status == "inconclusive":
        assert result.profile is None
        assert not (tmp_path / "exploration.json.profile.json").exists()
