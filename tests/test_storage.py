from __future__ import annotations

import hashlib
import sqlite3

import pytest

from govdoc_compare.errors import ResultInvariantError
from govdoc_compare.models import EvidenceEdge, SourceSpan
from govdoc_compare.storage import ResultReader, ResultStorage


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_storage_constraints_validation_and_paging(tmp_path) -> None:
    database = tmp_path / "result.sqlite3"
    storage = ResultStorage(database)
    storage.insert_document("d0001", 0, _digest("one"), 20, 20)
    storage.insert_document("d0002", 1, _digest("two"), 20, 20)

    exact_id = storage.intern_string("短", _digest("短"))
    left_id = storage.intern_string("left similar", _digest("left similar"))
    right_id = storage.intern_string("right similar", _digest("right similar"))
    occurrence_ids = [
        storage.insert_occurrence(
            block_id="block-1",
            document_id="d0001",
            block_index=0,
            display_string_id=exact_id,
            canonical_string_id=exact_id,
            source_spans=(SourceSpan(0, 1),),
        ),
        storage.insert_occurrence(
            block_id="block-2",
            document_id="d0002",
            block_index=0,
            display_string_id=exact_id,
            canonical_string_id=exact_id,
            source_spans=(SourceSpan(0, 1),),
        ),
        storage.insert_occurrence(
            block_id="block-3",
            document_id="d0001",
            block_index=1,
            display_string_id=left_id,
            canonical_string_id=left_id,
            source_spans=(SourceSpan(2, 14),),
        ),
        storage.insert_occurrence(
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
    storage.checkpoint_and_close()

    connection = sqlite3.connect(database)
    try:
        assert connection.execute("PRAGMA user_version").fetchone() == (1,)
        assert connection.execute(
            "SELECT MIN(length(simhash64)), MAX(length(simhash64)) FROM fingerprints"
        ).fetchone() == (8, 8)
    finally:
        connection.close()

    reader = ResultReader(database)
    assert reader.counts() == {
        "documents": 2,
        "strings": 3,
        "occurrences": 4,
        "exact_groups": 1,
        "similar_groups": 1,
        "evidence_edges": 1,
    }
    exact_page = reader.fetch_group_page("exact", page_size=1)
    similar_page = reader.fetch_group_page("similar", page_size=1)
    assert exact_page["items"][0]["text_preview"] == "短"
    assert exact_page["items"][0]["document_count"] == 2
    assert similar_page["items"][0]["representative_preview"] == "left similar"
    assert similar_page["items"][0]["max_distance"] == 2
    exact_detail = reader.fetch_group_detail("exact", "exact-000001")
    assert exact_detail["text"] == "短"
    assert exact_detail["occurrences"][0]["source_spans"] == [{"start": 0, "end": 1}]
    detail = reader.fetch_group_detail("similar", "similar-000001")
    assert detail["representative_text"] == "left similar"
    assert len(detail["evidence_edges"]) == 1
    assert len(detail["occurrences"]) == 2
    assert detail["occurrences"][0]["source_spans"] == [{"start": 2, "end": 14}]
    reader.close()


def test_storage_validation_rejects_exact_occurrence_with_wrong_canonical(
    tmp_path,
) -> None:
    storage = ResultStorage(tmp_path / "invalid-exact.sqlite3")
    storage.insert_document("d0001", 0, _digest("one"), 3, 3)
    storage.insert_document("d0002", 1, _digest("two"), 3, 3)
    first_id = storage.intern_string("a", _digest("a"))
    second_id = storage.intern_string("b", _digest("b"))
    first_occurrence = storage.insert_occurrence(
        block_id="block-1",
        document_id="d0001",
        block_index=0,
        display_string_id=first_id,
        canonical_string_id=first_id,
        source_spans=(SourceSpan(0, 1),),
    )
    second_occurrence = storage.insert_occurrence(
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
    string_id = storage.intern_string("text", _digest("text"))
    storage.insert_occurrence(
        block_id="block-1",
        document_id="d0001",
        block_index=0,
        display_string_id=string_id,
        canonical_string_id=string_id,
        source_spans=(SourceSpan(0, 4),),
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
    left_id = storage.intern_string("left", _digest("left"))
    right_id = storage.intern_string("right", _digest("right"))
    storage.insert_occurrence(
        block_id="block-1",
        document_id="d0001",
        block_index=0,
        display_string_id=left_id,
        canonical_string_id=left_id,
        source_spans=(SourceSpan(0, 1),),
    )
    storage.insert_occurrence(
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
    left_id = storage.intern_string("left", _digest("left"))
    right_id = storage.intern_string("right", _digest("right"))
    storage.insert_occurrence(
        block_id="block-1",
        document_id="d0001",
        block_index=0,
        display_string_id=left_id,
        canonical_string_id=left_id,
        source_spans=(SourceSpan(0, 1),),
    )
    storage.insert_occurrence(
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
    string_id = storage.intern_string("a", _digest("a"))
    for index, document_id in enumerate(("d0001", "d0002"), start=1):
        storage.insert_occurrence(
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
    string_id = storage.intern_string("text", _digest("text"))
    storage.insert_occurrence(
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
