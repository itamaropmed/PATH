"""Executable coverage and honest refusal contracts for published website examples."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
LIBRARY = json.loads((ROOT / "docs/site/template-library.json").read_text())
RUNNABLE = [r for r in LIBRARY if r["example_status"] != "modeling_blueprint"]


def test_all_catalogue_pages_have_model_and_language_content():
    from pathopt.templates import catalog

    assert {r["id"] for r in LIBRARY} == {r["id"] for r in catalog()["templates"]}
    assert len(RUNNABLE) == 22
    for row in LIBRARY:
        assert len(row["description"]) > 70 and len(row["constraints"]) >= 3
        assert row["objective"] and row["path"] and row["warning"] and row["variables"]
        assert [s["id"] for s in row["snippets"]] == ["python", "c", "cpp", "java", "csharp"]
        path = ROOT / "examples/sdk/catalogue_library" / (row["id"].replace("-", "_") + ".py")
        assert path.read_text() == row["snippets"][0]["code"]
        compile(path.read_text(), str(path), "exec")


@pytest.mark.parametrize("row", RUNNABLE, ids=lambda row: row["id"])
def test_runnable_catalogue_model_returns_json(row):
    native = ROOT / "native/pathopt-core/target/release"
    needs_native = row["id"] in {
        "traveling-salesman-problem-tsp",
        "capacitated-vehicle-routing-problem-cvrp",
        "vehicle-routing-problem-with-time-windows-cvrptw",
        "max-cut-problem",
    }
    binary = native / ("pathopt-maxcut" if row["id"] == "max-cut-problem" else "pathopt-routing")
    if needs_native and not binary.is_file():
        pytest.skip("optional native binary must be built to execute this model")
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "PATHOPT_ROUTING_BIN": str(native / "pathopt-routing"),
        "PATHOPT_MAXCUT_BIN": str(native / "pathopt-maxcut"),
    }
    source = ROOT / "examples/sdk/catalogue_library" / (row["id"].replace("-", "_") + ".py")
    p = subprocess.run(
        [sys.executable, str(source), "--seconds", "1"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert p.returncode == 0, p.stderr
    value = json.loads(p.stdout)
    assert (
        value.get("objective") is not None
        or value.get("penalty") is not None
        or value.get("cut") is not None
        or value.get("cost") is not None
    )
    assert "proof_scope" in value


def test_blueprint_cannot_be_mistaken_for_optimized_solution():
    path = ROOT / "examples/sdk/catalogue_library/pooling.py"
    describe = subprocess.run(
        [sys.executable, str(path), "--describe"], capture_output=True, text=True, timeout=5
    )
    assert describe.returncode == 0
    assert json.loads(describe.stdout)["status"] == "modeling_blueprint"
    solve = subprocess.run([sys.executable, str(path)], capture_output=True, text=True, timeout=5)
    assert solve.returncode == 4
    assert json.loads(solve.stdout)["status"] == "not_implemented"
    assert "objective" not in json.loads(solve.stdout)
