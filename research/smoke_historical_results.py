"""Read-only compatibility smoke for existing result databases."""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
from typing import Any

from govdoc_compare.viewer.catalog import ResultCatalog
from govdoc_compare.viewer.queries import ViewerQueries


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--results-root",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "experiments" / "results",
    )
    args = parser.parse_args()

    catalog = ResultCatalog(args.results_root)
    records = _all_records(catalog)
    available = [record for record in records if record["available"]]
    schema_counts = Counter(record["result_schema"] for record in available)
    errors: Counter[str] = Counter()
    changed = 0

    for record in available:
        run_dir = catalog.resolve_run(str(record["run_id"]))
        protected_files = (run_dir / "manifest.json", run_dir / "result.sqlite3")
        before = tuple(_digest(path) for path in protected_files)
        try:
            _smoke_database(run_dir / "result.sqlite3")
        except Exception as exc:  # report only the safe exception class aggregate
            errors[type(exc).__name__] += 1
        if before != tuple(_digest(path) for path in protected_files):
            changed += 1

    print(
        json.dumps(
            {
                "catalog_records": len(records),
                "available_records": len(available),
                "unavailable_records": len(records) - len(available),
                "schema_counts": dict(sorted(schema_counts.items())),
                "smoke_checked": len(available),
                "query_errors": dict(sorted(errors.items())),
                "changed_results": changed,
            },
            ensure_ascii=False,
        )
    )
    return 1 if errors or changed else 0


def _all_records(catalog: ResultCatalog) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    page = 1
    while True:
        result = catalog.list_runs(page=page, page_size=100)
        records.extend(result["items"])
        if not result["has_more"]:
            return records
        page += 1


def _smoke_database(database: Path) -> None:
    reader = ViewerQueries(database)
    try:
        reader.counts()
        for category in ("exact", "similar"):
            page = reader.fetch_group_page(category, page_size=20)
            if not page["items"]:
                continue
            detail = reader.fetch_group_detail(category, page["items"][0]["group_id"])
            if category == "exact":
                occurrence = detail["occurrences"][0]
            else:
                occurrence = detail["members"][0]["occurrences"][0]
            block_index = occurrence.get(
                "source_block_index", occurrence["block_index"]
            )
            reader.fetch_context(
                occurrence["document_id"],
                int(block_index),
            )
    finally:
        reader.close()


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(4 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


if __name__ == "__main__":
    sys.exit(main())
