import io
import json
import zipfile
from pathlib import Path

from examples.sdk.hexaly_study.audit_archives import inspect_archive
from examples.sdk.hexaly_study.audit_templates import inspect_page


def test_template_links_exclude_navigation_and_code():
    html = """<a href="/download">Download</a><h1>Example</h1>
    <h2>Data</h2><a href="https://example.org/data">Public data</a>
    <h2>Code</h2><pre><code><a href="bad.zip">Download</a></code></pre>
    <a href="/examples/example.zip">Download</a>"""
    result = inspect_page(html, "https://www.hexaly.com/templates/example")
    assert result["has_data_section"]
    assert result["data_links"] == [{"url": "https://example.org/data", "label": "Public data"}]
    assert result["download_links"] == [
        {"url": "https://www.hexaly.com/examples/example.zip", "label": "Download"}
    ]


def test_archive_audit_lists_data_without_extracting_code():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("example/instances/one.txt", "1 2 3")
        archive.writestr("example/instances/model.py", "vendor source")
        archive.writestr("example/instances/.hidden", "hidden")
        archive.writestr("__MACOSX/instances/a.txt", "metadata")
        archive.writestr("example/model.cpp", "vendor source")
    result = inspect_archive(buffer.getvalue())
    assert result["candidate_data_members"] == [{"member": "example/instances/one.txt", "bytes": 5}]


def test_all_template_coverage_keeps_each_gate_separate():
    root = Path(__file__).resolve().parents[2]
    ledger = json.loads((root / "examples/sdk/hexaly_study/all_template_coverage.json").read_text())
    assert len(ledger["templates"]) == 76
    assert len({r["id"] for r in ledger["templates"]}) == 76
    assert all(r["page_fetched"] and r["archive_inspected"] for r in ledger["templates"])
    assert sum(r["new_reader_validated_files"] for r in ledger["templates"]) == 151
    assert all(r["representative_performance_gate"] == "pending" for r in ledger["templates"])
