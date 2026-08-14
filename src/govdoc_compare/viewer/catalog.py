"""Safely discover completed result directories without exposing input metadata."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
import math
from pathlib import Path
import re
import sqlite3
from typing import Any

from govdoc_compare.storage import SUPPORTED_SCHEMA_VERSIONS


_RUN_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,254}")
_CASE_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_ALGORITHM_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+:-]{0,127}")
_DOCUMENT_ID_RE = re.compile(r"d[0-9]{4}")
_SHA256_RE = re.compile(r"[0-9a-f]{64}")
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
    "empty_source_blocks",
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
    "canonical_texts",
    "exact_groups",
    "fingerprints",
    "candidate_pairs",
    "verified_pairs",
    "verified_edges",
    "similar_groups",
    "permanent_evidence_edges",
)
_SAFE_SIZE_NAMES = (
    "input_bytes",
    "input_codepoints",
    "edge_spool_peak_bytes",
    "result_bytes",
    "result_budget_bytes",
    "max_page_view_bytes",
    "default_view_bytes",
)


class CatalogError(ValueError):
    """The results root or requested run violates the viewer boundary."""


@dataclass(frozen=True)
class RunRecord:
    """Safe metadata for one discovered run."""

    run_id: str
    available: bool
    error: str | None
    case_id: str | None = None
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
        return {
            "run_id": self.run_id,
            "available": self.available,
            "error": self.error,
            "case_id": self.case_id,
            "started_at": self.started_at,
            "document_count": self.document_count,
            "exact_group_count": self.exact_group_count,
            "similar_group_count": self.similar_group_count,
            "elapsed_seconds": self.elapsed_seconds,
            "result_bytes": self.result_bytes,
            "git_commit": self.git_commit,
            "git_dirty": self.git_dirty,
            "run_date": self.run_date,
            "case_sequence": self.case_sequence,
            "version": self.version,
            "series": self.series,
            "repeat": self.repeat,
        }


class ResultCatalog:
    """Discover and resolve direct children of one explicit results root."""

    def __init__(self, results_root: Path) -> None:
        if results_root.is_symlink():
            raise CatalogError("results root must not be a symlink")
        if not results_root.is_dir():
            raise CatalogError("results root does not exist")
        self.results_root = results_root.resolve(strict=True)

    def list_runs(self, *, page: int = 1, page_size: int = 50) -> dict[str, Any]:
        if page < 1 or not 1 <= page_size <= 100:
            raise CatalogError("invalid run page")
        records = [
            record
            for child in self.results_root.iterdir()
            if (record := self._inspect_child(child)) is not None
        ]
        records.sort(
            key=lambda item: (item.started_at or "", item.run_id), reverse=True
        )
        total = len(records)
        offset = (page - 1) * page_size
        items = records[offset : offset + page_size]
        return {
            "page": page,
            "page_size": page_size,
            "total": total,
            "has_more": offset + len(items) < total,
            "items": [item.as_dict() for item in items],
        }

    def resolve_run(self, run_id: str) -> Path:
        if _RUN_ID_RE.fullmatch(run_id) is None or run_id.startswith("."):
            raise CatalogError("invalid run id")
        candidate = self.results_root / run_id
        if candidate.is_symlink() or not candidate.is_dir():
            raise CatalogError("run does not exist")
        resolved = candidate.resolve(strict=True)
        if resolved.parent != self.results_root:
            raise CatalogError("run escapes results root")
        record = self._inspect_child(candidate)
        if record is None or not record.available:
            raise CatalogError(
                record.error if record is not None else "run is unavailable"
            )
        return resolved

    def get_record(self, run_id: str) -> RunRecord:
        run_dir = self.resolve_run(run_id)
        record = self._inspect_child(run_dir)
        if record is None or not record.available:
            raise CatalogError("run is unavailable")
        return record

    def read_safe_manifest(self, run_id: str) -> dict[str, Any]:
        run_dir = self.resolve_run(run_id)
        manifest = self._read_manifest(run_dir / "manifest.json")
        counts = _safe_mapping(manifest.get("counts"))
        sizes = _safe_mapping(manifest.get("sizes"))
        config = _safe_mapping(manifest.get("config"))
        algorithms = _safe_mapping(manifest.get("algorithms"))
        git = _safe_mapping(manifest.get("git"))
        return {
            "case_id": _safe_case_id(manifest.get("case_id")),
            "status": "completed",
            "started_at": _safe_started_at(manifest.get("started_at")),
            "elapsed_seconds": _optional_number(manifest.get("elapsed_seconds")),
            "peak_rss_bytes": _optional_int(manifest.get("peak_rss_bytes")),
            "counts": {
                name: value
                for name in _SAFE_COUNT_NAMES
                if (value := _optional_int(counts.get(name))) is not None
            },
            "sizes": {
                name: value
                for name in _SAFE_SIZE_NAMES
                if (value := _optional_int(sizes.get(name))) is not None
            },
            "config": {
                name: value
                for name in (
                    "hamming_threshold",
                    "min_match_chars",
                    "min_similar_chars",
                )
                if (value := _optional_int(config.get(name))) is not None
            },
            "algorithms": {
                name: value
                for name in (
                    "text_parser",
                    "normalizer",
                    "simhash",
                    "mih",
                    "grouping",
                    "result_schema",
                )
                if (
                    value := (
                        _optional_int(algorithms.get(name))
                        if name == "result_schema"
                        else _safe_algorithm_id(algorithms.get(name))
                    )
                )
                is not None
            },
            "git": {
                "commit": _safe_git_commit(git.get("commit")),
                "dirty": git.get("dirty")
                if isinstance(git.get("dirty"), bool)
                else None,
            },
        }

    def read_document_digests(self, run_id: str) -> dict[str, str]:
        """Return sensitive document keys for in-process label matching only."""

        run_dir = self.resolve_run(run_id)
        manifest = self._read_manifest(run_dir / "manifest.json")
        documents = manifest.get("documents")
        if not isinstance(documents, list):
            return {}
        result: dict[str, str] = {}
        for document in documents:
            if not isinstance(document, dict):
                return {}
            document_id = document.get("document_id")
            digest = document.get("sha256")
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

    def _inspect_child(self, child: Path) -> RunRecord | None:
        if child.name.startswith(".") or child.is_symlink() or not child.is_dir():
            return None
        manifest_path = child / "manifest.json"
        database_path = child / "result.sqlite3"
        if not manifest_path.is_file():
            return None
        try:
            manifest = self._read_manifest(manifest_path)
        except (OSError, ValueError, json.JSONDecodeError):
            return RunRecord(child.name, False, "manifest 无法读取")
        if manifest.get("status") != "completed":
            return None
        safe = _record_fields(child.name, manifest)
        if database_path.is_symlink() or not database_path.is_file():
            return RunRecord(**safe, available=False, error="结果库不存在")
        try:
            connection = _open_read_only(database_path)
            try:
                version = int(connection.execute("PRAGMA user_version").fetchone()[0])
                if version not in SUPPORTED_SCHEMA_VERSIONS:
                    return RunRecord(
                        **safe,
                        available=False,
                        error=f"不支持的结果 schema: {version}",
                    )
                counts = {
                    table: int(
                        connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[
                            0
                        ]
                    )
                    for table in ("documents", "exact_groups", "similar_groups")
                }
            finally:
                connection.close()
        except sqlite3.Error:
            return RunRecord(**safe, available=False, error="结果库无法读取")
        return RunRecord(
            **safe,
            available=True,
            error=None,
            document_count=counts["documents"],
            exact_group_count=counts["exact_groups"],
            similar_group_count=counts["similar_groups"],
        )

    @staticmethod
    def _read_manifest(path: Path) -> dict[str, Any]:
        if path.is_symlink() or path.stat().st_size > _MAX_MANIFEST_BYTES:
            raise ValueError("invalid manifest")
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError("manifest must be an object")
        return value


def _record_fields(run_id: str, manifest: dict[str, Any]) -> dict[str, Any]:
    git = _safe_mapping(manifest.get("git"))
    sizes = _safe_mapping(manifest.get("sizes"))
    case_id = _safe_case_id(manifest.get("case_id"))
    started_at = _safe_started_at(manifest.get("started_at"))
    return {
        "run_id": run_id,
        "case_id": case_id,
        "started_at": started_at,
        "elapsed_seconds": _optional_number(manifest.get("elapsed_seconds")),
        "result_bytes": _optional_int(sizes.get("result_bytes")),
        "git_commit": _safe_git_commit(git.get("commit")),
        "git_dirty": git.get("dirty") if isinstance(git.get("dirty"), bool) else None,
        **_run_coordinates(run_id, case_id, started_at),
    }


def _safe_mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _optional_string(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _optional_number(value: Any) -> float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    converted = float(value)
    return converted if converted >= 0 and math.isfinite(converted) else None


def _optional_int(value: Any) -> int | None:
    return (
        int(value)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0
        else None
    )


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


def _run_coordinates(
    run_id: str,
    case_id: str | None,
    started_at: str | None,
) -> dict[str, Any]:
    match = _VERSIONED_RUN_RE.fullmatch(run_id)
    if match is None:
        match = _UNVERSIONED_RUN_RE.fullmatch(run_id)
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
        "case_sequence": (
            parsed_sequence
            if fallback_sequence is None or parsed_sequence == fallback_sequence
            else fallback_sequence
        ),
        "version": (
            int(match.group("version"))
            if "version" in match.groupdict() and match.group("version") is not None
            else None
        ),
        "series": match.group("series"),
        "repeat": int(match.group("repeat")),
    }


def _open_read_only(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)
    connection.row_factory = sqlite3.Row
    return connection
