import copy
from examples.sdk.hexaly_study.competitive_scorecard import compare_case, scorecard


def rows(score=False, seed_optimum=False, proof=True):
    result = []
    for seed in range(5):
        for method, seconds in [("PATH native", 0.1), ("CP-SAT", 0.6), ("Hexaly", 0.8)]:
            value = 0 if not score or method == "PATH native" else 2
            common = 0 if seed_optimum else 10
            events = [dict(seconds=0.01, objective=common, source="common_seed")]
            if value < common:
                events.append(dict(seconds=seconds, objective=value, source="validated"))
            result.append(
                dict(
                    catalogue_id="social-golfer-problem",
                    instance="case",
                    method=method,
                    seed=seed,
                    budget_s=2,
                    workers=4,
                    sha256="a" * 64,
                    direction="minimize",
                    objective_at_budget=value,
                    objective=value,
                    trace=events,
                    errors=[],
                    original_validated=True,
                    solution=[[0]],
                    status="FEASIBLE",
                    proof_scope="global" if proof and (not score or method == "PATH native") else "none",
                )
            )
    return result


def test_equal_proven_optimum_faster_counts_and_quality_is_separate():
    result = compare_case(rows(), list(range(5)))
    assert result["qualified"] and result["status"] == "equal_optimum_speed"
    assert not result["strict_joint_score_win"]
    assert all(v > 1.1 for v in result["paired_speed_ratio_ci_lower"].values())


def test_seeded_optima_unproven_ties_and_incomplete_trials_do_not_count():
    assert not compare_case(rows(seed_optimum=True), list(range(5)))["qualified"]
    assert not compare_case(rows(proof=False), list(range(5)))["qualified"]
    assert not compare_case(rows()[:-1], list(range(5)))["qualified"]
    assert not compare_case(rows(), [0, 1, 2])["qualified"]


def test_score_win_records_censored_speed_without_inventing_factor():
    result = compare_case(rows(score=True), list(range(5)))
    assert result["qualified"] and result["strict_joint_score_win"]
    assert result["status"] == "joint_score_and_censored_speed"
    assert "paired_speed_ratio_ci_lower" not in result


def test_failed_mismatched_and_contradictory_proofs_do_not_count():
    bad = rows()
    bad[0]["errors"] = ["backend error"]
    assert not compare_case(bad, list(range(5)))["qualified"]
    bad = rows()
    bad[0]["workers"] = 8
    assert not compare_case(bad, list(range(5)))["qualified"]
    bad = rows(score=True)
    for row in bad:
        if row["method"] == "CP-SAT":
            row["proof_scope"] = "global"
    assert compare_case(bad, list(range(5)))["status"] == "conflicting_original_optima"
    bad = rows(score=True)
    for row in bad:
        if row["method"] == "PATH native":
            row["proof_scope"] = "bank"
        elif row["method"] == "CP-SAT":
            row["proof_scope"] = "global"
    assert not compare_case(bad, list(range(5)))["qualified"]


def test_family_gate_requires_two_declared_heldouts_not_two_development_cases():
    data = rows() + [dict(r, instance="other", sha256="b" * 64) for r in rows()]
    config = dict(
        campaign_id="test",
        seeds=list(range(5)),
        cases=[
            dict(id="social-golfer-problem", path="case", role="heldout"),
            dict(id="social-golfer-problem", path="other", role="development"),
        ],
    )
    result = scorecard([dict(configuration=config, trials=data)])
    assert result["total"] == 76 and result["supported"] == 25 and result["qualified_catalogue_wins"] == 0
    config["cases"][1]["role"] = "heldout"
    result = scorecard([dict(configuration=config, trials=data)])
    assert result["qualified_catalogue_wins"] == 1
    assert next(r for r in result["entries"] if r["id"] == "social-golfer-problem")["qualified_win"]


def test_duplicate_rows_and_synthetic_bad_time_series_do_not_count():
    bad = rows()
    bad.append(copy.deepcopy(bad[0]))
    assert not compare_case(bad, list(range(5)))["qualified"]
    bad = rows()
    bad[0]["trace"] = [dict(seconds=-1, objective=0, source="validated")]
    assert not compare_case(bad, list(range(5)))["qualified"]


def test_campaign_honors_explicit_method_list_and_catalogue_roles(tmp_path, monkeypatch):
    import json, sys
    from examples.sdk.hexaly_study import discrete_campaign as campaign

    manifest = tmp_path / "config.json"
    output = tmp_path / "out.json"
    methods = ["PATH native", "PATH algebraic", "CP-SAT", "Hexaly"]
    config = dict(
        seconds=1,
        workers=1,
        seeds=[0],
        methods=methods,
        cases=[dict(id="facility-location-problem-flp", family="flp", path="sample", role="heldout")],
    )
    manifest.write_text(json.dumps(config))
    monkeypatch.setattr(
        campaign,
        "trial",
        lambda path, family, method, seconds, workers, seed: dict(
            method=method, objective_at_budget=3, errors=[]
        ),
    )
    monkeypatch.setattr(sys, "argv", ["campaign", str(manifest), str(output)])
    campaign.main()
    record = json.loads(output.read_text())
    assert [r["method"] for r in record["trials"]] == methods
    assert all(
        r["case_role"] == "heldout" and r["catalogue_id"] == "facility-location-problem-flp"
        for r in record["trials"]
    )


def test_faster_alternative_cp_model_prevents_false_joint_speed_win():
    data = rows() + [
        dict(
            r,
            method="CP-SAT IR",
            trace=[
                dict(seconds=0.01, objective=10, source="common_seed"),
                dict(seconds=0.02, objective=0, source="validated"),
            ],
        )
        for r in rows()
        if r["method"] == "CP-SAT"
    ]
    result = compare_case(data, list(range(5)), baseline_methods=["CP-SAT", "CP-SAT IR", "Hexaly"])
    assert not result["qualified"] and result["paired_speed_ratio_ci_lower"]["CP-SAT IR"] < 1
    cases = [
        dict(
            id="social-golfer-problem",
            path=name,
            role="heldout",
            baseline_methods=["CP-SAT", "CP-SAT IR", "Hexaly"],
        )
        for name in ("case", "other")
    ]
    all_rows = data + [dict(r, instance="other", sha256="b" * 64) for r in data]
    config = dict(campaign_id="alternative-model", cases=cases, seeds=list(range(5)))
    assert scorecard([dict(configuration=config, trials=all_rows)])["qualified_catalogue_wins"] == 0


def test_published_optimum_requires_verified_input_binding():
    data = rows(proof=False)
    reference = dict(
        value=0,
        input_sha256="a" * 64,
        verified_mapping=True,
        status="publisher_reports_optimal",
        source_url="https://example.org/optima",
        source_sha256="f" * 64,
    )
    assert compare_case(data, list(range(5)), reference=reference)["qualified"]
    reference["input_sha256"] = "b" * 64
    assert not compare_case(data, list(range(5)), reference=reference)["qualified"]


def test_renamed_duplicate_inputs_do_not_satisfy_two_heldout_gate():
    data = rows() + [dict(r, instance="renamed") for r in rows()]
    config = dict(
        campaign_id="duplicates",
        seeds=list(range(5)),
        cases=[dict(id="social-golfer-problem", path=name, role="heldout") for name in ("case", "renamed")],
    )
    assert scorecard([dict(configuration=config, trials=data)])["qualified_catalogue_wins"] == 0
