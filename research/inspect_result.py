"""Print safe counts and resource metrics without customer text."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from govdoc_compare.viewer.catalog import ResultCatalog
from govdoc_compare.viewer.queries import ViewerQueries


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("result_dir", type=Path)
    args = parser.parse_args()

    result_dir = args.result_dir.resolve()
    if result_dir.parent.name in {
        "structured-simhash",
        "local-reuse",
        "hybrid-table-prose",
    }:
        results_root = result_dir.parent.parent
        run_id = f"{result_dir.parent.name}:{result_dir.name}"
    else:
        results_root = result_dir.parent
        run_id = result_dir.name
    catalog = ResultCatalog(results_root)
    safe_manifest = catalog.read_safe_manifest(run_id)
    reader = ViewerQueries(result_dir / "result.sqlite3")
    try:
        database_counts = reader.counts()
    finally:
        reader.close()
    print(
        json.dumps(
            {
                "status": safe_manifest["status"],
                "case_id": safe_manifest["case_id"],
                "comparison_id": safe_manifest["comparison_id"],
                "algorithm_id": safe_manifest["algorithm"]["id"],
                "database_counts": database_counts,
                "pipeline_counts": safe_manifest["counts"],
                "stage_seconds": safe_manifest["stage_seconds"],
                "component_seconds": safe_manifest["component_seconds"],
                "elapsed_seconds": safe_manifest["elapsed_seconds"],
                "peak_rss_bytes": safe_manifest["peak_rss_bytes"],
                "sizes": safe_manifest["sizes"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
