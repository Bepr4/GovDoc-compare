"""Approved single-process compare pipeline with atomic publication."""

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
from typing import Any

from govdoc_compare.candidate import find_verified_edges
from govdoc_compare.config import (
    EDGE_BATCH_SIZE,
    GROUPING_VERSION,
    MIH_VERSION,
    NORMALIZER_VERSION,
    SIMHASH_VERSION,
    TEXT_PARSER_VERSION,
    CompareConfig,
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
from govdoc_compare.models import CanonicalRecord, InputDocument, RunSummary
from govdoc_compare.simhash import TokenHashCache, compute_simhash
from govdoc_compare.storage import (
    VIEW_PREVIEW_CHARS,
    ResultReader,
    ResultStorage,
    SCHEMA_VERSION,
)
from govdoc_compare.telemetry import Telemetry
from govdoc_compare.structured_text import parse_structured_blocks


_DOCUMENT_ID_RE = re.compile(r"d[0-9]{4}")
_CASE_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_MAX_PEAK_RSS_BYTES = 4 * 1024**3
_MAX_DEFAULT_VIEW_BYTES = 2 * 1024**2
_MAX_PAGE_VIEW_BYTES = 1024**2


@dataclass(frozen=True)
class _PreparedPaths:
    repository_root: Path
    results_root: Path
    temporary_root: Path
    output_dir: Path


def run_compare(
    documents: Sequence[InputDocument],
    output_dir: Path,
    config: CompareConfig,
    *,
    case_id: str,
) -> RunSummary:
    """Run the structure-aware candidate and atomically publish its result."""

    try:
        config.validate()
    except ValueError as exc:
        raise InvalidInputError(str(exc)) from exc
    if _CASE_ID_RE.fullmatch(case_id) is None:
        raise InvalidInputError("case_id is invalid")
    paths = _prepare_paths(output_dir)
    telemetry = Telemetry(case_id=case_id, config=config)
    staging: Path | None = None
    temporary_run: Path | None = None
    storage: ResultStorage | None = None
    spool: EdgeSpool | None = None
    document_manifest: list[dict[str, Any]] = []
    cache_info = {
        "hits": 0,
        "misses": 0,
        "max_size": config.token_hash_cache_size,
        "current_size": 0,
    }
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
        storage = ResultStorage(result_path)
        telemetry.enter("ingesting")
        (
            canonical_occurrences,
            canonical_texts,
            canonical_documents,
            canonical_hashes,
            document_manifest,
            total_input_bytes,
        ) = _ingest_documents(documents, config, storage, telemetry, paths)
        storage.commit()

        telemetry.enter("exact_matching")
        exact_groups = build_exact_groups(canonical_occurrences)
        exact_string_ids: set[int] = set()
        for index, group in enumerate(exact_groups, start=1):
            group_id = f"exact-{index:06d}"
            storage.insert_exact_group(
                group_id,
                group.canonical_string_id,
                group.occurrence_ids,
            )
            exact_string_ids.add(group.canonical_string_id)
        telemetry.set_count("exact_groups", len(exact_groups))
        storage.commit()

        telemetry.enter("fingerprinting")
        cache = TokenHashCache(config.token_hash_cache_size)
        records: list[CanonicalRecord] = []
        for string_id in sorted(canonical_texts):
            if string_id in exact_string_ids:
                continue
            text = canonical_texts[string_id]
            if len(text) < config.min_match_chars:
                raise ResultInvariantError(
                    "short canonical text reached fingerprinting"
                )
            document_ids = canonical_documents[string_id]
            if len(document_ids) != 1:
                raise ResultInvariantError(
                    "non-exact canonical text spans multiple documents"
                )
            fingerprint = compute_simhash(text, cache)
            storage.insert_fingerprint(string_id, fingerprint)
            records.append(
                CanonicalRecord(
                    string_id=string_id,
                    text=text,
                    document_id=next(iter(document_ids)),
                    fingerprint=fingerprint,
                )
            )
            telemetry.check_deadline()
        cache_info = cache.info()
        telemetry.set_count("fingerprints", len(records))
        storage.commit()

        telemetry.enter("candidate_search")
        spool = EdgeSpool(
            temporary_run / "edge_spool.sqlite3",
            max_bytes=config.max_edge_spool_bytes,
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
        telemetry.set_size("edge_spool_peak_bytes", spool.peak_bytes)

        telemetry.enter("grouping")
        priorities = {
            record.string_id: (
                -len(record.text),
                canonical_hashes[record.string_id],
                record.string_id,
            )
            for record in records
        }
        groups = build_star_groups(spool, priorities)
        permanent_edges = 0
        for index, group in enumerate(groups, start=1):
            edges = representative_edges(spool, group)
            storage.insert_similar_group(
                group_id=f"similar-{index:06d}",
                representative_string_id=group.representative_string_id,
                member_string_ids=group.member_string_ids,
                evidence_edges=edges,
                threshold=config.hamming_threshold,
            )
            permanent_edges += len(edges)
        telemetry.set_count("similar_groups", len(groups))
        telemetry.set_count("permanent_evidence_edges", permanent_edges)
        storage.commit()
        spool.close()
        spool = None
        shutil.rmtree(temporary_run)

        telemetry.enter("validating")
        storage.validate()
        storage.checkpoint_and_close()
        storage = None
        result_bytes = result_path.stat().st_size
        result_budget = _result_byte_budget(total_input_bytes, config.max_result_bytes)
        telemetry.set_size("result_bytes", result_bytes)
        telemetry.set_size("result_budget_bytes", result_budget)
        if result_bytes > result_budget:
            raise BudgetExceededError("result byte budget exceeded")

        page_bytes, default_bytes = _measure_views(result_path)
        telemetry.set_size("max_page_view_bytes", page_bytes)
        telemetry.set_size("default_view_bytes", default_bytes)
        if page_bytes > _MAX_PAGE_VIEW_BYTES:
            raise BudgetExceededError("page view byte budget exceeded")
        if default_bytes > _MAX_DEFAULT_VIEW_BYTES:
            raise BudgetExceededError("default view byte budget exceeded")
        _check_peak_memory()

        telemetry.finish()
        algorithms = {
            "implementation_sha256": _implementation_sha256(paths.repository_root),
            "text_parser": TEXT_PARSER_VERSION,
            "normalizer": NORMALIZER_VERSION,
            "simhash": SIMHASH_VERSION,
            "mih": MIH_VERSION,
            "grouping": GROUPING_VERSION,
            "result_schema": SCHEMA_VERSION,
            "view_preview_chars": VIEW_PREVIEW_CHARS,
            "edge_batch_size": EDGE_BATCH_SIZE,
        }
        manifest = telemetry.manifest(
            repository_root=paths.repository_root,
            documents=document_manifest,
            algorithms=algorithms,
            cache=cache_info,
            status="completed",
        )
        _write_json(staging / "manifest.json", manifest)
        _write_json(
            staging / "summary.json",
            {
                "schema_version": 1,
                "case_id": case_id,
                "status": "completed",
                "document_count": len(document_manifest),
                "input_size_bucket": _size_bucket(total_input_bytes),
                "counts": telemetry.counts,
                "stage_seconds": telemetry.stage_seconds,
                "elapsed_seconds": telemetry.elapsed(),
                "peak_rss_bytes": manifest["peak_rss_bytes"],
                "sizes": telemetry.sizes,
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
        if spool is not None:
            spool.close()
        if storage is not None:
            storage.close()
        if temporary_run is not None and temporary_run.exists():
            shutil.rmtree(temporary_run)
        if staging is not None and staging.exists():
            shutil.rmtree(staging)
        if not isinstance(exc, Exception):
            _publish_failure(
                paths.output_dir,
                case_id,
                telemetry.stage,
                CompareError("run interrupted"),
            )
            raise
        public_error = (
            exc
            if isinstance(exc, CompareError)
            else CompareError("algorithm or storage error")
        )
        _publish_failure(paths.output_dir, case_id, telemetry.stage, public_error)
        if public_error is exc:
            raise
        raise public_error from exc


def _ingest_documents(
    documents: Sequence[InputDocument],
    config: CompareConfig,
    storage: ResultStorage,
    telemetry: Telemetry,
    paths: _PreparedPaths,
) -> tuple[
    dict[int, list[tuple[int, str]]],
    dict[int, str],
    dict[int, set[str]],
    dict[int, str],
    list[dict[str, Any]],
    int,
]:
    if not 2 <= len(documents) <= config.max_documents:
        raise UnsupportedStudyScaleError("document count is outside the study envelope")
    ordered = sorted(documents, key=lambda document: document.document_id)
    document_ids = [document.document_id for document in ordered]
    if len(set(document_ids)) != len(document_ids):
        raise InvalidInputError("document_id values must be unique")
    if any(
        _DOCUMENT_ID_RE.fullmatch(document_id) is None for document_id in document_ids
    ):
        raise InvalidInputError("document_id is invalid")

    canonical_occurrences: dict[int, list[tuple[int, str]]] = defaultdict(list)
    canonical_texts: dict[int, str] = {}
    canonical_documents: dict[int, set[str]] = defaultdict(set)
    canonical_hashes: dict[int, str] = {}
    manifest_documents: list[dict[str, Any]] = []
    total_bytes = 0
    total_codepoints = 0
    total_blocks = 0
    total_source_blocks = 0
    total_short_prose_blocks = 0
    total_short_table_rows = 0
    total_layout_noise_blocks = 0
    total_non_content_blocks = 0
    total_table_parse_failed_blocks = 0
    total_html_table_blocks = 0
    total_html_table_recovered_blocks = 0
    total_pipe_table_blocks = 0
    total_implicitly_closed_table_rows = 0
    total_skipped_empty_table_rows = 0
    total_unrecoverable_table_rows = 0

    for ordinal, document in enumerate(ordered):
        input_path = _validate_input_path(document.path, paths.output_dir)
        try:
            raw = input_path.read_bytes()
        except OSError as exc:
            raise InvalidInputError(
                f"cannot read input {document.document_id}"
            ) from exc
        try:
            source = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise InvalidInputError(
                f"input {document.document_id} is not valid UTF-8"
            ) from exc
        total_bytes += len(raw)
        total_codepoints += len(source)
        if (
            total_bytes > config.max_input_bytes
            or total_codepoints > config.max_input_codepoints
        ):
            raise UnsupportedStudyScaleError("input size exceeds the study envelope")

        document_hash = hashlib.sha256(raw).hexdigest()
        parsed = parse_structured_blocks(
            source,
            min_match_chars=config.min_match_chars,
        )
        if parsed.max_source_block_codepoints > config.max_source_block_codepoints:
            raise UnsupportedStudyScaleError("source block exceeds the study envelope")
        total_source_blocks += len(parsed.source_blocks)
        total_blocks += len(parsed.match_units)
        total_short_prose_blocks += parsed.short_prose_blocks
        total_short_table_rows += parsed.short_table_rows
        total_layout_noise_blocks += parsed.layout_noise_blocks
        total_non_content_blocks += parsed.non_content_blocks
        total_table_parse_failed_blocks += parsed.table_parse_failed_blocks
        total_html_table_blocks += parsed.html_table_blocks
        total_html_table_recovered_blocks += parsed.html_table_recovered_blocks
        total_pipe_table_blocks += parsed.pipe_table_blocks
        total_implicitly_closed_table_rows += parsed.implicitly_closed_table_rows
        total_skipped_empty_table_rows += parsed.skipped_empty_table_rows
        total_unrecoverable_table_rows += parsed.unrecoverable_table_rows
        if total_blocks > config.max_blocks or total_source_blocks > config.max_blocks:
            raise UnsupportedStudyScaleError("block count exceeds the study envelope")

        storage.insert_document(
            document.document_id,
            ordinal,
            document_hash,
            len(raw),
            len(source),
        )
        source_block_ids: dict[int, str] = {}
        for source_block in parsed.source_blocks:
            raw_markdown_hash = _text_hash(source_block.raw_markdown)
            raw_markdown_id = storage.intern_string(
                source_block.raw_markdown, raw_markdown_hash
            )
            source_block_id = (
                f"{document.document_id}-s{source_block.source_block_index:05d}"
            )
            storage.insert_source_block(
                source_block_id=source_block_id,
                document_id=document.document_id,
                source_block_index=source_block.source_block_index,
                block_kind=source_block.block_kind,
                raw_markdown_string_id=raw_markdown_id,
                source_start=source_block.source_span.start,
                source_end=source_block.source_span.end,
            )
            source_block_ids[source_block.source_block_index] = source_block_id

        for unit in parsed.match_units:
            display_hash = _text_hash(unit.display_text)
            canonical_hash = _text_hash(unit.canonical_text)
            display_id = storage.intern_string(unit.display_text, display_hash)
            canonical_id = storage.intern_string(unit.canonical_text, canonical_hash)
            block_id = f"{document.document_id}-m{unit.block_index:05d}"
            occurrence_id = storage.insert_occurrence(
                block_id=block_id,
                document_id=document.document_id,
                block_index=unit.block_index,
                source_block_id=source_block_ids[unit.source_block_index],
                source_unit_index=unit.source_unit_index,
                unit_kind=unit.unit_kind,
                display_string_id=display_id,
                canonical_string_id=canonical_id,
                source_spans=unit.source_spans,
            )
            canonical_occurrences[canonical_id].append(
                (occurrence_id, document.document_id)
            )
            canonical_texts[canonical_id] = unit.canonical_text
            canonical_documents[canonical_id].add(document.document_id)
            canonical_hashes[canonical_id] = canonical_hash

        manifest_documents.append(
            {
                "document_id": document.document_id,
                "sha256": document_hash,
                "byte_size": len(raw),
                "codepoint_count": len(source),
                "block_count": len(parsed.match_units),
                "source_block_count": len(parsed.source_blocks),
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
        )
        telemetry.check_deadline()

    telemetry.set_count("documents", len(ordered))
    telemetry.set_count("blocks", total_blocks)
    telemetry.set_count("source_blocks", total_source_blocks)
    telemetry.set_count("short_prose_blocks", total_short_prose_blocks)
    telemetry.set_count("short_table_rows", total_short_table_rows)
    telemetry.set_count("layout_noise_blocks", total_layout_noise_blocks)
    telemetry.set_count("non_content_blocks", total_non_content_blocks)
    telemetry.set_count("table_parse_failed_blocks", total_table_parse_failed_blocks)
    telemetry.set_count("html_table_blocks", total_html_table_blocks)
    telemetry.set_count(
        "html_table_recovered_blocks", total_html_table_recovered_blocks
    )
    telemetry.set_count("pipe_table_blocks", total_pipe_table_blocks)
    telemetry.set_count(
        "implicitly_closed_table_rows", total_implicitly_closed_table_rows
    )
    telemetry.set_count("skipped_empty_table_rows", total_skipped_empty_table_rows)
    telemetry.set_count("unrecoverable_table_rows", total_unrecoverable_table_rows)
    telemetry.set_count("canonical_texts", len(canonical_texts))
    telemetry.set_size("input_bytes", total_bytes)
    telemetry.set_size("input_codepoints", total_codepoints)
    return (
        canonical_occurrences,
        canonical_texts,
        canonical_documents,
        canonical_hashes,
        manifest_documents,
        total_bytes,
    )


def _prepare_paths(output_dir: Path) -> _PreparedPaths:
    repository_root = _repository_root().resolve()
    experiments_root = repository_root / "experiments"
    results_root = experiments_root / "results"
    temporary_root = experiments_root / "tmp"
    if ".." in output_dir.parts:
        raise InvalidInputError("output path must not contain parent traversal")
    absolute_output = (
        output_dir if output_dir.is_absolute() else repository_root / output_dir
    )
    if absolute_output.exists() or absolute_output.is_symlink():
        raise InvalidInputError("output already exists")

    if experiments_root.is_symlink():
        raise InvalidInputError("experiment root must not be a symlink")
    try:
        experiments_root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise InvalidInputError("cannot prepare experiment root") from exc
    if not experiments_root.is_dir():
        raise InvalidInputError("experiment root is not a directory")
    if results_root.is_symlink() or temporary_root.is_symlink():
        raise InvalidInputError("experiment roots must not be symlinks")
    try:
        results_root.mkdir(parents=True, exist_ok=True)
        temporary_root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise InvalidInputError("cannot prepare experiment roots") from exc
    if not results_root.is_dir() or not temporary_root.is_dir():
        raise InvalidInputError("experiment root is not a directory")

    resolved_output = absolute_output.resolve(strict=False)
    if not resolved_output.is_relative_to(results_root.resolve()):
        raise InvalidInputError("output must be inside experiments/results")
    _reject_symlink_components(results_root, absolute_output.parent)
    try:
        absolute_output.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise InvalidInputError("cannot prepare output parent") from exc
    _reject_symlink_components(results_root, absolute_output.parent)
    if absolute_output.exists() or absolute_output.is_symlink():
        raise InvalidInputError("output already exists")
    return _PreparedPaths(
        repository_root=repository_root,
        results_root=results_root,
        temporary_root=temporary_root,
        output_dir=absolute_output,
    )


def _result_byte_budget(input_bytes: int, absolute_limit: int) -> int:
    """Apply the approved minimum, seven-times dynamic, and absolute limits."""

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
    output_dir: Path, case_id: str, stage: str, error: CompareError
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
                "schema_version": 1,
                "case_id": case_id,
                "status": "failed",
                "stage": stage,
                "error_type": type(error).__name__,
                "message": str(error),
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
    """Publish a directory atomically and reject every already-visible target."""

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
    result = renameat2(
        -100,
        os.fsencode(source),
        -100,
        os.fsencode(target),
        1,
    )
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


def _measure_views(result_path: Path) -> tuple[int, int]:
    reader = ResultReader(result_path)
    try:
        pages: dict[str, list[dict[str, Any]]] = {"exact": [], "similar": []}
        maximum_page_bytes = 0
        for category in ("exact", "similar"):
            page_number = 1
            while True:
                page = reader.fetch_group_page(
                    category, page=page_number, page_size=100
                )
                encoded = _json_bytes(page)
                maximum_page_bytes = max(maximum_page_bytes, len(encoded))
                if page_number <= 2:
                    pages[category].extend(page["items"])
                if not page["has_more"]:
                    break
                page_number += 1
        default_bytes = len(_json_bytes({"categories": pages}))
        return maximum_page_bytes, default_bytes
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
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _implementation_sha256(repository_root: Path) -> str:
    """Identify the exact local algorithm source even when the worktree is dirty."""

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
