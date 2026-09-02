"""Compare safe engineering metrics and anonymous result sets for profile A/B runs."""

from __future__ import annotations

import argparse
from collections import defaultdict
from collections.abc import Sequence
import json
from pathlib import Path
import re
import sqlite3
from typing import Any


CASES = ("001-2", "002-21", "003-10", "004-2", "005-3", "006-3", "007-4")
ALGORITHMS = ("structured-simhash", "hybrid-table-prose")
_SAFE_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,254}")


class ComparisonError(RuntimeError):
    """Raised when the A/B result contract is incomplete or inconsistent."""


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--results-root", type=Path, required=True)
    parser.add_argument("--raw-prefix", required=True)
    parser.add_argument("--clean-prefix", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)

    results_root = args.results_root.resolve(strict=True)
    raw_records, raw_preparations = _load_records(results_root, args.raw_prefix)
    clean_records, clean_preparations = _load_records(
        results_root, args.clean_prefix
    )
    if raw_preparations:
        raise ComparisonError("raw summaries must not contain preparations")
    _validate_clean_preparations(clean_preparations)

    comparisons: list[dict[str, Any]] = []
    for case_id in CASES:
        for algorithm_id in ALGORITHMS:
            key = (case_id, algorithm_id)
            if key not in raw_records or key not in clean_records:
                raise ComparisonError(f"missing A/B record for {case_id}/{algorithm_id}")
            comparisons.append(
                compare_record_pair(
                    results_root,
                    raw_records[key],
                    clean_records[key],
                )
            )

    payload = {
        "schema_version": 1,
        "raw_prefix": args.raw_prefix,
        "clean_prefix": args.clean_prefix,
        "case_count": len(CASES),
        "algorithm_count": len(ALGORITHMS),
        "comparison_count": len(comparisons),
        "clean_preparations": clean_preparations,
        "comparisons": comparisons,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_name(f".{args.output.name}.tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(args.output)
    print(
        json.dumps(
            {
                "status": "completed",
                "comparison_count": len(comparisons),
                "output": str(args.output),
            },
            ensure_ascii=False,
        )
    )
    return 0


def compare_record_pair(
    results_root: Path,
    raw_record: dict[str, Any],
    clean_record: dict[str, Any],
) -> dict[str, Any]:
    """Compare one current-code raw/clean result pair without exporting signatures."""
    case_id = _required_string(raw_record, "case_id")
    algorithm_id = _required_string(raw_record, "algorithm_id")
    if clean_record.get("case_id") != case_id or clean_record.get(
        "algorithm_id"
    ) != algorithm_id:
        raise ComparisonError("A/B record identities differ")
    if raw_record.get("preprocessing_profile") != "none":
        raise ComparisonError("A record is not the none profile")
    if clean_record.get("preprocessing_profile") != "govdoc-v1":
        raise ComparisonError("B record is not the govdoc-v1 profile")

    base = {
        "case_id": case_id,
        "algorithm_id": algorithm_id,
        "raw_status": raw_record.get("status"),
        "clean_status": clean_record.get("status"),
    }
    if raw_record.get("status") != "completed" or clean_record.get(
        "status"
    ) != "completed":
        return {**base, "comparable": False}

    raw_dir = _result_directory(results_root, raw_record)
    clean_dir = _result_directory(results_root, clean_record)
    raw_manifest = _read_manifest(raw_dir)
    clean_manifest = _read_manifest(clean_dir)
    _validate_manifest_pair(raw_manifest, clean_manifest, case_id, algorithm_id)

    raw_schema, raw_sets = semantic_result_sets(raw_dir / "result.sqlite3")
    clean_schema, clean_sets = semantic_result_sets(clean_dir / "result.sqlite3")
    expected_raw_schema = 4 if algorithm_id == "structured-simhash" else 5
    if raw_schema != expected_raw_schema or clean_schema != 6:
        raise ComparisonError("unexpected A/B result schema")

    return {
        **base,
        "comparable": True,
        "raw_schema": raw_schema,
        "clean_schema": clean_schema,
        "same_algorithm_config": True,
        "same_run_limits": True,
        "same_implementation": True,
        "engineering": _engineering_comparison(raw_manifest, clean_manifest),
        "semantic_results": {
            name: compare_signature_sets(raw_sets[name], clean_sets[name])
            for name in sorted(raw_sets)
        },
    }


def semantic_result_sets(
    database_path: Path,
) -> tuple[int, dict[str, set[tuple[Any, ...]]]]:
    """Load anonymous in-memory signatures from one completed v4/v5/v6 result."""
    connection = sqlite3.connect(
        f"{database_path.resolve(strict=True).as_uri()}?mode=ro&immutable=1",
        uri=True,
    )
    try:
        schema = int(connection.execute("PRAGMA user_version").fetchone()[0])
        if schema not in {4, 5, 6}:
            raise ComparisonError(f"unsupported result schema: {schema}")
        if connection.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ComparisonError("result database integrity check failed")
        if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise ComparisonError("result database foreign key check failed")

        items = {
            int(item_id): (str(item_kind), bytes(digest))
            for item_id, item_kind, digest in connection.execute(
                """SELECT mi.item_id, mi.item_kind, s.sha256
                   FROM match_items AS mi
                   JOIN strings AS s ON s.string_id = mi.canonical_string_id"""
            )
        }
        exact = _exact_signatures(connection, items)
        similar = _similar_signatures(connection, items)
        evidence = _evidence_signatures(connection, items)
        occurrences = _occurrence_signatures(connection, items)
        return schema, _partition_signatures(
            exact=exact,
            similar=similar,
            evidence=evidence,
            occurrences=occurrences,
        )
    finally:
        connection.close()


def compare_signature_sets(
    raw: set[tuple[Any, ...]], clean: set[tuple[Any, ...]]
) -> dict[str, int | float]:
    """Return only safe cardinalities; never serialize individual signatures."""
    intersection = len(raw & clean)
    union = len(raw | clean)
    return {
        "raw": len(raw),
        "clean": len(clean),
        "intersection": intersection,
        "raw_only": len(raw - clean),
        "clean_only": len(clean - raw),
        "jaccard": 1.0 if union == 0 else intersection / union,
    }


def _exact_signatures(
    connection: sqlite3.Connection,
    items: dict[int, tuple[str, bytes]],
) -> set[tuple[Any, ...]]:
    result: set[tuple[Any, ...]] = set()
    for group_id, representative in connection.execute(
        "SELECT group_id, representative_item_id FROM match_groups WHERE category = 'exact'"
    ):
        documents = tuple(
            sorted(
                {
                    str(row[0])
                    for row in connection.execute(
                        "SELECT document_id FROM occurrences WHERE item_id = ?",
                        (representative,),
                    )
                }
            )
        )
        kind, digest = items[int(representative)]
        result.add((kind, digest, documents))
    return result


def _similar_signatures(
    connection: sqlite3.Connection,
    items: dict[int, tuple[str, bytes]],
) -> set[tuple[Any, ...]]:
    result: set[tuple[Any, ...]] = set()
    for group_id, representative in connection.execute(
        "SELECT group_id, representative_item_id FROM match_groups WHERE category = 'similar'"
    ):
        representative_identity = items[int(representative)]
        members = tuple(
            sorted(
                items[int(row[0])]
                for row in connection.execute(
                    "SELECT item_id FROM group_members WHERE group_id = ?",
                    (group_id,),
                )
            )
        )
        if any(member[0] != representative_identity[0] for member in members):
            raise ComparisonError("similar group mixes item kinds")
        result.add(
            (
                representative_identity[0],
                representative_identity[1],
                members,
            )
        )
    return result


def _evidence_signatures(
    connection: sqlite3.Connection,
    items: dict[int, tuple[str, bytes]],
) -> set[tuple[Any, ...]]:
    metrics: dict[int, list[tuple[str, str]]] = defaultdict(list)
    for edge_id, metric, value in connection.execute(
        "SELECT edge_id, metric, value FROM edge_metrics ORDER BY edge_id, metric"
    ):
        metrics[int(edge_id)].append((str(metric), float(value).hex()))
    operations: dict[int, list[tuple[str, int, int, int, int]]] = defaultdict(list)
    for row in connection.execute(
        """SELECT edge_id, op, left_start, left_end, right_start, right_end
           FROM alignment_ops ORDER BY edge_id, ordinal"""
    ):
        operations[int(row[0])].append(
            (str(row[1]), int(row[2]), int(row[3]), int(row[4]), int(row[5]))
        )

    result: set[tuple[Any, ...]] = set()
    for row in connection.execute(
        """SELECT edge_id, left_item_id, right_item_id, verifier,
                  primary_metric, primary_value, threshold, score_direction
           FROM evidence_edges"""
    ):
        edge_id = int(row[0])
        left = items[int(row[1])]
        right = items[int(row[2])]
        if left[0] != right[0]:
            raise ComparisonError("evidence edge mixes item kinds")
        ops = tuple(operations.get(edge_id, ()))
        if right < left:
            left, right = right, left
            ops = tuple(_swap_operation(operation) for operation in ops)
        result.add(
            (
                left[0],
                left[1],
                right[1],
                str(row[3]),
                str(row[4]),
                float(row[5]).hex(),
                float(row[6]).hex(),
                str(row[7]),
                tuple(metrics.get(edge_id, ())),
                ops,
            )
        )
    return result


def _swap_operation(
    operation: tuple[str, int, int, int, int]
) -> tuple[str, int, int, int, int]:
    op, left_start, left_end, right_start, right_end = operation
    swapped_op = {"insert": "delete", "delete": "insert"}.get(op, op)
    return swapped_op, right_start, right_end, left_start, left_end


def _occurrence_signatures(
    connection: sqlite3.Connection,
    items: dict[int, tuple[str, bytes]],
) -> set[tuple[Any, ...]]:
    return {
        (items[int(item_id)][0], items[int(item_id)][1], str(document_id), int(count))
        for item_id, document_id, count in connection.execute(
            """SELECT item_id, document_id, COUNT(*)
               FROM occurrences GROUP BY item_id, document_id"""
        )
    }


def _partition_signatures(
    **values: set[tuple[Any, ...]],
) -> dict[str, set[tuple[Any, ...]]]:
    result: dict[str, set[tuple[Any, ...]]] = {}
    for name, signatures in values.items():
        result[f"{name}_all"] = signatures
        result[f"{name}_table"] = {
            signature for signature in signatures if signature[0] == "structured_unit"
        }
        result[f"{name}_prose"] = {
            signature for signature in signatures if signature[0] == "aligned_region"
        }
    return result


def _engineering_comparison(
    raw: dict[str, Any], clean: dict[str, Any]
) -> dict[str, Any]:
    return {
        "elapsed_seconds": _number_pair(
            raw.get("elapsed_seconds"), clean.get("elapsed_seconds")
        ),
        "peak_rss_bytes": _number_pair(
            raw.get("peak_rss_bytes"), clean.get("peak_rss_bytes")
        ),
        "counts": _numeric_mapping_pair(raw.get("counts"), clean.get("counts")),
        "sizes": _numeric_mapping_pair(raw.get("sizes"), clean.get("sizes")),
        "stage_seconds": _numeric_mapping_pair(
            raw.get("stage_seconds"), clean.get("stage_seconds")
        ),
        "component_seconds": _numeric_mapping_pair(
            raw.get("component_seconds"), clean.get("component_seconds")
        ),
    }


def _numeric_mapping_pair(raw: object, clean: object) -> dict[str, Any]:
    raw_mapping = raw if isinstance(raw, dict) else {}
    clean_mapping = clean if isinstance(clean, dict) else {}
    names = sorted(set(raw_mapping) | set(clean_mapping))
    return {
        name: _number_pair(raw_mapping.get(name), clean_mapping.get(name))
        for name in names
        if _is_number(raw_mapping.get(name)) or _is_number(clean_mapping.get(name))
    }


def _number_pair(raw: object, clean: object) -> dict[str, int | float | None]:
    raw_number = raw if _is_number(raw) else None
    clean_number = clean if _is_number(clean) else None
    difference = (
        clean_number - raw_number
        if raw_number is not None and clean_number is not None
        else None
    )
    ratio = (
        clean_number / raw_number
        if raw_number not in {None, 0} and clean_number is not None
        else None
    )
    return {
        "raw": raw_number,
        "clean": clean_number,
        "difference": difference,
        "clean_over_raw": ratio,
    }


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _load_records(
    results_root: Path, prefix: str
) -> tuple[dict[tuple[str, str], dict[str, Any]], list[dict[str, Any]]]:
    if _SAFE_NAME_RE.fullmatch(prefix) is None:
        raise ComparisonError("invalid benchmark prefix")
    paths = sorted(results_root.glob(f"{prefix}-*-benchmark-summary.json"))
    if not paths:
        raise ComparisonError(f"no benchmark summaries found for {prefix}")
    records: dict[tuple[str, str], dict[str, Any]] = {}
    preparations: list[dict[str, Any]] = []
    for path in paths:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("schema_version") != 3:
            raise ComparisonError("unsupported benchmark summary")
        for preparation in payload.get("preparations", []):
            if not isinstance(preparation, dict):
                raise ComparisonError("invalid preparation record")
            preparations.append(preparation)
        for record in payload.get("runs", []):
            if not isinstance(record, dict):
                raise ComparisonError("invalid run record")
            key = (
                _required_string(record, "case_id"),
                _required_string(record, "algorithm_id"),
            )
            if key in records:
                raise ComparisonError(f"duplicate benchmark record: {key}")
            records[key] = record
    return records, preparations


def _validate_clean_preparations(preparations: list[dict[str, Any]]) -> None:
    by_case: dict[str, dict[str, Any]] = {}
    for preparation in preparations:
        case_id = _required_string(preparation, "case_id")
        if case_id in by_case:
            raise ComparisonError("duplicate clean preparation")
        if preparation.get("status") != "reused":
            raise ComparisonError("clean preparation did not reuse its bundle")
        bundle_id = preparation.get("bundle_id")
        if not isinstance(bundle_id, str) or re.fullmatch(r"[0-9a-f]{64}", bundle_id) is None:
            raise ComparisonError("invalid clean bundle identity")
        by_case[case_id] = preparation
    if set(by_case) != set(CASES):
        raise ComparisonError("clean preparations do not cover seven cases")


def _result_directory(results_root: Path, record: dict[str, Any]) -> Path:
    algorithm_id = _required_string(record, "algorithm_id")
    output_name = _required_string(record, "output_name")
    if algorithm_id not in ALGORITHMS or _SAFE_NAME_RE.fullmatch(output_name) is None:
        raise ComparisonError("unsafe result identity")
    path = results_root / algorithm_id / output_name
    resolved = path.resolve(strict=True)
    if resolved.parent != (results_root / algorithm_id).resolve(strict=True):
        raise ComparisonError("result escapes its algorithm directory")
    return resolved


def _read_manifest(result_dir: Path) -> dict[str, Any]:
    path = result_dir / "manifest.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("status") != "completed":
        raise ComparisonError("result manifest is not completed")
    return payload


def _validate_manifest_pair(
    raw: dict[str, Any],
    clean: dict[str, Any],
    case_id: str,
    algorithm_id: str,
) -> None:
    for manifest in (raw, clean):
        if manifest.get("case_id") != case_id:
            raise ComparisonError("manifest case identity differs")
        algorithm = manifest.get("algorithm")
        if not isinstance(algorithm, dict) or algorithm.get("id") != algorithm_id:
            raise ComparisonError("manifest algorithm identity differs")
    if raw.get("config") != clean.get("config"):
        raise ComparisonError("A/B algorithm config or run limits differ")
    if raw["algorithm"].get("implementation_sha256") != clean["algorithm"].get(
        "implementation_sha256"
    ):
        raise ComparisonError("A/B implementation identities differ")
    preprocessing = clean.get("preprocessing")
    if not isinstance(preprocessing, dict) or preprocessing.get("profile_id") != "govdoc-v1":
        raise ComparisonError("clean manifest lacks govdoc-v1 identity")
    if "preprocessing" in raw:
        raise ComparisonError("raw manifest unexpectedly contains preprocessing")


def _required_string(mapping: dict[str, Any], name: str) -> str:
    value = mapping.get(name)
    if not isinstance(value, str):
        raise ComparisonError(f"missing string field: {name}")
    return value


if __name__ == "__main__":
    raise SystemExit(main())
