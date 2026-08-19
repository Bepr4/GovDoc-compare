from __future__ import annotations

import hashlib
import sqlite3

import pytest

from govdoc_compare.errors import ResultInvariantError
from govdoc_compare.models import EvidenceEdge, SourceSpan
from govdoc_compare.storage import ResultReader, ResultStorage


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _insert_occurrence(
    storage: ResultStorage,
    *,
    block_id: str,
    document_id: str,
    block_index: int,
    display_string_id: int,
    canonical_string_id: int,
    source_spans: tuple[SourceSpan, ...],
    source_span: SourceSpan | None = None,
) -> int:
    parent_span = source_span or SourceSpan(
        min(span.start for span in source_spans),
        max(span.end for span in source_spans),
    )
    raw = "x" * (parent_span.end - parent_span.start)
    raw_id = storage.intern_string(raw, _digest(raw))
    source_block_id = f"source-{document_id}-{block_index}"
    storage.insert_source_block(
        source_block_id=source_block_id,
        document_id=document_id,
        source_block_index=block_index,
        block_kind="prose",
        raw_markdown_string_id=raw_id,
        source_start=parent_span.start,
        source_end=parent_span.end,
    )
    return storage.insert_occurrence(
        block_id=block_id,
        document_id=document_id,
        block_index=block_index,
        source_block_id=source_block_id,
        source_unit_index=0,
        unit_kind="prose",
        display_string_id=display_string_id,
        canonical_string_id=canonical_string_id,
        source_spans=source_spans,
    )


def test_storage_constraints_validation_and_paging(tmp_path) -> None:
    database = tmp_path / "result.sqlite3"
    storage = ResultStorage(database)
    storage.insert_document("d0001", 0, _digest("one"), 20, 20)
    storage.insert_document("d0002", 1, _digest("two"), 20, 20)

    exact_id = storage.intern_string("exact text", _digest("exact text"))
    left_id = storage.intern_string("left similar", _digest("left similar"))
    right_id = storage.intern_string("right similar", _digest("right similar"))
    occurrence_ids = [
        _insert_occurrence(
            storage,
            block_id="block-1",
            document_id="d0001",
            block_index=0,
            display_string_id=exact_id,
            canonical_string_id=exact_id,
            source_spans=(SourceSpan(0, 1),),
        ),
        _insert_occurrence(
            storage,
            block_id="block-2",
            document_id="d0002",
            block_index=0,
            display_string_id=exact_id,
            canonical_string_id=exact_id,
            source_spans=(SourceSpan(0, 1),),
        ),
        _insert_occurrence(
            storage,
            block_id="block-3",
            document_id="d0001",
            block_index=1,
            display_string_id=left_id,
            canonical_string_id=left_id,
            source_spans=(SourceSpan(2, 14),),
        ),
        _insert_occurrence(
            storage,
            block_id="block-4",
            document_id="d0002",
            block_index=1,
            display_string_id=right_id,
            canonical_string_id=right_id,
            source_spans=(SourceSpan(2, 15),),
        ),
    ]
    storage.insert_exact_group("exact-000001", exact_id, occurrence_ids[:2])
    storage.insert_fingerprint(left_id, 1 << 63)
    storage.insert_fingerprint(right_id, (1 << 63) | 3)
    storage.insert_similar_group(
        group_id="similar-000001",
        representative_string_id=left_id,
        member_string_ids=(left_id, right_id),
        evidence_edges=(EvidenceEdge(left_id, right_id, 2),),
        threshold=10,
    )
    storage.validate()
    storage.compact_and_close()

    connection = sqlite3.connect(database)
    try:
        assert connection.execute("PRAGMA user_version").fetchone() == (4,)
        assert connection.execute(
            "SELECT COUNT(*) FROM match_items"
        ).fetchone() == (3,)
        assert connection.execute(
            "SELECT MIN(length(sha256)), MAX(length(sha256)) FROM strings"
        ).fetchone() == (32, 32)
    finally:
        connection.close()

    reader = ResultReader(database)
    assert reader.counts() == {
        "documents": 2,
        "strings": 6,
        "source_blocks": 4,
        "match_items": 3,
        "occurrences": 4,
        "exact_groups": 1,
        "similar_groups": 1,
        "evidence_edges": 1,
    }
    exact_page = reader.fetch_group_page("exact", page_size=1)
    similar_page = reader.fetch_group_page("similar", page_size=1)
    assert exact_page["items"][0]["text_preview"] == "exact text"
    assert exact_page["items"][0]["document_count"] == 2
    assert similar_page["items"][0]["representative_preview"] == "left similar"
    assert similar_page["items"][0]["max_distance"] == 2
    exact_detail = reader.fetch_group_detail("exact", "exact-000001")
    assert exact_detail["text"] == "exact text"
    assert exact_detail["occurrences"][0]["block_kind"] == "prose"
    assert exact_detail["occurrences"][0]["source_spans"] == [
        {"source_block_id": "source-d0001-0", "start": 0, "end": 1}
    ]
    detail = reader.fetch_group_detail("similar", "similar-000001")
    assert detail["representative_text"] == "left similar"
    assert len(detail["evidence_edges"]) == 1
    assert len(detail["occurrences"]) == 2
    assert detail["occurrences"][0]["source_spans"] == [
        {"source_block_id": "source-d0001-1", "start": 2, "end": 14}
    ]
    reader.close()


def test_storage_compact_and_close_reclaims_deleted_pages(tmp_path) -> None:
    database = tmp_path / "compact.sqlite3"
    storage = ResultStorage(database)
    storage.connection.execute("CREATE TABLE compaction_probe(payload BLOB)")
    storage.connection.executemany(
        "INSERT INTO compaction_probe VALUES (?)",
        ((b"x" * 4096,) for _ in range(512)),
    )
    storage.connection.commit()
    storage.connection.execute("DROP TABLE compaction_probe")
    storage.connection.commit()
    storage.connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    size_before = database.stat().st_size
    free_pages_before = int(
        storage.connection.execute("PRAGMA freelist_count").fetchone()[0]
    )
    assert free_pages_before > 0

    storage.compact_and_close()

    assert database.stat().st_size < size_before
    connection = sqlite3.connect(database)
    try:
        assert connection.execute("PRAGMA freelist_count").fetchone() == (0,)
        assert connection.execute("PRAGMA user_version").fetchone() == (4,)
    finally:
        connection.close()


def test_storage_validation_rejects_exact_occurrence_with_wrong_canonical(
    tmp_path,
) -> None:
    storage = ResultStorage(tmp_path / "invalid-exact.sqlite3")
    storage.insert_document("d0001", 0, _digest("one"), 3, 3)
    storage.insert_document("d0002", 1, _digest("two"), 3, 3)
    first_id = storage.intern_string("first text", _digest("first text"))
    second_id = storage.intern_string("second text", _digest("second text"))
    first_occurrence = _insert_occurrence(
        storage,
        block_id="block-1",
        document_id="d0001",
        block_index=0,
        display_string_id=first_id,
        canonical_string_id=first_id,
        source_spans=(SourceSpan(0, 1),),
    )
    second_occurrence = _insert_occurrence(
        storage,
        block_id="block-2",
        document_id="d0002",
        block_index=0,
        display_string_id=second_id,
        canonical_string_id=second_id,
        source_spans=(SourceSpan(0, 1),),
    )
    storage.insert_exact_group(
        "exact-000001",
        first_id,
        (first_occurrence, second_occurrence),
    )

    with pytest.raises(
        ResultInvariantError, match="exact group contains unrelated occurrence"
    ):
        storage.validate()

    storage.close()


def test_storage_validation_rejects_out_of_bounds_source_span(tmp_path) -> None:
    storage = ResultStorage(tmp_path / "invalid-span.sqlite3")
    storage.insert_document("d0001", 0, _digest("one"), 3, 3)
    string_id = storage.intern_string("text data", _digest("text data"))
    _insert_occurrence(
        storage,
        block_id="block-1",
        document_id="d0001",
        block_index=0,
        display_string_id=string_id,
        canonical_string_id=string_id,
        source_spans=(SourceSpan(0, 4),),
        source_span=SourceSpan(0, 3),
    )

    with pytest.raises(ResultInvariantError, match="source span is invalid"):
        storage.validate()

    storage.close()


def test_storage_validation_rejects_representative_outside_group(tmp_path) -> None:
    storage = ResultStorage(tmp_path / "invalid-representative.sqlite3")
    storage.insert_document("d0001", 0, _digest("one"), 3, 3)
    storage.insert_document("d0002", 1, _digest("two"), 3, 3)
    representative_id = storage.intern_string(
        "representative", _digest("representative")
    )
    left_id = storage.intern_string("left text", _digest("left text"))
    right_id = storage.intern_string("right text", _digest("right text"))
    _insert_occurrence(
        storage,
        block_id="block-1",
        document_id="d0001",
        block_index=0,
        display_string_id=left_id,
        canonical_string_id=left_id,
        source_spans=(SourceSpan(0, 1),),
    )
    _insert_occurrence(
        storage,
        block_id="block-2",
        document_id="d0002",
        block_index=0,
        display_string_id=right_id,
        canonical_string_id=right_id,
        source_spans=(SourceSpan(0, 1),),
    )
    storage.insert_fingerprint(representative_id, 0)
    storage.insert_fingerprint(left_id, 1)
    storage.insert_fingerprint(right_id, 2)
    storage.insert_similar_group(
        group_id="similar-000001",
        representative_string_id=representative_id,
        member_string_ids=(left_id, right_id),
        evidence_edges=(
            EvidenceEdge(representative_id, left_id, 1),
            EvidenceEdge(representative_id, right_id, 1),
        ),
        threshold=10,
    )

    with pytest.raises(
        ResultInvariantError, match="representative is not a group member"
    ):
        storage.validate()

    storage.close()


def test_storage_validation_recomputes_evidence_distance(tmp_path) -> None:
    storage = ResultStorage(tmp_path / "invalid-distance.sqlite3")
    storage.insert_document("d0001", 0, _digest("one"), 3, 3)
    storage.insert_document("d0002", 1, _digest("two"), 3, 3)
    left_id = storage.intern_string("left text", _digest("left text"))
    right_id = storage.intern_string("right text", _digest("right text"))
    _insert_occurrence(
        storage,
        block_id="block-1",
        document_id="d0001",
        block_index=0,
        display_string_id=left_id,
        canonical_string_id=left_id,
        source_spans=(SourceSpan(0, 1),),
    )
    _insert_occurrence(
        storage,
        block_id="block-2",
        document_id="d0002",
        block_index=0,
        display_string_id=right_id,
        canonical_string_id=right_id,
        source_spans=(SourceSpan(0, 1),),
    )
    storage.insert_fingerprint(left_id, 0)
    storage.insert_fingerprint(right_id, 1)
    storage.insert_similar_group(
        group_id="similar-000001",
        representative_string_id=left_id,
        member_string_ids=(left_id, right_id),
        evidence_edges=(EvidenceEdge(left_id, right_id, 2),),
        threshold=10,
    )

    with pytest.raises(
        ResultInvariantError,
        match="evidence distance does not match fingerprints",
    ):
        storage.validate()

    storage.close()


def test_storage_validation_requires_exact_group_for_cross_document_text(
    tmp_path,
) -> None:
    storage = ResultStorage(tmp_path / "missing-exact.sqlite3")
    storage.insert_document("d0001", 0, _digest("one"), 3, 3)
    storage.insert_document("d0002", 1, _digest("two"), 3, 3)
    string_id = storage.intern_string("same text", _digest("same text"))
    for index, document_id in enumerate(("d0001", "d0002"), start=1):
        _insert_occurrence(
            storage,
            block_id=f"block-{index}",
            document_id=document_id,
            block_index=0,
            display_string_id=string_id,
            canonical_string_id=string_id,
            source_spans=(SourceSpan(0, 1),),
        )

    with pytest.raises(
        ResultInvariantError,
        match="cross-document canonical text lacks exact group",
    ):
        storage.validate()

    storage.close()


def test_storage_validation_rejects_tampered_string_metadata(tmp_path) -> None:
    storage = ResultStorage(tmp_path / "invalid-string.sqlite3")
    storage.insert_document("d0001", 0, _digest("one"), 3, 3)
    string_id = storage.intern_string("text data", _digest("text data"))
    _insert_occurrence(
        storage,
        block_id="block-1",
        document_id="d0001",
        block_index=0,
        display_string_id=string_id,
        canonical_string_id=string_id,
        source_spans=(SourceSpan(0, 1),),
    )
    storage.connection.execute(
        "UPDATE strings SET char_length = char_length + 1 WHERE string_id = ?",
        (string_id,),
    )

    with pytest.raises(ResultInvariantError, match="string metadata is invalid"):
        storage.validate()

    storage.close()


def test_storage_validation_rejects_invalid_prose_source_unit(tmp_path) -> None:
    storage = ResultStorage(tmp_path / "invalid-source-unit.sqlite3")
    storage.insert_document("d0001", 0, _digest("one"), 3, 3)
    string_id = storage.intern_string("text data", _digest("text data"))
    occurrence_id = _insert_occurrence(
        storage,
        block_id="block-1",
        document_id="d0001",
        block_index=0,
        display_string_id=string_id,
        canonical_string_id=string_id,
        source_spans=(SourceSpan(0, 1),),
    )
    storage.connection.execute(
        "UPDATE occurrences SET source_unit_index = 1 WHERE occurrence_id = ?",
        (occurrence_id,),
    )

    with pytest.raises(
        ResultInvariantError, match="occurrence source relation is invalid"
    ):
        storage.validate()

    storage.close()
