"""Repeat safe full-case benchmarks against the read-only external dataset."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

from govdoc_compare import InputDocument


CASES = ("001-2", "002-21", "003-10", "004-2", "005-3", "006-3", "007-4")
EXPECTED_DOCUMENTS = {
    "001-2": 2,
    "002-21": 21,
    "003-10": 10,
    "004-2": 2,
    "005-3": 3,
    "006-3": 3,
    "007-4": 4,
}
_SAFE_PREFIX_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-root", type=Path, default=_default_data_root())
    parser.add_argument("--case", action="append", choices=CASES)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--output-prefix", default="legacy-baseline")
    parser.add_argument("--timeout-seconds", type=float, default=300.0)
    args = parser.parse_args()

    if args.data_root is None:
        parser.error("--data-root or GOVDOC_COMPARE_DATA_ROOT is required")
    if args.runs <= 0:
        parser.error("--runs must be positive")
    if _SAFE_PREFIX_RE.fullmatch(args.output_prefix) is None:
        parser.error("--output-prefix is invalid")

    repository_root = Path(__file__).resolve().parents[1]
    results_root = repository_root / "experiments" / "results"
    results_root.mkdir(parents=True, exist_ok=True)
    selected_cases = tuple(args.case or CASES)
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    records: list[dict[str, Any]] = []

    for case_id in selected_cases:
        documents = discover_documents(args.data_root, case_id)
        for run_number in range(1, args.runs + 1):
            output_name = f"{args.output_prefix}-{timestamp}-{case_id}-r{run_number}"
            output_dir = results_root / output_name
            print(
                json.dumps(
                    {
                        "event": "run_started",
                        "case_id": case_id,
                        "run": run_number,
                        "document_count": len(documents),
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
            command = [
                sys.executable,
                "-m",
                "govdoc_compare",
                "run",
                "--case-id",
                case_id,
                "--output",
                str(output_dir),
                "--timeout-seconds",
                str(args.timeout_seconds),
            ]
            for document in documents:
                command.extend(["--input", f"{document.document_id}={document.path}"])
            completed = subprocess.run(
                command,
                cwd=repository_root,
                check=False,
                capture_output=True,
                text=True,
            )
            if completed.returncode != 0:
                failure = _read_failure(output_dir)
                records.append(
                    {
                        "case_id": case_id,
                        "run": run_number,
                        "status": "failed",
                        "error_type": failure.get("error_type", "SubprocessError"),
                        "exit_code": completed.returncode,
                    }
                )
                print(json.dumps(records[-1], ensure_ascii=False), flush=True)
                _write_summary(results_root, args.output_prefix, timestamp, records)
                return 1

            manifest = json.loads(
                (output_dir / "manifest.json").read_text(encoding="utf-8")
            )
            record = {
                "case_id": case_id,
                "run": run_number,
                "status": manifest["status"],
                "output_name": output_name,
                "elapsed_seconds": manifest["elapsed_seconds"],
                "peak_rss_bytes": manifest["peak_rss_bytes"],
                "counts": manifest["counts"],
                "sizes": manifest["sizes"],
                "stage_seconds": manifest["stage_seconds"],
                "implementation_sha256": manifest["algorithms"][
                    "implementation_sha256"
                ],
            }
            records.append(record)
            print(json.dumps(record, ensure_ascii=False), flush=True)
            _write_summary(results_root, args.output_prefix, timestamp, records)
    return 0


def discover_documents(data_root: Path, case_id: str) -> list[InputDocument]:
    uploads = data_root / case_id / "uploads"
    paths = sorted(
        path for path in uploads.iterdir() if path.is_file() and path.suffix == ".md"
    )
    expected = EXPECTED_DOCUMENTS[case_id]
    if len(paths) != expected:
        raise ValueError(
            f"anonymous case {case_id} expected {expected} Markdown inputs"
        )
    return [
        InputDocument(document_id=f"d{index:04d}", path=path)
        for index, path in enumerate(paths, start=1)
    ]


def _default_data_root() -> Path | None:
    value = os.environ.get("GOVDOC_COMPARE_DATA_ROOT")
    return Path(value) if value else None


def _write_summary(
    results_root: Path,
    prefix: str,
    timestamp: str,
    records: list[dict[str, Any]],
) -> None:
    target = results_root / f"{prefix}-{timestamp}-benchmark-summary.json"
    target.write_text(
        json.dumps({"schema_version": 1, "runs": records}, ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )


def _read_failure(output_dir: Path) -> dict[str, Any]:
    failure_path = output_dir / "failure.json"
    if not failure_path.is_file():
        return {}
    return json.loads(failure_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    sys.exit(main())
