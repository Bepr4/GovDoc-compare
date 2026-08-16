from __future__ import annotations

import hashlib
import json
from pathlib import Path

from govdoc_compare.models import EvidenceEdge, SourceSpan
from govdoc_compare.storage import ResultStorage


def create_completed_run(results_root: Path, run_id: str = "sample-run") -> Path:
    run_dir = results_root / run_id
    run_dir.mkdir(parents=True)
    storage = ResultStorage(run_dir / "result.sqlite3")
    storage.insert_document("d0001", 0, _digest("one"), 6_000, 6_000)
    storage.insert_document("d0002", 1, _digest("two"), 200, 200)

    exact = storage.intern_string("共同条款内容足够", _digest("共同条款内容足够"))
    left = storage.intern_string("代表文本 alpha", _digest("代表文本 alpha"))
    right = storage.intern_string("成员文本 alfa", _digest("成员文本 alfa"))
    third = storage.intern_string("另一成员 alpa", _digest("另一成员 alpa"))
    context_before_text = "前文内容足够展示"
    context_before = storage.intern_string(
        context_before_text, _digest(context_before_text)
    )
    long_context = "后文" * 2_500
    context_after = storage.intern_string(long_context, _digest(long_context))

    exact_occurrences = (
        _insert_occurrence(
            storage,
            block_id="d0001-b0000",
            document_id="d0001",
            block_index=0,
            display_string_id=exact,
            canonical_string_id=exact,
            source_spans=(SourceSpan(0, 8),),
            raw_markdown="共同条款内容足够",
        ),
        _insert_occurrence(
            storage,
            block_id="d0002-b0000",
            document_id="d0002",
            block_index=0,
            display_string_id=exact,
            canonical_string_id=exact,
            source_spans=(SourceSpan(0, 8),),
            raw_markdown="共同条款内容足够",
        ),
    )
    _insert_occurrence(
        storage,
        block_id="d0001-b0001",
        document_id="d0001",
        block_index=1,
        display_string_id=context_before,
        canonical_string_id=context_before,
        source_spans=(SourceSpan(9, 17),),
        raw_markdown=context_before_text,
    )
    _insert_occurrence(
        storage,
        block_id="d0001-b0002",
        document_id="d0001",
        block_index=2,
        display_string_id=left,
        canonical_string_id=left,
        source_spans=(SourceSpan(18, 28),),
        raw_markdown="代表文本 alpha",
    )
    _insert_occurrence(
        storage,
        block_id="d0001-b0003",
        document_id="d0001",
        block_index=3,
        display_string_id=context_after,
        canonical_string_id=context_after,
        source_spans=(SourceSpan(29, 5_029),),
        raw_markdown=long_context,
    )
    _insert_occurrence(
        storage,
        block_id="d0002-b0001",
        document_id="d0002",
        block_index=1,
        display_string_id=right,
        canonical_string_id=right,
        source_spans=(SourceSpan(9, 18),),
        raw_markdown="成员文本 alfa",
    )
    _insert_occurrence(
        storage,
        block_id="d0002-b0002",
        document_id="d0002",
        block_index=2,
        display_string_id=third,
        canonical_string_id=third,
        source_spans=(SourceSpan(19, 28),),
        raw_markdown="另一成员 alpa",
    )
    storage.insert_exact_group("exact-000001", exact, exact_occurrences)
    storage.insert_fingerprint(left, 0)
    storage.insert_fingerprint(right, 3)
    storage.insert_fingerprint(third, 7)
    storage.insert_similar_group(
        group_id="similar-000001",
        representative_string_id=left,
        member_string_ids=(left, right, third),
        evidence_edges=(
            EvidenceEdge(left, right, 2),
            EvidenceEdge(left, third, 3),
        ),
        threshold=10,
    )
    storage.prune_ungrouped_items()
    storage.validate()
    storage.checkpoint_and_close()

    manifest = {
        "schema_version": 3,
        "case_id": "synthetic-viewer",
        "status": "completed",
        "started_at": "2026-08-13T10:00:00+00:00",
        "elapsed_seconds": 1.25,
        "peak_rss_bytes": 1024,
        "counts": {
            "documents": 2,
            "blocks": 7,
            "candidate_pairs": 2,
            "verified_pairs": 2,
            "verified_edges": 2,
            "exact_groups": 1,
            "similar_groups": 1,
            "permanent_evidence_edges": 2,
        },
        "sizes": {"result_bytes": (run_dir / "result.sqlite3").stat().st_size},
        "config": {"hamming_threshold": 10, "min_match_chars": 8},
        "algorithms": {
            "text_parser": "structured-markdown-v2",
            "normalizer": "legacy-whitespace-v1",
            "simhash": "char-bigram-md5le64-v1",
            "mih": "mih-4x16-v1",
            "grouping": "maximal-matching-star-v1",
            "result_schema": 3,
        },
        "documents": [
            {"document_id": "d0001", "sha256": "secret-document-digest"},
            {"document_id": "d0002", "sha256": "another-secret-digest"},
        ],
        "git": {"commit": "a" * 40, "dirty": False},
        "environment": {"physical_memory_bytes": 12345},
    }
    (run_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
    )
    return run_dir


def _insert_occurrence(
    storage: ResultStorage,
    *,
    block_id: str,
    document_id: str,
    block_index: int,
    display_string_id: int,
    canonical_string_id: int,
    source_spans: tuple[SourceSpan, ...],
    raw_markdown: str,
    block_kind: str = "prose",
    unit_kind: str = "prose",
) -> int:
    source_block_id = f"source-{document_id}-{block_index}"
    source_start = min(span.start for span in source_spans)
    source_end = source_start + len(raw_markdown)
    raw_id = storage.intern_string(raw_markdown, _digest(raw_markdown))
    storage.insert_source_block(
        source_block_id=source_block_id,
        document_id=document_id,
        source_block_index=block_index,
        block_kind=block_kind,
        raw_markdown_string_id=raw_id,
        source_start=source_start,
        source_end=source_end,
    )
    return storage.insert_occurrence(
        block_id=block_id,
        document_id=document_id,
        block_index=block_index,
        source_block_id=source_block_id,
        source_unit_index=0,
        unit_kind=unit_kind,
        display_string_id=display_string_id,
        canonical_string_id=canonical_string_id,
        source_spans=source_spans,
    )


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
