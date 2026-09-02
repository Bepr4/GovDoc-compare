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
from collections.abc import Sequence
from typing import Any

from govdoc_compare import InputDocument, RunLimits, StructuredSimHashConfig
from govdoc_compare.telemetry import (
    PIPELINE_COMPONENTS,
    PIPELINE_STAGES,
    SAFE_FAILURE_COUNT_NAMES,
    SAFE_FAILURE_SIZE_NAMES,
)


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
_SAFE_PREFIX_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,23}")


def main(
    argv: Sequence[str] | None = None,
    *,
    repository_root: Path | None = None,
    timestamp: str | None = None,
) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-root", type=Path, default=_default_data_root())
    parser.add_argument("--case", action="append", choices=CASES)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--output-prefix", default="legacy-baseline")
    parser.add_argument(
        "--preprocessing-profile",
        required=True,
        choices=("none", "govdoc-v1"),
    )
    parser.add_argument(
        "--algorithm",
        action="append",
        required=True,
        choices=("structured-simhash", "local-reuse", "hybrid-table-prose"),
    )
    parser.add_argument("--hamming-threshold", type=int)
    parser.add_argument("--stream-scope", choices=("all", "prose"))
    parser.add_argument("--kgram-chars", type=int)
    parser.add_argument("--window-hashes", type=int)
    parser.add_argument("--min-match-chars", type=int)
    parser.add_argument("--max-seed-gap-chars", type=int)
    parser.add_argument("--max-diagonal-drift-chars", type=int)
    parser.add_argument("--alignment-band-chars", type=int)
    parser.add_argument("--max-edit-ratio", type=float)
    parser.add_argument("--max-seed-pair-product-per-key", type=int)
    parser.add_argument("--max-seed-pairs", type=int)
    parser.add_argument("--max-alignment-candidates", type=int)
    timeout_group = parser.add_mutually_exclusive_group()
    timeout_group.add_argument(
        "--timeout-seconds", type=float, default=RunLimits().timeout_seconds
    )
    timeout_group.add_argument("--no-timeout", action="store_true")
    parser.add_argument("--no-result-byte-limit", action="store_true")
    parser.add_argument("--max-blocks", type=int, default=RunLimits().max_blocks)
    args = parser.parse_args(argv)

    if args.data_root is None:
        parser.error("--data-root or GOVDOC_COMPARE_DATA_ROOT is required")
    if args.runs <= 0:
        parser.error("--runs must be positive")
    if args.max_blocks <= 0:
        parser.error("--max-blocks must be positive")
    if _SAFE_PREFIX_RE.fullmatch(args.output_prefix) is None:
        parser.error("--output-prefix is invalid")
    local_numeric_flags = (
        "kgram_chars",
        "window_hashes",
        "min_match_chars",
        "max_seed_gap_chars",
        "max_diagonal_drift_chars",
        "alignment_band_chars",
        "max_edit_ratio",
        "max_seed_pair_product_per_key",
        "max_seed_pairs",
        "max_alignment_candidates",
    )
    local_flags = ("stream_scope", *local_numeric_flags)
    if "local-reuse" in args.algorithm:
        missing = [name for name in local_flags if getattr(args, name) is None]
        if missing:
            parser.error(
                "local-reuse requires explicit parameters: "
                + ", ".join(f"--{name.replace('_', '-')}" for name in missing)
            )
    if "hybrid-table-prose" in args.algorithm:
        missing = [
            name
            for name in ("hamming_threshold", *local_numeric_flags)
            if getattr(args, name) is None
        ]
        if missing:
            parser.error(
                "hybrid-table-prose requires explicit parameters: "
                + ", ".join(f"--{name.replace('_', '-')}" for name in missing)
            )
    if not {"local-reuse", "hybrid-table-prose"}.intersection(args.algorithm) and any(
        getattr(args, name) is not None for name in local_flags
    ):
        parser.error(
            "local parameters require --algorithm local-reuse or hybrid-table-prose"
        )
    if not {"structured-simhash", "hybrid-table-prose"}.intersection(
        args.algorithm
    ) and args.hamming_threshold is not None:
        parser.error(
            "--hamming-threshold requires a SimHash-based algorithm"
        )

    repository_root = repository_root or Path(__file__).resolve().parents[1]
    results_root = repository_root / "experiments" / "results"
    results_root.mkdir(parents=True, exist_ok=True)
    selected_cases = tuple(args.case or CASES)
    timestamp = timestamp or datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    records: list[dict[str, Any]] = []
    preparations: list[dict[str, Any]] = []
    had_failure = False

    for case_id in dict.fromkeys(selected_cases):
        documents = discover_documents(args.data_root, case_id)
        bundle_id: str | None = None
        if args.preprocessing_profile == "govdoc-v1":
            print(
                json.dumps(
                    {
                        "event": "prepare_started",
                        "case_id": case_id,
                        "document_count": len(documents),
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
            prepare_command = [
                sys.executable,
                "-m",
                "govdoc_compare",
                "prepare",
                "--case-id",
                case_id,
                "--preprocessing-profile",
                "govdoc-v1",
            ]
            for document in documents:
                prepare_command.extend(
                    ["--input", f"{document.document_id}={document.path}"]
                )
            completed = subprocess.run(
                prepare_command,
                cwd=repository_root,
                check=False,
                capture_output=True,
                text=True,
            )
            preparation = _prepare_record(case_id, completed)
            preparations.append(preparation)
            print(json.dumps(preparation, ensure_ascii=False), flush=True)
            _write_summary(
                results_root,
                args.output_prefix,
                timestamp,
                records,
                preparations,
            )
            if preparation["status"] == "failed":
                had_failure = True
                continue
            bundle_id = str(preparation["bundle_id"])
        for run_number in range(1, args.runs + 1):
            comparison_id = f"cmp-{timestamp}-{case_id}-r{run_number}"
            for algorithm in dict.fromkeys(args.algorithm):
                output_name = f"{args.output_prefix}-v1-{timestamp}-{case_id}-r{run_number}"
                output_dir = results_root / algorithm / output_name
                print(
                    json.dumps(
                        {
                            "event": "run_started",
                            "case_id": case_id,
                            "comparison_id": comparison_id,
                            "algorithm_id": algorithm,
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
                    "--algorithm",
                    algorithm,
                    "--comparison-id",
                    comparison_id,
                    "--case-id",
                    case_id,
                    "--preprocessing-profile",
                    args.preprocessing_profile,
                    "--output",
                    str(output_dir),
                    "--max-blocks",
                    str(args.max_blocks),
                ]
                if bundle_id is not None:
                    command.extend(["--prepared-bundle", bundle_id])
                if args.no_timeout:
                    command.append("--no-timeout")
                else:
                    command.extend(["--timeout-seconds", str(args.timeout_seconds)])
                if args.no_result_byte_limit:
                    command.append("--no-result-byte-limit")
                if algorithm in {"structured-simhash", "hybrid-table-prose"}:
                    command.extend(
                        [
                            "--hamming-threshold",
                            str(
                                args.hamming_threshold
                                if args.hamming_threshold is not None
                                else StructuredSimHashConfig().hamming_threshold
                            ),
                        ]
                    )
                if algorithm == "local-reuse":
                    selected_local_flags = local_flags
                elif algorithm == "hybrid-table-prose":
                    selected_local_flags = local_numeric_flags
                else:
                    selected_local_flags = ()
                for name in selected_local_flags:
                    command.extend(
                        [f"--{name.replace('_', '-')}", str(getattr(args, name))]
                    )
                if bundle_id is None:
                    for document in documents:
                        command.extend(
                            ["--input", f"{document.document_id}={document.path}"]
                        )
                completed = subprocess.run(
                    command,
                    cwd=repository_root,
                    check=False,
                    capture_output=True,
                    text=True,
                )
                if completed.returncode != 0:
                    had_failure = True
                    failure = _read_failure(output_dir)
                    record = {
                        "case_id": case_id,
                        "comparison_id": comparison_id,
                        "algorithm_id": algorithm,
                        "run": run_number,
                        "status": "failed",
                        "error_type": _safe_error_type(failure.get("error_type")),
                        "exit_code": completed.returncode,
                        "preprocessing_profile": args.preprocessing_profile,
                        "prepared_bundle_id": bundle_id,
                        **_safe_failure_diagnostics(failure),
                    }
                    records.append(record)
                    print(json.dumps(records[-1], ensure_ascii=False), flush=True)
                    _write_summary(
                        results_root,
                        args.output_prefix,
                        timestamp,
                        records,
                        preparations,
                    )
                    continue

                manifest = json.loads(
                    (output_dir / "manifest.json").read_text(encoding="utf-8")
                )
                record = {
                    "case_id": case_id,
                    "comparison_id": comparison_id,
                    "algorithm_id": algorithm,
                    "run": run_number,
                    "status": manifest["status"],
                    "output_name": output_name,
                    "elapsed_seconds": manifest["elapsed_seconds"],
                    "peak_rss_bytes": manifest["peak_rss_bytes"],
                    "counts": manifest["counts"],
                    "sizes": manifest["sizes"],
                    "stage_seconds": manifest["stage_seconds"],
                    "component_seconds": manifest.get("component_seconds", {}),
                    "implementation_sha256": manifest["algorithm"][
                        "implementation_sha256"
                    ],
                    "preprocessing_profile": args.preprocessing_profile,
                    "prepared_bundle_id": bundle_id,
                }
                records.append(record)
                print(json.dumps(record, ensure_ascii=False), flush=True)
                _write_summary(
                    results_root,
                    args.output_prefix,
                    timestamp,
                    records,
                    preparations,
                )
    return 1 if had_failure else 0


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
    preparations: list[dict[str, Any]],
) -> None:
    target = results_root / f"{prefix}-{timestamp}-benchmark-summary.json"
    target.write_text(
        json.dumps(
            {
                "schema_version": 3,
                "preparations": preparations,
                "runs": records,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def _prepare_record(case_id: str, completed: Any) -> dict[str, Any]:
    if completed.returncode != 0:
        return {
            "event": "prepare_finished",
            "case_id": case_id,
            "status": "failed",
            "exit_code": int(completed.returncode),
        }
    try:
        payload = json.loads(completed.stdout)
    except (AttributeError, TypeError, json.JSONDecodeError):
        return {
            "event": "prepare_finished",
            "case_id": case_id,
            "status": "failed",
            "exit_code": 0,
            "error_type": "InvalidPrepareSummary",
        }
    bundle_id = payload.get("bundle_id") if isinstance(payload, dict) else None
    elapsed = (
        payload.get("prepare_elapsed_seconds") if isinstance(payload, dict) else None
    )
    if (
        not isinstance(bundle_id, str)
        or re.fullmatch(r"[0-9a-f]{64}", bundle_id) is None
        or not isinstance(elapsed, (int, float))
        or isinstance(elapsed, bool)
        or elapsed < 0
    ):
        return {
            "event": "prepare_finished",
            "case_id": case_id,
            "status": "failed",
            "exit_code": 0,
            "error_type": "InvalidPrepareSummary",
        }
    return {
        "event": "prepare_finished",
        "case_id": case_id,
        "status": "reused" if payload.get("status") == "reused" else "completed",
        "bundle_id": bundle_id,
        "prepare_elapsed_seconds": float(elapsed),
    }


def _read_failure(output_dir: Path) -> dict[str, Any]:
    failure_path = output_dir / "failure.json"
    if not failure_path.is_file():
        return {}
    return json.loads(failure_path.read_text(encoding="utf-8"))


def _safe_error_type(value: object) -> str:
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,63}", value):
        return value
    return "SubprocessError"


def _safe_failure_diagnostics(failure: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    elapsed = failure.get("elapsed_seconds")
    peak_rss = failure.get("peak_rss_bytes")
    if isinstance(elapsed, (int, float)) and not isinstance(elapsed, bool):
        result["elapsed_seconds"] = elapsed
    if isinstance(peak_rss, int) and not isinstance(peak_rss, bool):
        result["peak_rss_bytes"] = peak_rss
    approved_names = {
        "stage_seconds": frozenset(PIPELINE_STAGES),
        "component_seconds": frozenset(PIPELINE_COMPONENTS),
        "counts": SAFE_FAILURE_COUNT_NAMES,
        "sizes": SAFE_FAILURE_SIZE_NAMES,
    }
    for name, allowed in approved_names.items():
        values = failure.get(name)
        if not isinstance(values, dict):
            continue
        result[name] = {
            key: value
            for key, value in values.items()
            if isinstance(key, str)
            and key in allowed
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
        }
    return result


if __name__ == "__main__":
    sys.exit(main())
