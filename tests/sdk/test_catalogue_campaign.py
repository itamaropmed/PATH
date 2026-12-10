from examples.sdk.hexaly_study.catalogue_campaign import plan, compare


def test_catalogue_plan_keeps_all_76_and_distinguishes_missing_implementation(tmp_path):
    folder = tmp_path / "max-cut-problem"
    folder.mkdir()
    (folder / "tiny").write_text("2 1\n1 2 1")
    report = plan(tmp_path)
    assert len(report["templates"]) == 76
    cut = next(r for r in report["templates"] if r["id"] == "max-cut-problem")
    assert cut["status"] == "ready_to_attempt" and not cut["certified_win"]
    assert any(r["status"] == "implementation_needed" for r in report["templates"])
    assert not any(r["certified_win"] for r in report["templates"])


def test_comparison_requires_complete_matched_settings_and_correct_objective_direction():
    rows = [
        {
            "method": m,
            "seed": s,
            "workers": 2,
            "budget_s": 5,
            "sha256": "same",
            "direction": "maximize",
            "objective_at_budget": v,
            "errors": [],
        }
        for m, v in [("PATH", 10), ("CP-SAT", 9), ("Hexaly", 11)]
        for s in [0, 1, 2]
    ]
    assert compare(rows, [0, 1, 2])["path_vs"] == {"CP-SAT": "win", "Hexaly": "loss"}
    assert compare(rows[:-1], [0, 1, 2])["status"] == "incomplete"
    rows[0]["workers"] = 3
    assert compare(rows, [0, 1, 2])["status"] == "incomparable"
    rows[0]["workers"] = 2
    rows[0]["errors"] = ["unsupported"]
    assert compare(rows, [0, 1, 2])["status"] == "failed_or_unsupported"


def test_bad_input_does_not_stop_remaining_catalogue_cases(tmp_path, monkeypatch):
    import json, sys
    from examples.sdk.hexaly_study import catalogue_campaign as campaign

    files = []
    for n in ["bad", "good"]:
        p = tmp_path / n
        p.write_text(n)
        files.append(p)
    manifest = tmp_path / "plan.json"
    output = tmp_path / "results.json"
    manifest.write_text(
        json.dumps(
            {
                "templates": [
                    {"id": n, "runner": "test", "status": "ready_to_attempt", "selected_paths": [str(p)]}
                    for n, p in zip(["bad", "good"], files)
                ]
            }
        )
    )

    def attempt(row, method, seconds, workers, seed):
        if row["id"] == "bad":
            raise ValueError("invalid public data")
        return {
            "method": method,
            "seed": seed,
            "budget_s": seconds,
            "status": "FEASIBLE",
            "errors": [],
            "trace": [{"seconds": 0, "objective": 5}],
        }

    monkeypatch.setattr(campaign, "execute", attempt)
    monkeypatch.setattr(
        sys, "argv", ["campaign", "run", str(manifest), str(output), "--ids", "bad", "good", "--seeds", "0"]
    )
    campaign.main()
    rows = json.loads(output.read_text())["trials"]
    assert len(rows) == 6 and sum(r["status"] == "ERROR" for r in rows) == 3
    assert all(r["objective_at_budget"] == 5 for r in rows if r["catalogue_id"] == "good")


def test_explicit_family_preserves_semantics_after_public_files_are_renamed(tmp_path):
    import pytest
    from examples.sdk.hexaly_study.data import load

    p = tmp_path / "0-renamed.txt"
    p.write_text("1 1\n5\n0 0 0.5\n")
    assert load(p, family="advertising").family == "advertising"
    p.write_text("1 0\n0 0 1 3 1.00 1.00 0\n")
    aircraft = load(p, family="aircraft")
    assert aircraft.family == "aircraft" and aircraft.target == [1]
    with pytest.raises(ValueError, match="unknown explicit"):
        load(p, family="unknown")
