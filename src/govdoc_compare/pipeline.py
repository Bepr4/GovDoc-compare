"""Approved comparison pipelines with atomic publication."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
import ctypes
from dataclasses import dataclass
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
from typing import Any

from govdoc_compare.candidate import find_verified_edges
from govdoc_compare.config import (
    ALIGNMENT_VERSION,
    EDGE_BATCH_SIZE,
    GROUPING_VERSION,
    HYBRID_TABLE_PROSE_VERSION,
    LOCAL_REUSE_VERSION,
    LOCAL_GROUPING_VERSION,
    LOCAL_TEXT_STREAM_VERSION,
    MIH_VERSION,
    NORMALIZER_VERSION,
    SIMHASH_VERSION,
    STRUCTURED_SIMHASH_VERSION,
    TEXT_PARSER_VERSION,
    WINNOWING_VERSION,
    AlgorithmConfig,
    HybridTableProseConfig,
    LocalReuseConfig,
    RunLimits,
    StructuredSimHashConfig,
    PreprocessingProfile,
)
from govdoc_compare.edge_spool import EdgeSpool
from govdoc_compare.errors import (
    BudgetExceededError,
    CompareError,
    InvalidInputError,
    ResultInvariantError,
    UnsupportedStudyScaleError,
)
from govdoc_compare.exact import build_exact_groups
from govdoc_compare.grouping import build_star_groups, representative_edges
from govdoc_compare.local_reuse import find_reuse_regions, reverse_alignment_ops
from govdoc_compare.local_stream import LocalStream, build_local_streams
from govdoc_compare.models import (
    CanonicalRecord,
    EvidenceEdge,
    EvidenceRecord,
    InputDocument,
    RunSummary,
    StructuredParseResult,
)
from govdoc_compare.simhash import TokenHashCache, compute_simhash
from govdoc_compare.storage import (
    HYBRID_SCHEMA_VERSION,
    PREPROCESSING_SCHEMA_VERSION,
    VIEW_PREVIEW_CHARS,
    ResultReader,
    ResultStorage,
    SCHEMA_VERSION,
    alignment_record,
)
from govdoc_compare.preprocessing.bundle import PreparedBundle, load_prepared_bundle
from govdoc_compare.structured_text import parse_structured_blocks
from govdoc_compare.telemetry import Telemetry
from govdoc_compare.validation import (
    validate_hybrid_table_prose,
    validate_local_reuse,
    validate_structured_simhash,
)


_DOCUMENT_ID_RE = re.compile(r"d[0-9]{4}")
_SAFE_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_ALGORITHMS = {"structured-simhash", "local-reuse", "hybrid-table-prose"}
_MAX_PEAK_RSS_BYTES = 4 * 1024**3
_MAX_DEFAULT_VIEW_BYTES = 2 * 1024**2
_MAX_PAGE_VIEW_BYTES = 1024**2


@dataclass(frozen=True)
class _PreparedPaths:
    repository_root: Path
    results_root: Path
    temporary_root: Path
    output_dir: Path


@dataclass(frozen=True)
class _PreparedDocument:
    document_id: str
    source: str
    parsed: StructuredParseResult
    source_block_ids: dict[int, str]


@dataclass(frozen=True)
class _IngestResult:
    documents: tuple[_PreparedDocument, ...]
    manifest_documents: list[dict[str, Any]]
    total_input_bytes: int


@dataclass(frozen=True)
class _BranchTelemetry:
    """Prefix hybrid branch diagnostics while sharing one deadline."""

    parent: Telemetry
    prefix: str

    def set_count(self, name: str, value: int) -> None:
        self.parent.set_count(f"{self.prefix}_{name}", value)

    def component(self, name: str):
        return self.parent.component(f"{self.prefix}_{name}")

    def check_deadline(self) -> None:
        self.parent.check_deadline()

    def enter(self, stage: str) -> None:
        if stage != "grouping":
            raise ResultInvariantError("hybrid branch requested an invalid stage")


def run_compare(
    documents: Sequence[InputDocument] | None,
    output_dir: Path,
    *,
    case_id: str,
    comparison_id: str,
    limits: RunLimits,
    algorithm: AlgorithmConfig,
    preprocessing_profile: PreprocessingProfile,
    prepared_bundle: PreparedBundle | None = None,
) -> RunSummary:
    """Run exactly one explicitly selected algorithm and publish atomically."""

    try:
        algorithm.validate()
        limits.validate()
    except ValueError as exc:
        raise InvalidInputError(str(exc)) from exc
    if _SAFE_ID_RE.fullmatch(case_id) is None:
        raise InvalidInputError("case_id is invalid")
    if _SAFE_ID_RE.fullmatch(comparison_id) is None:
        raise InvalidInputError("comparison_id is invalid")
    if algorithm.algorithm_id not in _ALGORITHMS:
        raise InvalidInputError("algorithm_id is invalid")
    selected_documents: Sequence[InputDocument]
    validated_bundle: PreparedBundle | None = None
    if preprocessing_profile == "none":
        if documents is None or prepared_bundle is not None:
            raise InvalidInputError("none preprocessing requires raw inputs only")
        selected_documents = documents
    elif preprocessing_profile == "govdoc-v1":
        if documents is not None or prepared_bundle is None:
            raise InvalidInputError("govdoc-v1 preprocessing requires one bundle only")
        if prepared_bundle.case_id != case_id:
            raise InvalidInputError("prepared bundle case_id does not match the run")
        validated_bundle = load_prepared_bundle(
            case_id=case_id,
            bundle_id=prepared_bundle.bundle_id,
            repository_root=_repository_root(),
        )
        selected_documents = validated_bundle.input_documents()
    else:
        raise InvalidInputError("preprocessing_profile is invalid")

    config = algorithm
    paths = _prepare_paths(output_dir, config.algorithm_id)
    telemetry = Telemetry(
        case_id=case_id,
        comparison_id=comparison_id,
        algorithm_config=config,
        run_limits=limits,
    )
    staging: Path | None = None
    temporary_run: Path | None = None
    storage: ResultStorage | None = None
    spool: EdgeSpool | None = None
    document_manifest: list[dict[str, Any]] = []
    cache_info: dict[str, int] = {}
    try:
        staging = Path(
            tempfile.mkdtemp(
                prefix=f".{paths.output_dir.name}.staging-",
                dir=paths.output_dir.parent,
            )
        )
        _validate_created_directory(staging, paths.results_root)
        temporary_run = Path(
            tempfile.mkdtemp(prefix="compare-", dir=paths.temporary_root)
        )
        result_path = staging / "result.sqlite3"
        if validated_bundle is not None:
            result_schema = PREPROCESSING_SCHEMA_VERSION
        else:
            result_schema = (
                HYBRID_SCHEMA_VERSION
                if isinstance(config, HybridTableProseConfig)
                else SCHEMA_VERSION
            )
        storage = ResultStorage(result_path, schema_version=result_schema)

        telemetry.enter("ingesting")
        ingest = _ingest_documents(
            selected_documents, config, limits, storage, telemetry, paths
        )
        if validated_bundle is not None:
            storage.insert_preprocessing_bundle(validated_bundle)
            document_manifest = _prepared_document_manifest(
                ingest.manifest_documents, validated_bundle
            )
        else:
            document_manifest = ingest.manifest_documents
        storage.commit()

        telemetry.enter("matching")
        if isinstance(config, StructuredSimHashConfig):
            spool, cache_info = _run_structured_simhash(
                ingest.documents,
                config,
                limits,
                storage,
                telemetry,
                temporary_run,
            )
        elif isinstance(config, LocalReuseConfig):
            spool = _run_local_reuse(
                ingest.documents,
                config,
                limits,
                storage,
                telemetry,
                temporary_run,
            )
        elif isinstance(config, HybridTableProseConfig):
            table_telemetry = _BranchTelemetry(telemetry, "table")
            prose_telemetry = _BranchTelemetry(telemetry, "prose")
            with telemetry.component("table_matching"):
                spool, cache_info = _run_structured_simhash(
                    ingest.documents,
                    config.table,
                    limits,
                    storage,
                    table_telemetry,
                    temporary_run,
                    unit_kind="table_row",
                    group_prefix="table-",
                    spool_name="table_edge_spool.sqlite3",
                )
            telemetry.set_size("table_edge_spool_peak_bytes", spool.peak_bytes)
            table_spool_peak = spool.peak_bytes
            spool.close()
            spool = None
            (temporary_run / "table_edge_spool.sqlite3").unlink()
            prose_started = time.monotonic()
            try:
                spool = _run_local_reuse(
                    ingest.documents,
                    config.prose,
                    limits,
                    storage,
                    prose_telemetry,
                    temporary_run,
                    group_prefix="prose-",
                    spool_name="prose_edge_spool.sqlite3",
                )
            finally:
                telemetry.add_component_seconds(
                    "prose_matching", time.monotonic() - prose_started
                )
            telemetry.set_size("prose_edge_spool_peak_bytes", spool.peak_bytes)
            telemetry.set_size(
                "edge_spool_peak_bytes", max(table_spool_peak, spool.peak_bytes)
            )
            telemetry.enter("grouping")
        else:
            raise InvalidInputError("unsupported algorithm configuration")
        if isinstance(config, HybridTableProseConfig):
            _set_hybrid_ungrouped_counts(storage, telemetry)
        pruned_items = storage.prune_ungrouped_items()
        telemetry.set_count("pruned_ungrouped_items", pruned_items)
        telemetry.set_count(
            "match_items",
            int(storage.connection.execute("SELECT COUNT(*) FROM match_items").fetchone()[0]),
        )
        telemetry.set_count(
            "occurrences",
            int(storage.connection.execute("SELECT COUNT(*) FROM occurrences").fetchone()[0]),
        )
        if isinstance(config, HybridTableProseConfig):
            _set_hybrid_final_counts(storage, telemetry)
        storage.commit()

        # Each algorithm enters the common grouping stage immediately before its
        # metric-owned star partition. Pruning and persistence finish that stage.
        telemetry.check_deadline()
        storage.commit()
        if spool is not None:
            if not isinstance(config, HybridTableProseConfig):
                telemetry.set_size("edge_spool_peak_bytes", spool.peak_bytes)
            spool.close()
            spool = None
        shutil.rmtree(temporary_run)

        telemetry.enter("validating")
        storage.validate_common()
        if isinstance(config, StructuredSimHashConfig):
            validate_structured_simhash(
                storage.connection,
                expected_threshold=config.hamming_threshold,
            )
        elif isinstance(config, LocalReuseConfig):
            validate_local_reuse(
                storage.connection,
                expected_threshold=config.max_edit_ratio,
            )
        else:
            validate_hybrid_table_prose(
                storage.connection,
                expected_hamming_threshold=config.table.hamming_threshold,
                expected_edit_threshold=config.prose.max_edit_ratio,
            )
        storage.compact_and_close()
        storage = None

        result_bytes = result_path.stat().st_size
        budget_input_bytes = (
            sum(item.original_byte_size for item in validated_bundle.documents)
            if validated_bundle is not None
            else ingest.total_input_bytes
        )
        result_budget = _result_byte_budget(budget_input_bytes, limits.max_result_bytes)
        telemetry.set_size("result_bytes", result_bytes)
        if result_budget is not None:
            telemetry.set_size("result_budget_bytes", result_budget)
            if result_bytes > result_budget:
                raise BudgetExceededError("result byte budget exceeded")
        page_bytes, default_bytes = _measure_views(
            result_path, schema_version=result_schema
        )
        telemetry.set_size("max_page_view_bytes", page_bytes)
        telemetry.set_size("default_view_bytes", default_bytes)
        if page_bytes > _MAX_PAGE_VIEW_BYTES:
            raise BudgetExceededError("page view byte budget exceeded")
        if default_bytes > _MAX_DEFAULT_VIEW_BYTES:
            raise BudgetExceededError("default view byte budget exceeded")
        _check_peak_memory()

        telemetry.finish()
        algorithms = _algorithm_manifest(
            config, paths.repository_root, result_schema=result_schema
        )
        manifest = telemetry.manifest(
            repository_root=paths.repository_root,
            documents=document_manifest,
            algorithms=algorithms,
            cache=cache_info,
            status="completed",
        )
        if validated_bundle is not None:
            manifest["preprocessing"] = _preprocessing_manifest(validated_bundle)
        _write_json(staging / "manifest.json", manifest)
        _write_json(
            staging / "summary.json",
            {
                "schema_version": 2,
                "case_id": case_id,
                "comparison_id": comparison_id,
                "algorithm_id": config.algorithm_id,
                "status": "completed",
                "document_count": len(document_manifest),
                "input_size_bucket": _size_bucket(ingest.total_input_bytes),
                "counts": telemetry.counts,
                "stage_seconds": telemetry.stage_seconds,
                "component_seconds": telemetry.component_seconds,
                "elapsed_seconds": telemetry.elapsed(),
                "peak_rss_bytes": manifest["peak_rss_bytes"],
                "sizes": telemetry.sizes,
                **(
                    {
                        "preprocessing_profile": validated_bundle.profile_id,
                        "prepared_bundle_id": validated_bundle.bundle_id,
                    }
                    if validated_bundle is not None
                    else {"preprocessing_profile": "none"}
                ),
            },
        )
        if paths.output_dir.exists() or paths.output_dir.is_symlink():
            raise InvalidInputError("output target appeared during the run")
        _atomic_publish_directory(staging, paths.output_dir)
        return RunSummary(
            case_id=case_id,
            output_dir=paths.output_dir,
            status="completed",
            counts=dict(telemetry.counts),
        )
    except BaseException as exc:
        failure_diagnostics = telemetry.failure_snapshot()
        if spool is not None:
            spool.close()
        if storage is not None:
            storage.close()
        if temporary_run is not None and temporary_run.exists():
            shutil.rmtree(temporary_run)
        if staging is not None and staging.exists():
            shutil.rmtree(staging)
        public_error = (
            exc
            if isinstance(exc, CompareError)
            else CompareError("algorithm or storage error")
        )
        _publish_failure(
            paths.output_dir,
            case_id,
            comparison_id,
            config.algorithm_id,
            telemetry.stage,
            public_error,
            failure_diagnostics,
        )
        if not isinstance(exc, Exception):
            raise
        if public_error is exc:
            raise
        raise public_error from exc


def _run_structured_simhash(
    documents: Sequence[_PreparedDocument],
    config: StructuredSimHashConfig,
    limits: RunLimits,
    storage: ResultStorage,
    telemetry: Telemetry | _BranchTelemetry,
    temporary_run: Path,
    *,
    unit_kind: str | None = None,
    group_prefix: str = "",
    spool_name: str = "edge_spool.sqlite3",
) -> tuple[EdgeSpool, dict[str, int]]:
    occurrences: dict[int, list[tuple[int, str]]] = defaultdict(list)
    texts: dict[int, str] = {}
    document_ids: dict[int, set[str]] = defaultdict(set)
    hashes: dict[int, str] = {}
    for document in documents:
        for unit in document.parsed.match_units:
            if unit_kind is not None and unit.unit_kind != unit_kind:
                continue
            if len(unit.canonical_text) < config.min_match_chars:
                continue
            item_id = storage.insert_match_item(
                item_kind="structured_unit",
                display_text=unit.display_text,
                canonical_text=unit.canonical_text,
            )
            source_block_id = document.source_block_ids[unit.source_block_index]
            occurrence_id = storage.insert_item_occurrence(
                item_id=item_id,
                document_id=document.document_id,
                occurrence_index=unit.block_index,
                block_id=f"{document.document_id}-m{unit.block_index:05d}",
                block_index=unit.block_index,
                source_block_id=source_block_id,
                source_unit_index=unit.source_unit_index,
                unit_kind=unit.unit_kind,
                source_spans=[(source_block_id, span) for span in unit.source_spans],
            )
            occurrences[item_id].append((occurrence_id, document.document_id))
            texts[item_id] = unit.canonical_text
            document_ids[item_id].add(document.document_id)
            hashes[item_id] = _text_hash(unit.canonical_text)

    exact_groups = build_exact_groups(occurrences)
    exact_item_ids: set[int] = set()
    for index, group in enumerate(exact_groups, start=1):
        item_id = group.canonical_string_id
        storage.insert_group(
            group_id=f"{group_prefix}exact-{index:06d}",
            category="exact",
            representative_item_id=item_id,
            member_item_ids=(item_id,),
        )
        exact_item_ids.add(item_id)
    telemetry.set_count("exact_groups", len(exact_groups))

    cache = TokenHashCache(config.token_hash_cache_size)
    records: list[CanonicalRecord] = []
    for item_id in sorted(texts):
        if item_id in exact_item_ids:
            continue
        if len(document_ids[item_id]) != 1:
            raise ResultInvariantError("non-exact item spans multiple documents")
        records.append(
            CanonicalRecord(
                string_id=item_id,
                text=texts[item_id],
                document_id=next(iter(document_ids[item_id])),
                fingerprint=compute_simhash(texts[item_id], cache),
            )
        )
        telemetry.check_deadline()
    telemetry.set_count("fingerprints", len(records))

    spool = EdgeSpool(
        temporary_run / spool_name,
        max_bytes=limits.max_edge_spool_bytes,
        batch_size=EDGE_BATCH_SIZE,
        check_deadline=telemetry.check_deadline,
    )
    candidate_stats = find_verified_edges(
        records,
        hamming_threshold=config.hamming_threshold,
        max_candidate_pairs=config.max_candidate_pairs,
        max_verified_edges=config.max_verified_edges,
        on_edge=spool.add,
        check_deadline=telemetry.check_deadline,
    )
    spool.flush()
    telemetry.set_count("candidate_pairs", candidate_stats.candidate_pairs)
    telemetry.set_count("verified_pairs", candidate_stats.verified_pairs)
    telemetry.set_count("verified_edges", candidate_stats.verified_edges)
    telemetry.enter("grouping")
    priorities = {
        record.string_id: (-len(record.text), hashes[record.string_id], record.string_id)
        for record in records
    }
    groups = build_star_groups(spool, priorities)
    permanent_edges = 0
    for index, group in enumerate(groups, start=1):
        edges = representative_edges(spool, group)
        records_for_group = tuple(
            EvidenceRecord(
                left_item_id=edge.left_string_id,
                right_item_id=edge.right_string_id,
                verifier="simhash-v1",
                primary_metric="simhash_hamming",
                primary_value=float(edge.distance),
                threshold=float(config.hamming_threshold),
                score_direction="lower",
            )
            for edge in edges
        )
        storage.insert_group(
            group_id=f"{group_prefix}similar-{index:06d}",
            category="similar",
            representative_item_id=group.representative_string_id,
            member_item_ids=group.member_string_ids,
            evidence=records_for_group,
        )
        permanent_edges += len(edges)
    telemetry.set_count("similar_groups", len(groups))
    telemetry.set_count("permanent_evidence_edges", permanent_edges)
    return spool, cache.info()


def _run_local_reuse(
    documents: Sequence[_PreparedDocument],
    config: LocalReuseConfig,
    limits: RunLimits,
    storage: ResultStorage,
    telemetry: Telemetry | _BranchTelemetry,
    temporary_run: Path,
    *,
    group_prefix: str = "",
    spool_name: str = "edge_spool.sqlite3",
) -> EdgeSpool:
    streams: list[LocalStream] = []
    block_indexes: dict[str, int] = {}
    stream_chars = 0
    with telemetry.component("stream_building"):
        for document in documents:
            for index, source_block_id in document.source_block_ids.items():
                block_indexes[source_block_id] = index
            document_streams = build_local_streams(
                document.document_id,
                document.source,
                document.parsed,
                document.source_block_ids,
                stream_scope=config.stream_scope,
                check_deadline=telemetry.check_deadline,
            )
            streams.extend(document_streams)
            stream_chars += sum(len(stream.text) for stream in document_streams)
            telemetry.set_count("local_streams", len(streams))
            telemetry.set_count("stream_chars", stream_chars)
            telemetry.check_deadline()
    regions, stats = find_reuse_regions(
        streams,
        config,
        check_deadline=telemetry.check_deadline,
        report_progress=telemetry.set_count,
        component_timer=telemetry.component,
    )
    for name, value in stats.__dict__.items():
        telemetry.set_count(name, int(value))

    item_texts: dict[int, str] = {}
    item_documents: dict[int, set[str]] = defaultdict(set)
    item_origins: dict[int, set[tuple[str, int]]] = defaultdict(set)
    occurrence_keys: set[tuple[int, str, str, int, int]] = set()
    occurrence_indexes: dict[str, int] = defaultdict(int)
    evidence_by_pair: dict[tuple[int, int], EvidenceRecord] = {}
    for region in regions:
        left_stream = streams[region.left_stream]
        right_stream = streams[region.right_stream]
        left_item = storage.insert_match_item(
            item_kind="aligned_region",
            display_text=region.left_text,
            canonical_text=region.left_text,
        )
        right_item = storage.insert_match_item(
            item_kind="aligned_region",
            display_text=region.right_text,
            canonical_text=region.right_text,
        )
        item_texts[left_item] = region.left_text
        item_texts[right_item] = region.right_text
        for item_id, stream, start, end in (
            (left_item, left_stream, region.left_start, region.left_end),
            (right_item, right_stream, region.right_start, region.right_end),
        ):
            key = (item_id, stream.document_id, stream.stream_id, start, end)
            if key in occurrence_keys:
                continue
            occurrence_keys.add(key)
            spans = stream.source_spans(start, end)
            first_block_id = spans[0][0]
            occurrence_index = occurrence_indexes[stream.document_id]
            occurrence_indexes[stream.document_id] += 1
            storage.insert_item_occurrence(
                item_id=item_id,
                document_id=stream.document_id,
                occurrence_index=occurrence_index,
                unit_kind="aligned_region",
                source_spans=spans,
                block_index=block_indexes[first_block_id],
                source_block_id=first_block_id,
            )
            item_documents[item_id].add(stream.document_id)
            item_origins[item_id].add((stream.document_id, spans[0][1].start))

        if left_item == right_item:
            continue
        pair = tuple(sorted((left_item, right_item)))
        ops = region.ops if pair[0] == left_item else reverse_alignment_ops(region.ops)
        record = alignment_record(
            left_item_id=pair[0],
            right_item_id=pair[1],
            edit_ratio=region.edit_ratio,
            threshold=config.max_edit_ratio,
            edit_count=region.edit_count,
            aligned_chars=max(len(region.left_text), len(region.right_text)),
            ops=ops,
        )
        previous = evidence_by_pair.get(pair)
        if previous is None or (
            record.primary_value,
            -max(len(region.left_text), len(region.right_text)),
        ) < (
            previous.primary_value,
            -int(dict(previous.metrics).get("aligned_chars", 0)),
        ):
            evidence_by_pair[pair] = record

    exact_items = {
        item_id for item_id, values in item_documents.items() if len(values) >= 2
    }
    telemetry.enter("grouping")
    for index, item_id in enumerate(sorted(exact_items), start=1):
        storage.insert_group(
            group_id=f"{group_prefix}exact-{index:06d}",
            category="exact",
            representative_item_id=item_id,
            member_item_ids=(item_id,),
        )

    eligible_evidence = {
        pair: record
        for pair, record in evidence_by_pair.items()
        if pair[0] not in exact_items and pair[1] not in exact_items
    }
    spool = EdgeSpool(
        temporary_run / spool_name,
        max_bytes=limits.max_edge_spool_bytes,
        batch_size=EDGE_BATCH_SIZE,
        check_deadline=telemetry.check_deadline,
    )
    for pair, record in sorted(eligible_evidence.items()):
        edit_count = int(dict(record.metrics)["edit_count"])
        spool.add(EvidenceEdge(pair[0], pair[1], edit_count))
    spool.flush()
    priorities = {
        item_id: (
            -len(text),
            _text_hash(text),
            *min(item_origins[item_id]),
            item_id,
        )
        for item_id, text in item_texts.items()
        if item_id not in exact_items
    }
    groups = build_star_groups(spool, priorities)
    permanent_edges = 0
    for index, group in enumerate(groups, start=1):
        records = []
        for edge in representative_edges(spool, group):
            records.append(eligible_evidence[(edge.left_string_id, edge.right_string_id)])
        storage.insert_group(
            group_id=f"{group_prefix}similar-{index:06d}",
            category="similar",
            representative_item_id=group.representative_string_id,
            member_item_ids=group.member_string_ids,
            evidence=records,
        )
        permanent_edges += len(records)
    telemetry.set_count("exact_groups", len(exact_items))
    telemetry.set_count("similar_groups", len(groups))
    telemetry.set_count("verified_edges", len(eligible_evidence))
    telemetry.set_count("permanent_evidence_edges", permanent_edges)
    return spool


def _set_hybrid_ungrouped_counts(
    storage: ResultStorage, telemetry: Telemetry
) -> None:
    for prefix, item_kind in (
        ("table", "structured_unit"),
        ("prose", "aligned_region"),
    ):
        count = int(
            storage.connection.execute(
                """SELECT COUNT(*) FROM match_items i
                WHERE i.item_kind = ? AND NOT EXISTS (
                    SELECT 1 FROM group_members m WHERE m.item_id = i.item_id
                )""",
                (item_kind,),
            ).fetchone()[0]
        )
        telemetry.set_count(f"{prefix}_pruned_ungrouped_items", count)


def _set_hybrid_final_counts(storage: ResultStorage, telemetry: Telemetry) -> None:
    for prefix, item_kind in (
        ("table", "structured_unit"),
        ("prose", "aligned_region"),
    ):
        telemetry.set_count(
            f"{prefix}_match_items",
            int(
                storage.connection.execute(
                    "SELECT COUNT(*) FROM match_items WHERE item_kind = ?",
                    (item_kind,),
                ).fetchone()[0]
            ),
        )
        telemetry.set_count(
            f"{prefix}_occurrences",
            int(
                storage.connection.execute(
                    """SELECT COUNT(*) FROM occurrences o
                    JOIN match_items i ON i.item_id = o.item_id
                    WHERE i.item_kind = ?""",
                    (item_kind,),
                ).fetchone()[0]
            ),
        )
        for category in ("exact", "similar"):
            telemetry.set_count(
                f"{prefix}_{category}_groups",
                int(
                    storage.connection.execute(
                        """SELECT COUNT(*) FROM match_groups g
                        JOIN match_items i
                          ON i.item_id = g.representative_item_id
                        WHERE g.category = ? AND i.item_kind = ?""",
                        (category, item_kind),
                    ).fetchone()[0]
                ),
            )
        telemetry.set_count(
            f"{prefix}_permanent_evidence_edges",
            int(
                storage.connection.execute(
                    """SELECT COUNT(*) FROM evidence_edges e
                    JOIN match_items i ON i.item_id = e.left_item_id
                    WHERE i.item_kind = ?""",
                    (item_kind,),
                ).fetchone()[0]
            ),
        )

    for name in (
        "exact_groups",
        "similar_groups",
        "verified_edges",
        "permanent_evidence_edges",
    ):
        telemetry.set_count(
            name,
            telemetry.counts.get(f"table_{name}", 0)
            + telemetry.counts.get(f"prose_{name}", 0),
        )


def _ingest_documents(
    documents: Sequence[InputDocument],
    config: AlgorithmConfig,
    limits: RunLimits,
    storage: ResultStorage,
    telemetry: Telemetry,
    paths: _PreparedPaths,
) -> _IngestResult:
    if not 2 <= len(documents) <= limits.max_documents:
        raise UnsupportedStudyScaleError("document count is outside the study envelope")
    ordered = sorted(documents, key=lambda document: document.document_id)
    document_ids = [document.document_id for document in ordered]
    if len(set(document_ids)) != len(document_ids):
        raise InvalidInputError("document_id values must be unique")
    if any(_DOCUMENT_ID_RE.fullmatch(value) is None for value in document_ids):
        raise InvalidInputError("document_id is invalid")

    prepared: list[_PreparedDocument] = []
    manifest_documents: list[dict[str, Any]] = []
    totals: dict[str, int] = defaultdict(int)
    parse_minimum = config.min_match_chars if isinstance(config, StructuredSimHashConfig) else 1
    for ordinal, document in enumerate(ordered):
        input_path = _validate_input_path(document.path, paths.output_dir)
        try:
            raw = input_path.read_bytes()
            source = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise InvalidInputError(f"input {document.document_id} is not valid UTF-8") from exc
        except OSError as exc:
            raise InvalidInputError(f"cannot read input {document.document_id}") from exc
        totals["input_bytes"] += len(raw)
        totals["input_codepoints"] += len(source)
        if (
            totals["input_bytes"] > limits.max_input_bytes
            or totals["input_codepoints"] > limits.max_input_codepoints
        ):
            raise UnsupportedStudyScaleError("input size exceeds the study envelope")
        parsed = parse_structured_blocks(source, min_match_chars=parse_minimum)
        if parsed.max_source_block_codepoints > limits.max_source_block_codepoints:
            raise UnsupportedStudyScaleError("source block exceeds the study envelope")
        totals["blocks"] += len(parsed.match_units)
        totals["source_blocks"] += len(parsed.source_blocks)
        if totals["blocks"] > limits.max_blocks or totals["source_blocks"] > limits.max_blocks:
            raise UnsupportedStudyScaleError("block count exceeds the study envelope")

        document_hash = hashlib.sha256(raw).hexdigest()
        storage.insert_document(
            document.document_id, ordinal, document_hash, len(raw), len(source)
        )
        source_block_ids: dict[int, str] = {}
        for block in parsed.source_blocks:
            raw_id = storage.intern_string(block.raw_markdown)
            source_block_id = f"{document.document_id}-s{block.source_block_index:05d}"
            storage.insert_source_block(
                source_block_id=source_block_id,
                document_id=document.document_id,
                source_block_index=block.source_block_index,
                block_kind=block.block_kind,
                raw_markdown_string_id=raw_id,
                source_start=block.source_span.start,
                source_end=block.source_span.end,
            )
            source_block_ids[block.source_block_index] = source_block_id
        prepared.append(
            _PreparedDocument(document.document_id, source, parsed, source_block_ids)
        )
        diagnostics = {
            "short_prose_blocks": parsed.short_prose_blocks,
            "short_table_rows": parsed.short_table_rows,
            "layout_noise_blocks": parsed.layout_noise_blocks,
            "non_content_blocks": parsed.non_content_blocks,
            "table_parse_failed_blocks": parsed.table_parse_failed_blocks,
            "html_table_blocks": parsed.html_table_blocks,
            "html_table_recovered_blocks": parsed.html_table_recovered_blocks,
            "pipe_table_blocks": parsed.pipe_table_blocks,
            "implicitly_closed_table_rows": parsed.implicitly_closed_table_rows,
            "skipped_empty_table_rows": parsed.skipped_empty_table_rows,
            "unrecoverable_table_rows": parsed.unrecoverable_table_rows,
        }
        for name, value in diagnostics.items():
            totals[name] += value
        manifest_documents.append(
            {
                "document_id": document.document_id,
                "sha256": document_hash,
                "byte_size": len(raw),
                "codepoint_count": len(source),
                "block_count": len(parsed.match_units),
                "source_block_count": len(parsed.source_blocks),
                **diagnostics,
            }
        )
        telemetry.check_deadline()
    telemetry.set_count("documents", len(prepared))
    for name, value in totals.items():
        if name.startswith("input_"):
            telemetry.set_size(name, value)
        else:
            telemetry.set_count(name, value)
    return _IngestResult(tuple(prepared), manifest_documents, totals["input_bytes"])


def _algorithm_manifest(
    config: AlgorithmConfig,
    repository_root: Path,
    *,
    result_schema: int | None = None,
) -> dict[str, Any]:
    components: dict[str, str] = {"normalizer": NORMALIZER_VERSION}
    inferred_schema = SCHEMA_VERSION
    if isinstance(config, StructuredSimHashConfig):
        version = STRUCTURED_SIMHASH_VERSION
        components.update(
            {
                "text_stream": TEXT_PARSER_VERSION,
                "fingerprint": SIMHASH_VERSION,
                "candidate": MIH_VERSION,
                "grouping": GROUPING_VERSION,
            }
        )
    elif isinstance(config, LocalReuseConfig):
        version = LOCAL_REUSE_VERSION
        components.update(
            {
                "text_stream": LOCAL_TEXT_STREAM_VERSION,
                "fingerprint": WINNOWING_VERSION,
                "verifier": ALIGNMENT_VERSION,
                "grouping": LOCAL_GROUPING_VERSION,
            }
        )
    else:
        version = HYBRID_TABLE_PROSE_VERSION
        inferred_schema = HYBRID_SCHEMA_VERSION
        components.update(
            {
                "text_stream": TEXT_PARSER_VERSION,
                "table_fingerprint": SIMHASH_VERSION,
                "table_candidate": MIH_VERSION,
                "table_grouping": GROUPING_VERSION,
                "prose_text_stream": LOCAL_TEXT_STREAM_VERSION,
                "prose_fingerprint": WINNOWING_VERSION,
                "prose_verifier": ALIGNMENT_VERSION,
                "prose_grouping": LOCAL_GROUPING_VERSION,
            }
        )
    return {
        "id": config.algorithm_id,
        "version": version,
        "components": components,
        "implementation_sha256": _implementation_sha256(repository_root),
        "result_schema": result_schema if result_schema is not None else inferred_schema,
        "view_preview_chars": VIEW_PREVIEW_CHARS,
        "edge_batch_size": EDGE_BATCH_SIZE,
    }


def _prepared_document_manifest(
    ingested: list[dict[str, Any]],
    bundle: PreparedBundle,
) -> list[dict[str, Any]]:
    prepared_by_id = {item.document_id: item for item in bundle.documents}
    result: list[dict[str, Any]] = []
    for row in ingested:
        document = prepared_by_id.get(row["document_id"])
        if document is None:
            raise ResultInvariantError("ingested document is absent from prepared bundle")
        if (
            row["sha256"] != document.prepared_sha256
            or row["byte_size"] != document.prepared_byte_size
            or row["codepoint_count"] != document.prepared_codepoint_count
        ):
            raise ResultInvariantError("ingested document identity differs from bundle")
        result.append(
            {
                "document_id": document.document_id,
                "original_sha256": document.original_sha256,
                "original_byte_size": document.original_byte_size,
                "original_codepoint_count": document.original_codepoint_count,
                "prepared_sha256": document.prepared_sha256,
                "prepared_byte_size": document.prepared_byte_size,
                "prepared_codepoint_count": document.prepared_codepoint_count,
                "preprocessing_status": "success",
                "preprocessing_proposal_count": document.proposal_count,
                "preprocessing_edit_count": document.edit_count,
                **{
                    name: value
                    for name, value in row.items()
                    if name
                    not in {"document_id", "sha256", "byte_size", "codepoint_count"}
                },
            }
        )
    if len(result) != len(bundle.documents):
        raise ResultInvariantError("prepared bundle document count changed during ingest")
    return result


def _preprocessing_manifest(bundle: PreparedBundle) -> dict[str, Any]:
    return {
        "profile_id": bundle.profile_id,
        "profile_version": bundle.profile_version,
        "mdpolish_version": bundle.mdpolish_version,
        "implementation_sha256": bundle.implementation_sha256,
        "bundle_id": bundle.bundle_id,
        "prepare_elapsed_seconds": bundle.prepare_elapsed_seconds,
        "sizes": {
            "original_bytes": sum(item.original_byte_size for item in bundle.documents),
            "original_codepoints": sum(
                item.original_codepoint_count for item in bundle.documents
            ),
            "prepared_bytes": sum(item.prepared_byte_size for item in bundle.documents),
            "prepared_codepoints": sum(
                item.prepared_codepoint_count for item in bundle.documents
            ),
        },
        "modifiers": [
            {
                "position": item.position,
                "modifier_id": item.modifier_id,
                "modifier_version": item.modifier_version,
                "parameters": json.loads(item.parameters_json),
                "applicability": item.applicability,
                "proposal_count": item.proposal_count,
                "edit_count": item.edit_count,
            }
            for item in bundle.modifiers
        ],
    }


def _prepare_paths(output_dir: Path, algorithm_id: str) -> _PreparedPaths:
    repository_root = _repository_root().resolve()
    experiments_root = repository_root / "experiments"
    results_root = experiments_root / "results"
    temporary_root = experiments_root / "tmp"
    if ".." in output_dir.parts:
        raise InvalidInputError("output path must not contain parent traversal")
    absolute_output = output_dir if output_dir.is_absolute() else repository_root / output_dir
    if absolute_output.exists() or absolute_output.is_symlink():
        raise InvalidInputError("output already exists")
    if experiments_root.is_symlink():
        raise InvalidInputError("experiment root must not be a symlink")
    try:
        experiments_root.mkdir(parents=True, exist_ok=True)
        results_root.mkdir(parents=True, exist_ok=True)
        temporary_root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise InvalidInputError("cannot prepare experiment roots") from exc
    if results_root.is_symlink() or temporary_root.is_symlink():
        raise InvalidInputError("experiment roots must not be symlinks")
    resolved_output = absolute_output.resolve(strict=False)
    try:
        relative = resolved_output.relative_to(results_root.resolve())
    except ValueError as exc:
        raise InvalidInputError("output must be inside experiments/results") from exc
    if len(relative.parts) != 2 or relative.parts[0] != algorithm_id:
        raise InvalidInputError(
            "output must be one run below its selected algorithm directory"
        )
    if _SAFE_ID_RE.fullmatch(relative.parts[1]) is None:
        raise InvalidInputError("output run name is invalid")
    _reject_symlink_components(results_root, absolute_output.parent)
    try:
        absolute_output.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise InvalidInputError("cannot prepare output parent") from exc
    _reject_symlink_components(results_root, absolute_output.parent)
    if absolute_output.exists() or absolute_output.is_symlink():
        raise InvalidInputError("output already exists")
    return _PreparedPaths(repository_root, results_root, temporary_root, absolute_output)


def _result_byte_budget(input_bytes: int, absolute_limit: int | None) -> int | None:
    if absolute_limit is None:
        return None
    return min(absolute_limit, max(5 * 1024**2, 7 * input_bytes))


def _validate_input_path(path: Path, output_dir: Path) -> Path:
    try:
        resolved = path.resolve(strict=True)
    except OSError as exc:
        raise InvalidInputError("input path does not exist") from exc
    if not resolved.is_file():
        raise InvalidInputError("input path is not a regular file")
    if resolved == output_dir or resolved.is_relative_to(output_dir):
        raise InvalidInputError("input and output paths overlap")
    return resolved


def _reject_symlink_components(root: Path, target_parent: Path) -> None:
    root = root.absolute()
    target_parent = target_parent.absolute()
    if not target_parent.is_relative_to(root):
        raise InvalidInputError("path escapes the approved result root")
    current = root
    if current.is_symlink():
        raise InvalidInputError("result path contains a symlink")
    for part in target_parent.relative_to(root).parts:
        current = current / part
        if current.is_symlink():
            raise InvalidInputError("result path contains a symlink")


def _validate_created_directory(path: Path, results_root: Path) -> None:
    if path.is_symlink() or not path.resolve().is_relative_to(results_root.resolve()):
        raise InvalidInputError("staging path is outside the approved result root")


def _publish_failure(
    output_dir: Path,
    case_id: str,
    comparison_id: str,
    algorithm_id: str,
    stage: str,
    error: CompareError,
    diagnostics: dict[str, Any],
) -> None:
    if output_dir.exists() or output_dir.is_symlink():
        return
    failure_staging = Path(
        tempfile.mkdtemp(prefix=f".{output_dir.name}.failure-", dir=output_dir.parent)
    )
    try:
        _write_json(
            failure_staging / "failure.json",
            {
                "schema_version": 3,
                "case_id": case_id,
                "comparison_id": comparison_id,
                "algorithm_id": algorithm_id,
                "status": "failed",
                "stage": stage,
                "error_type": type(error).__name__,
                "message": str(error),
                **diagnostics,
            },
        )
        if not output_dir.exists() and not output_dir.is_symlink():
            try:
                _atomic_publish_directory(failure_staging, output_dir)
            except InvalidInputError:
                pass
    finally:
        if failure_staging.exists():
            shutil.rmtree(failure_staging)


def _atomic_publish_directory(source: Path, target: Path) -> None:
    renameat2 = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if renameat2 is None:
        raise ResultInvariantError("atomic no-replace publication is unavailable")
    renameat2.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    ]
    renameat2.restype = ctypes.c_int
    result = renameat2(-100, os.fsencode(source), -100, os.fsencode(target), 1)
    if result == 0:
        return
    error_number = ctypes.get_errno()
    if error_number in {errno.EEXIST, errno.ENOTEMPTY}:
        raise InvalidInputError("output already exists")
    if error_number in {errno.ENOSYS, errno.EINVAL}:
        if target.exists() or target.is_symlink():
            raise InvalidInputError("output already exists")
        try:
            source.rename(target)
        except FileExistsError as exc:
            raise InvalidInputError("output already exists") from exc
        return
    raise OSError(error_number, os.strerror(error_number))


def _measure_views(result_path: Path, *, schema_version: int) -> tuple[int, int]:
    reader = ResultReader(result_path, schema_version=schema_version)
    try:
        pages: dict[str, list[dict[str, Any]]] = {"exact": [], "similar": []}
        maximum_page_bytes = 0
        for category in ("exact", "similar"):
            page_number = 1
            while True:
                page = reader.fetch_group_page(category, page=page_number, page_size=100)
                maximum_page_bytes = max(maximum_page_bytes, len(_json_bytes(page)))
                if page_number <= 2:
                    pages[category].extend(page["items"])
                if not page["has_more"]:
                    break
                page_number += 1
        return maximum_page_bytes, len(_json_bytes({"categories": pages}))
    finally:
        reader.close()


def _check_peak_memory() -> None:
    import platform
    import resource

    peak = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    peak_bytes = peak * 1024 if platform.system() != "Darwin" else peak
    if peak_bytes > _MAX_PEAK_RSS_BYTES:
        raise BudgetExceededError("peak RSS budget exceeded")


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_bytes(_json_bytes(payload) + b"\n")


def _json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _implementation_sha256(repository_root: Path) -> str:
    files = [repository_root / "pyproject.toml"]
    files.extend(sorted((repository_root / "src" / "govdoc_compare").glob("*.py")))
    if not files[0].is_file() or len(files) == 1:
        raise ResultInvariantError("implementation files are unavailable for hashing")
    digest = hashlib.sha256()
    for path in files:
        relative = path.relative_to(repository_root).as_posix().encode("utf-8")
        digest.update(len(relative).to_bytes(4, "big"))
        digest.update(relative)
        content = path.read_bytes()
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


def _size_bucket(byte_size: int) -> str:
    if byte_size < 1024**2:
        return "lt_1_mib"
    if byte_size < 5 * 1024**2:
        return "1_to_5_mib"
    if byte_size < 10 * 1024**2:
        return "5_to_10_mib"
    return "ge_10_mib"


def _repository_root() -> Path:
    return Path(__file__).resolve().parents[2]
