"""Audit all pinned template pages; store links/hashes, never vendor implementation source in Git."""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen


class PageLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.heading_level = None
        self.heading_text = []
        self.section = ""
        self.sections = []
        self.anchor = None
        self.links = []
        self.code_depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("pre", "code"):
            self.code_depth += 1
        if tag in ("h1", "h2"):
            self.heading_level = tag
            self.heading_text = []
        if tag == "a":
            self.anchor = {"href": attrs.get("href", ""), "text": "", "section": self.section}

    def handle_data(self, text):
        if self.heading_level:
            self.heading_text.append(text)
        if self.anchor is not None and not self.code_depth:
            self.anchor["text"] += text

    def handle_endtag(self, tag):
        if tag in ("pre", "code"):
            self.code_depth = max(0, self.code_depth - 1)
        if tag == self.heading_level:
            self.section = " ".join("".join(self.heading_text).split())
            self.sections.append(self.section)
            self.heading_level = None
        if tag == "a" and self.anchor is not None:
            if not self.code_depth:
                self.anchor["text"] = " ".join(self.anchor["text"].split())
                self.links.append(self.anchor)
            self.anchor = None


def inspect_page(html, url):
    parser = PageLinks()
    parser.feed(html)
    data = []
    downloads = []
    for link in parser.links:
        target = urljoin(url, link["href"])
        if urlparse(target).scheme not in ("http", "https"):
            continue
        item = {"url": target, "label": link["text"]}
        if link["section"].strip().lower() == "data" and item not in data:
            data.append(item)
        if (
            link["text"].strip().lower() == "download"
            and urlparse(target).path.lower().endswith((".zip", ".tgz", ".tar.gz", ".7z", ".rar"))
            and item not in downloads
        ):
            downloads.append(item)
    return {
        "has_data_section": any(s.strip().lower() == "data" for s in parser.sections),
        "data_links": data,
        "download_links": downloads,
    }


def fetch(template, cache):
    url = template["reference_url"]
    started = time.monotonic()
    record = {
        "id": template["id"],
        "title": template["title"],
        "category": template["category"],
        "reference_url": url,
        "historical_sdk_status": template["status"],
        "implementation_status": "requires_independent_acceptance",
        "errors": [],
    }
    try:
        request = Request(url, headers={"User-Agent": "PATH-template-coverage-audit/1.0"})
        with urlopen(request, timeout=35) as response:
            raw = response.read(8 * 1024 * 1024 + 1)
            if len(raw) > 8 * 1024 * 1024:
                raise ValueError("page exceeds audit size limit")
            final_url = response.geturl()
            if "text/html" not in response.headers.get("Content-Type", ""):
                raise ValueError("template page did not return HTML")
        (cache / (template["id"] + ".html")).write_bytes(raw)
        record.update(inspect_page(raw.decode("utf-8", errors="replace"), final_url))
        record.update(
            final_url=final_url,
            page_sha256=hashlib.sha256(raw).hexdigest(),
            fetched=True,
            fetch_seconds=time.monotonic() - started,
        )
    except Exception as exc:  # noqa: BLE001 - retain a failed audit record
        record.update(fetched=False, errors=[type(exc).__name__ + ": " + str(exc)])
    return record


def audit(catalog, output, *, workers=6):
    entries = json.loads(Path(catalog).read_text())["templates"]
    if len({e["id"] for e in entries}) != len(entries):
        raise ValueError("duplicate template IDs")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    cache = output / "page-cache"
    cache.mkdir(exist_ok=True)
    records = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = {pool.submit(fetch, entry, cache): entry for entry in entries}
        for future in as_completed(pending):
            row = future.result()
            records[row["id"]] = row
            progress = {
                "completed": len(records),
                "expected": len(entries),
                "errors": sum(not r["fetched"] for r in records.values()),
            }
            (output / "progress.json").write_text(json.dumps(progress, indent=2))
    result = {
        "schema_version": "1.0",
        "audit_date": "2026-11-30",
        "source": "https://www.hexaly.com/templates",
        "catalogue_sha256": hashlib.sha256(Path(catalog).read_bytes()).hexdigest(),
        "template_count": len(entries),
        "scope": "Every pinned template; data/download links are evidence, not a runnable or performance claim. Raw pages remain outside Git.",
        "templates": [records[e["id"]] for e in entries],
    }
    (output / "template-data-audit.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", type=Path, default=Path("src/pathopt/templates/catalog.json"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=6, choices=range(1, 9))
    args = parser.parse_args()
    result = audit(args.catalog, args.output, workers=args.workers)
    print(
        json.dumps(
            {
                "templates": result["template_count"],
                "fetched": sum(r["fetched"] for r in result["templates"]),
                "with_data_sections": sum(r.get("has_data_section", False) for r in result["templates"]),
                "with_downloads": sum(bool(r.get("download_links")) for r in result["templates"]),
            }
        )
    )


if __name__ == "__main__":
    main()
