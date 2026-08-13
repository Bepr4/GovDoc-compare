"""Print safe counts and resource metrics without customer text."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from govdoc_compare.storage import ResultReader


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("result_dir", type=Path)
    args = parser.parse_args()

    reader = ResultReader(args.result_dir / "result.sqlite3")
    try:
        database_counts = reader.counts()
    finally:
        reader.close()
    manifest = json.loads(
        (args.result_dir / "manifest.json").read_text(encoding="utf-8")
    )
    print(
        json.dumps(
            {
                "status": manifest["status"],
                "case_id": manifest["case_id"],
                "database_counts": database_counts,
                "pipeline_counts": manifest["counts"],
                "stage_seconds": manifest["stage_seconds"],
                "elapsed_seconds": manifest["elapsed_seconds"],
                "peak_rss_bytes": manifest["peak_rss_bytes"],
                "sizes": manifest["sizes"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
