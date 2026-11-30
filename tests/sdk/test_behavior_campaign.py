"""The comparison runner must distinguish portfolio policies without changing the model."""

from types import SimpleNamespace

import pytest

from pathopt import ExecutionMode, ModeScheduleModel, ModeTask
from examples.sdk.hexaly_study import mode_campaign


@pytest.mark.parametrize("method,mode", [("PATH novelty", "novelty"), ("PATH feedback", "incumbent")])
def test_campaign_selects_explicit_policy(method, mode, tmp_path, monkeypatch):
    model = ModeScheduleModel(tasks=(ModeTask(id="a", modes=(ExecutionMode(duration=1),)),), capacities={})
    monkeypatch.setitem(mode_campaign.READERS, "synthetic", lambda path: model)
    called = {}

    def fake_solve(self, seconds, **options):
        called.update(options)
        return SimpleNamespace(
            status="FEASIBLE",
            proof_scope="none",
            errors=[],
            bank_counts={},
            solution=None,
            selected=(),
            diagnostics={},
        )

    monkeypatch.setattr(ModeScheduleModel, "solve", fake_solve)
    path = tmp_path / "synthetic.txt"
    path.write_text("synthetic input owned by test")
    row = mode_campaign.trial("synthetic", path, method, 2, 4, 0)
    assert not row["errors"]
    assert called["generators"][0].parameters["reward_mode"] == mode
    assert called["generators"][0].parameters["strategies"] == [
        {"name": "mode_schedule_construct"},
        {"name": "mode_schedule_cp"},
    ]
    assert called["native_flow"] is False
    assert row["solver_statistics"] == {}
