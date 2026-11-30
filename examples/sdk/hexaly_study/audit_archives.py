"""Inspect public example archives without extracting/copying vendor model implementations."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.request import Request, urlopen

CODE_SUFFIXES = {
    ".py",
    ".cpp",
    ".c",
    ".h",
    ".hpp",
    ".hxm",
    ".lsp",
    ".java",
    ".cs",
    ".ipynb",
    ".md",
    ".pdf",
    ".html",
    ".exe",
    ".dll",
    ".so",
    ".dylib",
}


def inspect_archive(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        members = archive.infolist()
        if len(members) > 20000 or sum(i.file_size for i in members) > 512 * 1024 * 1024:
            raise ValueError("archive listing exceeds audit size limit")
        candidates = []
        for info in members:
            name = info.filename
            path = Path(name)
            if (
                info.is_dir()
                or "__MACOSX" in path.parts
                or path.name.startswith((".", "README", "readme", "LICENSE"))
            ):
                continue
            if path.suffix.lower() not in CODE_SUFFIXES and (
                "instances" in [p.lower() for p in path.parts]
                or path.suffix.lower() in {".fjs", ".sm", ".mm", ".rcp", ".vrp", ".tsp", ".nfb"}
            ):
                candidates.append({"member": name, "bytes": info.file_size})
        return {
            "member_count": len(members),
            "candidate_data_members": candidates,
            "candidate_data_member_count": len(candidates),
            "archive_uncompressed_bytes": sum(i.file_size for i in members),
        }


def fetch_archive(row, cache, max_bytes):
    result = {"id": row["id"], "archive_url": None, "errors": []}
    links = row.get("download_links", [])
    if not links:
        return dict(
            result, status="no_archive_link", candidate_data_members=[], candidate_data_member_count=0
        )
    url = links[0]["url"]
    result["archive_url"] = url
    try:
        path = cache / (row["id"] + ".zip")
        if path.exists():
            raw = path.read_bytes()
        else:
            with urlopen(Request(url, headers={"User-Agent": "PATH-data-audit/1.0"}), timeout=60) as response:
                raw = response.read(max_bytes + 1)
            if len(raw) > max_bytes:
                raise ValueError("download exceeds configured archive limit")
            path.write_bytes(raw)
        result.update(inspect_archive(raw))
        result.update(
            status="inspected", archive_sha256=hashlib.sha256(raw).hexdigest(), archive_bytes=len(raw)
        )
    except Exception as exc:  # noqa: BLE001 - retain a failed audit record
        result.update(status="error", errors=[type(exc).__name__ + ": " + str(exc)])
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, choices=range(1, 7), default=4)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    cache = args.output / "archive-cache"
    cache.mkdir(exist_ok=True)
    rows = json.loads(args.audit.read_text())["templates"]
    results = {}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        pending = [pool.submit(fetch_archive, row, cache, 32 * 1024 * 1024) for row in rows]
        for future in as_completed(pending):
            r = future.result()
            results[r["id"]] = r
            (args.output / "archive-progress.json").write_text(
                json.dumps({"completed": len(results), "expected": len(rows)}, indent=2)
            )
    output = {
        "schema_version": "1.0",
        "audit_date": "2026-11-30",
        "scope": "Archive member listing only; candidate data members require format validation. Vendor model implementations are not extracted or committed.",
        "templates": [results[row["id"]] for row in rows],
    }
    (args.output / "template-archive-audit.json").write_text(json.dumps(output, indent=2) + "\n")
    print(
        json.dumps(
            {
                "inspected": sum(r["status"] == "inspected" for r in results.values()),
                "errors": sum(r["status"] == "error" for r in results.values()),
                "with_candidate_data": sum(bool(r.get("candidate_data_members")) for r in results.values()),
            }
        )
    )


if __name__ == "__main__":
    main()
