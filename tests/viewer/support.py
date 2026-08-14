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

    exact = storage.intern_string("共同条款", _digest("共同条款"))
    left = storage.intern_string("代表文本 alpha", _digest("代表文本 alpha"))
    right = storage.intern_string("成员文本 alfa", _digest("成员文本 alfa"))
    third = storage.intern_string("另一成员 alpa", _digest("另一成员 alpa"))
    context_before = storage.intern_string("前文", _digest("前文"))
    long_context = "后文" * 2_500
    context_after = storage.intern_string(long_context, _digest(long_context))

    exact_occurrences = (
        storage.insert_occurrence(
            block_id="d0001-b0000",
            document_id="d0001",
            block_index=0,
            display_string_id=exact,
            canonical_string_id=exact,
            source_spans=(SourceSpan(0, 4),),
        ),
        storage.insert_occurrence(
            block_id="d0002-b0000",
            document_id="d0002",
            block_index=0,
            display_string_id=exact,
            canonical_string_id=exact,
            source_spans=(SourceSpan(0, 4),),
        ),
    )
    storage.insert_occurrence(
        block_id="d0001-b0001",
        document_id="d0001",
        block_index=1,
        display_string_id=context_before,
        canonical_string_id=context_before,
        source_spans=(SourceSpan(5, 7),),
    )
    storage.insert_occurrence(
        block_id="d0001-b0002",
        document_id="d0001",
        block_index=2,
        display_string_id=left,
        canonical_string_id=left,
        source_spans=(SourceSpan(8, 18),),
    )
    storage.insert_occurrence(
        block_id="d0001-b0003",
        document_id="d0001",
        block_index=3,
        display_string_id=context_after,
        canonical_string_id=context_after,
        source_spans=(SourceSpan(19, 5_019),),
    )
    storage.insert_occurrence(
        block_id="d0002-b0001",
        document_id="d0002",
        block_index=1,
        display_string_id=right,
        canonical_string_id=right,
        source_spans=(SourceSpan(5, 14),),
    )
    storage.insert_occurrence(
        block_id="d0002-b0002",
        document_id="d0002",
        block_index=2,
        display_string_id=third,
        canonical_string_id=third,
        source_spans=(SourceSpan(15, 24),),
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
    storage.validate()
    storage.checkpoint_and_close()

    manifest = {
        "schema_version": 1,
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
        "config": {"hamming_threshold": 10, "min_similar_chars": 8},
        "algorithms": {
            "text_parser": "legacy-markdown-v1",
            "normalizer": "legacy-whitespace-v1",
            "simhash": "char-bigram-md5le64-v1",
            "mih": "mih-4x16-v1",
            "grouping": "maximal-matching-star-v1",
            "result_schema": 1,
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


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
