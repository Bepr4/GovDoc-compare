"""Safely discover legacy flat and schema-v4/v5/v6 two-level result runs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
import math
from pathlib import Path
import re
import sqlite3
from typing import Any

from govdoc_compare.config import (
    HYBRID_TABLE_PROSE_VERSION,
    LOCAL_REUSE_VERSION,
    SIMHASH_VERSION,
    STRUCTURED_SIMHASH_VERSION,
)
from govdoc_compare.storage import SUPPORTED_SCHEMA_VERSIONS


_RUN_PART_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,254}")
_CASE_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_ALGORITHM_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+:-]{0,127}")
_DOCUMENT_ID_RE = re.compile(r"d[0-9]{4}")
_SHA256_RE = re.compile(r"[0-9a-f]{64}")
_ALGORITHM_DIRS = {"structured-simhash", "local-reuse", "hybrid-table-prose"}
_ALGORITHM_VERSIONS = {
    "structured-simhash": frozenset({STRUCTURED_SIMHASH_VERSION}),
    "local-reuse": frozenset({"local-reuse-v1", LOCAL_REUSE_VERSION}),
    "hybrid-table-prose": frozenset({HYBRID_TABLE_PROSE_VERSION}),
}
_VERSIONED_RUN_RE = re.compile(
    r"(?P<series>[A-Za-z0-9][A-Za-z0-9._-]{0,63})"
    r"-v(?P<version>[0-9]+)-(?P<timestamp>[0-9]{8}T[0-9]{6}Z)"
    r"-(?P<case_sequence>[0-9]{3})(?:-[0-9]+)?-r(?P<repeat>[1-9][0-9]*)"
)
_UNVERSIONED_RUN_RE = re.compile(
    r"(?P<series>[A-Za-z0-9][A-Za-z0-9._-]{0,63})"
    r"-(?P<timestamp>[0-9]{8}T[0-9]{6}Z)"
    r"-(?P<case_sequence>[0-9]{3})(?:-[0-9]+)?-r(?P<repeat>[1-9][0-9]*)"
)
_MAX_MANIFEST_BYTES = 2 * 1024**2
_SAFE_COUNT_NAMES = (
    "documents",
    "blocks",
    "source_blocks",
    "short_prose_blocks",
    "short_table_rows",
    "layout_noise_blocks",
    "non_content_blocks",
    "table_parse_failed_blocks",
    "html_table_blocks",
    "html_table_recovered_blocks",
    "pipe_table_blocks",
    "implicitly_closed_table_rows",
    "skipped_empty_table_rows",
    "unrecoverable_table_rows",
    "match_items",
    "occurrences",
    "pruned_ungrouped_items",
    "exact_groups",
    "fingerprints",
    "candidate_pairs",
    "verified_pairs",
    "verified_edges",
    "similar_groups",
    "permanent_evidence_edges",
    "local_streams",
    "stream_chars",
    "selected_fingerprints",
    "fingerprint_streams_completed",
    "posting_keys_processed",
    "seed_pair_upper_bound",
    "context_seed_pair_upper_bound",
    "common_seed_keys",
    "common_seed_occurrences",
    "common_seed_extensions",
    "seed_pairs_emitted",
    "stream_pairs_processed",
    "chain_left_offsets_scanned",
    "chain_right_offsets_scanned",
    "chain_endpoint_candidates",
    "chains_completed",
    "alignment_candidates",
    "alignments_started",
    "alignments_completed",
    "alignment_cells",
    "max_alignment_cells",
    "current_alignment_cells",
    "current_alignment_left_chars",
    "current_alignment_right_chars",
    "accepted_regions",
    "dominated_regions",
    "overlapping_regions",
    "table_match_items",
    "table_occurrences",
    "table_pruned_ungrouped_items",
    "table_exact_groups",
    "table_fingerprints",
    "table_candidate_pairs",
    "table_verified_pairs",
    "table_verified_edges",
    "table_similar_groups",
    "table_permanent_evidence_edges",
    "prose_match_items",
    "prose_occurrences",
    "prose_pruned_ungrouped_items",
    "prose_exact_groups",
    "prose_verified_edges",
    "prose_similar_groups",
    "prose_permanent_evidence_edges",
    "prose_local_streams",
    "prose_stream_chars",
    "prose_selected_fingerprints",
    "prose_fingerprint_streams_completed",
    "prose_posting_keys_processed",
    "prose_seed_pair_upper_bound",
    "prose_context_seed_pair_upper_bound",
    "prose_common_seed_keys",
    "prose_common_seed_occurrences",
    "prose_common_seed_extensions",
    "prose_seed_pairs_emitted",
    "prose_stream_pairs_processed",
    "prose_chain_left_offsets_scanned",
    "prose_chain_right_offsets_scanned",
    "prose_chain_endpoint_candidates",
    "prose_chains_completed",
    "prose_alignment_candidates",
    "prose_alignments_started",
    "prose_alignments_completed",
    "prose_alignment_cells",
    "prose_max_alignment_cells",
    "prose_current_alignment_cells",
    "prose_current_alignment_left_chars",
    "prose_current_alignment_right_chars",
    "prose_accepted_regions",
    "prose_dominated_regions",
    "prose_overlapping_regions",
)
_SAFE_SIZE_NAMES = (
    "input_bytes",
    "input_codepoints",
    "edge_spool_peak_bytes",
    "result_bytes",
    "result_budget_bytes",
    "max_page_view_bytes",
    "default_view_bytes",
    "table_edge_spool_peak_bytes",
    "prose_edge_spool_peak_bytes",
)
_SAFE_STAGE_NAMES = (
    "created",
    "ingesting",
    "matching",
    "grouping",
    "validating",
    "completed",
)
_SAFE_COMPONENT_NAMES = (
    "exact_matching",
    "stream_building",
    "fingerprinting",
    "candidate_search",
    "seed_pairing",
    "seed_chaining",
    "alignment",
    "region_filtering",
    "table_exact_matching",
    "table_stream_building",
    "table_fingerprinting",
    "table_candidate_search",
    "table_seed_pairing",
    "table_seed_chaining",
    "table_alignment",
    "table_region_filtering",
    "prose_exact_matching",
    "prose_stream_building",
    "prose_fingerprinting",
    "prose_candidate_search",
    "prose_seed_pairing",
    "prose_seed_chaining",
    "prose_alignment",
    "prose_region_filtering",
    "table_matching",
    "prose_matching",
)
_SAFE_CONFIG_NAMES = (
    "hamming_threshold",
    "min_match_chars",
    "token_hash_cache_size",
    "max_candidate_pairs",
    "max_verified_edges",
    "kgram_chars",
    "window_hashes",
    "max_seed_gap_chars",
    "max_diagonal_drift_chars",
    "alignment_band_chars",
    "max_edit_ratio",
    "max_seed_pair_product_per_key",
    "max_seed_pairs",
    "max_alignment_candidates",
    "max_documents",
    "max_input_bytes",
    "max_input_codepoints",
    "max_blocks",
    "max_source_block_codepoints",
    "max_edge_spool_bytes",
    "max_result_bytes",
    "timeout_seconds",
)


class CatalogError(ValueError):
    """The results root or requested run violates the viewer boundary."""


@dataclass(frozen=True)
class RunRecord:
    run_id: str
    available: bool
    error: str | None
    case_id: str | None = None
    comparison_id: str | None = None
    algorithm_id: str | None = None
    preprocessing_profile: str | None = None
    prepared_bundle_id: str | None = None
    result_schema: int | None = None
    started_at: str | None = None
    document_count: int | None = None
    exact_group_count: int | None = None
    similar_group_count: int | None = None
    elapsed_seconds: float | None = None
    result_bytes: int | None = None
    git_commit: str | None = None
    git_dirty: bool | None = None
    run_date: str | None = None
    case_sequence: str | None = None
    version: int | None = None
    series: str | None = None
    repeat: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


class ResultCatalog:
    """Discover direct legacy runs plus allowlisted two-level modern runs."""

    def __init__(self, results_root: Path) -> None:
        if results_root.is_symlink() or not results_root.is_dir():
            raise CatalogError("results root does not exist or is a symlink")
        self.results_root = results_root.resolve(strict=True)

    def list_runs(self, *, page: int = 1, page_size: int = 50) -> dict[str, Any]:
        if page < 1 or not 1 <= page_size <= 100:
            raise CatalogError("invalid run page")
        records = self._all_records()
        records.sort(key=lambda item: (item.started_at or "", item.run_id), reverse=True)
        offset = (page - 1) * page_size
        items = records[offset : offset + page_size]
        return {
            "page": page,
            "page_size": page_size,
            "total": len(records),
            "has_more": offset + len(items) < len(records),
            "items": [item.as_dict() for item in items],
        }

    def resolve_run(self, run_id: str) -> Path:
        algorithm_id, run_name = _split_run_id(run_id)
        if algorithm_id is None:
            candidate = self.results_root / run_name
            expected_parent = self.results_root
        else:
            candidate = self.results_root / algorithm_id / run_name
            expected_parent = self.results_root / algorithm_id
        if candidate.is_symlink() or not candidate.is_dir():
            raise CatalogError("run does not exist")
        resolved = candidate.resolve(strict=True)
        if resolved.parent != expected_parent.resolve(strict=True):
            raise CatalogError("run escapes results root")
        record = self._inspect_run(candidate, run_id, algorithm_id)
        if record is None or not record.available:
            raise CatalogError(record.error if record is not None else "run is unavailable")
        return resolved

    def get_record(self, run_id: str) -> RunRecord:
        run_dir = self.resolve_run(run_id)
        algorithm_id, _ = _split_run_id(run_id)
        record = self._inspect_run(run_dir, run_id, algorithm_id)
        if record is None or not record.available:
            raise CatalogError("run is unavailable")
        return record

    def comparison_runs(self, run_id: str) -> list[dict[str, Any]]:
        """Return only verified siblings with identical anonymous input identity."""

        target = self.get_record(run_id)
        if target.comparison_id is None or target.case_id is None:
            return []
        target_digests = sorted(self.read_document_digests(run_id).values())
        target_preprocessing = (
            target.preprocessing_profile,
            target.prepared_bundle_id,
        )
        if not target_digests:
            return []
        siblings = []
        for record in self._all_records():
            if (
                record.available
                and record.comparison_id == target.comparison_id
                and record.case_id == target.case_id
                and (
                    record.preprocessing_profile,
                    record.prepared_bundle_id,
                )
                == target_preprocessing
                and sorted(self.read_document_digests(record.run_id).values())
                == target_digests
            ):
                siblings.append(record.as_dict())
        siblings.sort(key=lambda value: (value.get("algorithm_id") or "", value["run_id"]))
        return siblings

    def read_safe_manifest(self, run_id: str) -> dict[str, Any]:
        run_dir = self.resolve_run(run_id)
        manifest = self._read_manifest(run_dir / "manifest.json")
        schema = _optional_int(manifest.get("schema_version"))
        counts = _safe_mapping(manifest.get("counts"))
        sizes = _safe_mapping(manifest.get("sizes"))
        stage_seconds = _safe_mapping(manifest.get("stage_seconds"))
        component_seconds = _safe_mapping(manifest.get("component_seconds"))
        preprocessing = _safe_preprocessing(manifest.get("preprocessing"))
        git = _safe_mapping(manifest.get("git"))
        if schema == 2:
            algorithm = _safe_mapping(manifest.get("algorithm"))
            config_root = _safe_mapping(manifest.get("config"))
            algorithm_config = _safe_mapping(config_root.get("algorithm"))
            limits = _safe_mapping(config_root.get("limits"))
            safe_algorithm = {
                "id": _safe_algorithm_id(algorithm.get("id")),
                "version": _safe_algorithm_version(
                    algorithm.get("version"), algorithm.get("id")
                ),
                "result_schema": _optional_int(algorithm.get("result_schema")),
            }
            comparison_id = _safe_case_id(manifest.get("comparison_id"))
            if algorithm.get("id") == "hybrid-table-prose":
                safe_algorithm_config: dict[str, Any] = {
                    "table": _safe_numeric_config(
                        _safe_mapping(algorithm_config.get("table"))
                    ),
                    "prose": _safe_numeric_config(
                        _safe_mapping(algorithm_config.get("prose"))
                    ),
                }
            else:
                safe_algorithm_config = _safe_numeric_config(algorithm_config)
            safe_config = {
                "algorithm": safe_algorithm_config,
                "limits": _safe_numeric_config(limits),
            }
        else:
            legacy_algorithms = _safe_mapping(manifest.get("algorithms"))
            legacy_config = _safe_mapping(manifest.get("config"))
            safe_algorithm = {
                "id": "structured-simhash",
                "version": (
                    SIMHASH_VERSION
                    if legacy_algorithms.get("simhash") == SIMHASH_VERSION
                    else None
                ),
                "result_schema": _optional_int(legacy_algorithms.get("result_schema")),
            }
            comparison_id = None
            safe_config = {"algorithm": _safe_numeric_config(legacy_config), "limits": {}}
        return {
            "schema_version": schema,
            "case_id": _safe_case_id(manifest.get("case_id")),
            "comparison_id": comparison_id,
            "algorithm": safe_algorithm,
            "preprocessing": preprocessing,
            "status": "completed",
            "started_at": _safe_started_at(manifest.get("started_at")),
            "elapsed_seconds": _optional_number(manifest.get("elapsed_seconds")),
            "peak_rss_bytes": _optional_int(manifest.get("peak_rss_bytes")),
            "counts": {
                name: value for name in _SAFE_COUNT_NAMES
                if (value := _optional_int(counts.get(name))) is not None
            },
            "sizes": {
                name: value for name in _SAFE_SIZE_NAMES
                if (value := _optional_int(sizes.get(name))) is not None
            },
            "stage_seconds": _safe_named_numbers(
                stage_seconds, _SAFE_STAGE_NAMES
            ),
            "component_seconds": _safe_named_numbers(
                component_seconds, _SAFE_COMPONENT_NAMES
            ),
            "config": safe_config,
            "git": {
                "commit": _safe_git_commit(git.get("commit")),
                "dirty": git.get("dirty") if isinstance(git.get("dirty"), bool) else None,
            },
        }

    def read_document_digests(self, run_id: str) -> dict[str, str]:
        run_dir = self.resolve_run(run_id)
        manifest = self._read_manifest(run_dir / "manifest.json")
        documents = manifest.get("documents")
        if not isinstance(documents, list):
            return {}
        preprocessing = _safe_preprocessing(manifest.get("preprocessing"))
        digest_field = (
            "prepared_sha256"
            if preprocessing.get("profile_id") == "govdoc-v1"
            else "sha256"
        )
        result: dict[str, str] = {}
        for document in documents:
            if not isinstance(document, dict):
                return {}
            document_id = document.get("document_id")
            digest = document.get(digest_field)
            if (
                not isinstance(document_id, str)
                or _DOCUMENT_ID_RE.fullmatch(document_id) is None
                or not isinstance(digest, str)
                or _SHA256_RE.fullmatch(digest) is None
                or document_id in result
            ):
                return {}
            result[document_id] = digest
        return result

    def _all_records(self) -> list[RunRecord]:
        records: list[RunRecord] = []
        for child in self.results_root.iterdir():
            if child.name.startswith(".") or child.is_symlink() or not child.is_dir():
                continue
            if child.name in _ALGORITHM_DIRS:
                for run_dir in child.iterdir():
                    if run_dir.name.startswith(".") or run_dir.is_symlink() or not run_dir.is_dir():
                        continue
                    run_id = f"{child.name}:{run_dir.name}"
                    record = self._inspect_run(run_dir, run_id, child.name)
                    if record is not None:
                        records.append(record)
                continue
            record = self._inspect_run(child, child.name, None)
            if record is not None:
                records.append(record)
        return records

    def _inspect_run(
        self, run_dir: Path, run_id: str, parent_algorithm: str | None
    ) -> RunRecord | None:
        manifest_path = run_dir / "manifest.json"
        database_path = run_dir / "result.sqlite3"
        if not manifest_path.is_file():
            return None
        try:
            manifest = self._read_manifest(manifest_path)
        except (OSError, ValueError, json.JSONDecodeError):
            return RunRecord(run_id, False, "manifest 无法读取")
        if manifest.get("status") != "completed":
            return None
        schema = _optional_int(manifest.get("schema_version"))
        algorithm = _manifest_algorithm(manifest)
        comparison_id = (
            _safe_case_id(manifest.get("comparison_id")) if schema == 2 else None
        )
        safe = _record_fields(
            run_id,
            run_dir.name,
            manifest,
            algorithm,
            comparison_id,
        )
        if schema == 2 and (
            algorithm not in _ALGORITHM_DIRS or comparison_id is None
        ):
            return RunRecord(**safe, available=False, error="v2 manifest 身份无效")
        if schema == 2 and _safe_algorithm_version(
            _safe_mapping(manifest.get("algorithm")).get("version"), algorithm
        ) is None:
            return RunRecord(**safe, available=False, error="算法版本无效")
        if parent_algorithm is not None and algorithm != parent_algorithm:
            return RunRecord(**safe, available=False, error="目录与算法身份不一致")
        if parent_algorithm is None and schema == 2:
            return RunRecord(**safe, available=False, error="运行不在算法目录中")
        if database_path.is_symlink() or not database_path.is_file():
            return RunRecord(**safe, available=False, error="结果库不存在")
        try:
            connection = _open_read_only(database_path)
            try:
                version = int(connection.execute("PRAGMA user_version").fetchone()[0])
                if version not in SUPPORTED_SCHEMA_VERSIONS:
                    return RunRecord(**safe, available=False, error=f"不支持的结果 schema: {version}")
                if version == 5 and algorithm != "hybrid-table-prose":
                    return RunRecord(
                        **safe,
                        available=False,
                        error="不支持的结果 schema: 5",
                    )
                declared_schema = _optional_int(
                    _safe_mapping(manifest.get("algorithm")).get("result_schema")
                )
                if schema == 2 and declared_schema != version:
                    return RunRecord(**safe, available=False, error="manifest 与结果 schema 不一致")
                if version == 6:
                    preprocessing = _safe_preprocessing(manifest.get("preprocessing"))
                    if (
                        schema != 2
                        or preprocessing.get("profile_id") != "govdoc-v1"
                        or preprocessing.get("bundle_id") is None
                    ):
                        return RunRecord(
                            **safe,
                            available=False,
                            error="v6 preprocessing 身份无效",
                        )
                    database_preprocessing = connection.execute(
                        """SELECT bundle_id, profile_id
                           FROM preprocessing_run WHERE singleton = 1"""
                    ).fetchone()
                    if tuple(database_preprocessing or ()) != (
                        preprocessing["bundle_id"],
                        preprocessing["profile_id"],
                    ):
                        return RunRecord(
                            **safe,
                            available=False,
                            error="manifest 与 preprocessing 结果不一致",
                        )
                else:
                    expected_schema = 5 if algorithm == "hybrid-table-prose" else 4
                    if schema == 2 and version != expected_schema:
                        return RunRecord(
                            **safe,
                            available=False,
                            error="manifest 与结果 schema 不一致",
                        )
                document_count = int(connection.execute("SELECT COUNT(*) FROM documents").fetchone()[0])
                if version in {4, 5, 6}:
                    exact_count = int(connection.execute("SELECT COUNT(*) FROM match_groups WHERE category = 'exact'").fetchone()[0])
                    similar_count = int(connection.execute("SELECT COUNT(*) FROM match_groups WHERE category = 'similar'").fetchone()[0])
                else:
                    exact_count = int(connection.execute("SELECT COUNT(*) FROM exact_groups").fetchone()[0])
                    similar_count = int(connection.execute("SELECT COUNT(*) FROM similar_groups").fetchone()[0])
            finally:
                connection.close()
        except sqlite3.Error:
            return RunRecord(**safe, available=False, error="结果库无法读取")
        return RunRecord(
            **safe,
            available=True,
            error=None,
            result_schema=version,
            document_count=document_count,
            exact_group_count=exact_count,
            similar_group_count=similar_count,
        )

    @staticmethod
    def _read_manifest(path: Path) -> dict[str, Any]:
        if path.is_symlink() or path.stat().st_size > _MAX_MANIFEST_BYTES:
            raise ValueError("invalid manifest")
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError("manifest must be an object")
        return value


def _record_fields(
    run_id: str,
    run_name: str,
    manifest: dict[str, Any],
    algorithm_id: str | None,
    comparison_id: str | None,
) -> dict[str, Any]:
    git = _safe_mapping(manifest.get("git"))
    sizes = _safe_mapping(manifest.get("sizes"))
    case_id = _safe_case_id(manifest.get("case_id"))
    started_at = _safe_started_at(manifest.get("started_at"))
    preprocessing = _safe_preprocessing(manifest.get("preprocessing"))
    return {
        "run_id": run_id,
        "case_id": case_id,
        "comparison_id": comparison_id,
        "algorithm_id": algorithm_id,
        "preprocessing_profile": preprocessing.get("profile_id", "none"),
        "prepared_bundle_id": preprocessing.get("bundle_id"),
        "started_at": started_at,
        "elapsed_seconds": _optional_number(manifest.get("elapsed_seconds")),
        "result_bytes": _optional_int(sizes.get("result_bytes")),
        "git_commit": _safe_git_commit(git.get("commit")),
        "git_dirty": git.get("dirty") if isinstance(git.get("dirty"), bool) else None,
        **_run_coordinates(run_name, case_id, started_at),
    }


def _manifest_algorithm(manifest: dict[str, Any]) -> str | None:
    if _optional_int(manifest.get("schema_version")) == 2:
        return _safe_algorithm_id(_safe_mapping(manifest.get("algorithm")).get("id"))
    algorithms = _safe_mapping(manifest.get("algorithms"))
    return "structured-simhash" if "simhash" in algorithms or "mih" in algorithms else None


def _split_run_id(run_id: str) -> tuple[str | None, str]:
    parts = run_id.split(":")
    if len(parts) == 1 and _RUN_PART_RE.fullmatch(parts[0]) and not parts[0].startswith("."):
        return None, parts[0]
    if (
        len(parts) == 2
        and parts[0] in _ALGORITHM_DIRS
        and _RUN_PART_RE.fullmatch(parts[1])
        and not parts[1].startswith(".")
    ):
        return parts[0], parts[1]
    raise CatalogError("invalid run id")


def _safe_mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _safe_preprocessing(value: Any) -> dict[str, str | None]:
    mapping = _safe_mapping(value)
    profile_id = mapping.get("profile_id")
    bundle_id = mapping.get("bundle_id")
    return {
        "profile_id": profile_id if profile_id == "govdoc-v1" else "none",
        "bundle_id": (
            bundle_id
            if isinstance(bundle_id, str)
            and re.fullmatch(r"[0-9a-f]{64}", bundle_id) is not None
            else None
        ),
    }


def _safe_numeric_config(value: dict[str, Any]) -> dict[str, int | float]:
    result: dict[str, int | float] = {}
    for name in _SAFE_CONFIG_NAMES:
        raw = value.get(name)
        number = _optional_number(raw)
        if number is not None:
            result[name] = int(raw) if isinstance(raw, int) else number
    return result


def _safe_named_numbers(
    value: dict[str, Any], names: tuple[str, ...]
) -> dict[str, int | float]:
    result: dict[str, int | float] = {}
    for name in names:
        raw = value.get(name)
        number = _optional_number(raw)
        if number is not None:
            result[name] = int(raw) if isinstance(raw, int) else number
    return result


def _optional_number(value: Any) -> float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    converted = float(value)
    return converted if converted >= 0 and math.isfinite(converted) else None


def _optional_int(value: Any) -> int | None:
    return int(value) if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _safe_git_commit(value: Any) -> str | None:
    if not isinstance(value, str) or re.fullmatch(r"[0-9a-fA-F]{40}", value) is None:
        return None
    return value.lower()


def _safe_case_id(value: Any) -> str | None:
    if not isinstance(value, str) or _CASE_ID_RE.fullmatch(value) is None:
        return None
    return value


def _safe_started_at(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return None
    return value


def _safe_algorithm_id(value: Any) -> str | None:
    if not isinstance(value, str) or _ALGORITHM_ID_RE.fullmatch(value) is None:
        return None
    return value


def _safe_algorithm_version(value: Any, algorithm_id: Any) -> str | None:
    if not isinstance(algorithm_id, str) or not isinstance(value, str):
        return None
    return value if value in _ALGORITHM_VERSIONS.get(algorithm_id, ()) else None


def _run_coordinates(run_id: str, case_id: str | None, started_at: str | None) -> dict[str, Any]:
    match = _VERSIONED_RUN_RE.fullmatch(run_id) or _UNVERSIONED_RUN_RE.fullmatch(run_id)
    fallback_sequence = (
        case_id[:3]
        if case_id is not None and re.fullmatch(r"[0-9]{3}(?:-[0-9]+)?", case_id)
        else None
    )
    if match is None:
        return {
            "run_date": started_at[:10] if started_at is not None else None,
            "case_sequence": fallback_sequence,
            "version": None,
            "series": None,
            "repeat": None,
        }
    timestamp = match.group("timestamp")
    parsed_sequence = match.group("case_sequence")
    return {
        "run_date": f"{timestamp[:4]}-{timestamp[4:6]}-{timestamp[6:8]}",
        "case_sequence": parsed_sequence if fallback_sequence is None or parsed_sequence == fallback_sequence else fallback_sequence,
        "version": int(match.group("version")) if "version" in match.groupdict() and match.group("version") is not None else None,
        "series": match.group("series"),
        "repeat": int(match.group("repeat")),
    }


def _open_read_only(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)
    connection.row_factory = sqlite3.Row
    return connection
