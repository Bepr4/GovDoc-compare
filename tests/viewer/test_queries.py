from __future__ import annotations

import sqlite3

import pytest

from govdoc_compare.viewer.queries import ViewerQueries, ViewerQueryError
from tests.viewer.support import create_completed_run, create_segment_run


def test_queries_page_detail_and_context(tmp_path) -> None:
    run = create_completed_run(tmp_path / "results")
    reader = ViewerQueries(run / "result.sqlite3")
    try:
        exact = reader.fetch_group_page("exact", page_size=20)
        similar = reader.fetch_group_page("similar", page_size=20, sort="distance_desc")
        assert exact["total"] == 1
        assert exact["items"][0]["item_kind"] == "structured_unit"
        assert exact["items"][0]["text_preview"] == "共同条款内容足够"
        assert similar["items"][0]["max_distance"] == 3

        exact_detail = reader.fetch_group_detail("exact", "exact-000001")
        assert exact_detail["text"] == "共同条款内容足够"
        assert [item["document_id"] for item in exact_detail["occurrences"]] == [
            "d0001",
            "d0002",
        ]

        detail = reader.fetch_group_detail("similar", "similar-000001")
        assert detail["representative_text"] == "代表文本 alpha"
        assert len(detail["members"]) == 3
        assert detail["members"][0]["is_representative"] is True
        assert detail["members"][1]["evidence"]["distance"] == 2
        assert (
            detail["members"][1]["evidence"]["evidence_type"]
            == "score_evidence"
        )
        assert detail["members"][1]["evidence"]["metric_label"] == "SimHash Hamming"
        assert detail["members"][1]["occurrences"][0]["document_id"] == "d0002"
        assert detail["members"][2]["evidence"]["distance"] == 3

        context = reader.fetch_context("d0001", 2, radius=2)
        assert [block["block_index"] for block in context["blocks"]] == [0, 1, 2, 3]
        assert (
            next(block for block in context["blocks"] if block["is_target"])["text"]
            == "代表文本 alpha"
        )
        long_block = next(
            block for block in context["blocks"] if block["block_index"] == 3
        )
        assert long_block["truncated"] is True
        assert len(long_block["text"]) == 4_000

        expanded = reader.fetch_context("d0001", 2, radius=2, expanded_block=3)
        expanded_long_block = next(
            block for block in expanded["blocks"] if block["block_index"] == 3
        )
        assert expanded_long_block["truncated"] is False
        assert len(expanded_long_block["text"]) == 5_000
    finally:
        reader.close()


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"category": "wrong", "page_size": 20}, "category"),
        ({"category": "exact", "page_size": 10}, "page"),
        ({"category": "exact", "page_size": 20, "sort": "distance_asc"}, "sort"),
    ],
)
def test_queries_reject_invalid_page_arguments(tmp_path, kwargs, message) -> None:
    run = create_completed_run(tmp_path / "results")
    reader = ViewerQueries(run / "result.sqlite3")
    try:
        with pytest.raises(ViewerQueryError, match=message):
            reader.fetch_group_page(**kwargs)
    finally:
        reader.close()


def test_queries_reject_context_outside_bounds(tmp_path) -> None:
    run = create_completed_run(tmp_path / "results")
    reader = ViewerQueries(run / "result.sqlite3")
    try:
        with pytest.raises(ViewerQueryError):
            reader.fetch_context("d0001", 2, radius=6)
        with pytest.raises(KeyError):
            reader.fetch_context("d0001", 99)
    finally:
        reader.close()


def test_queries_reject_unknown_schema_v7(tmp_path) -> None:
    database = tmp_path / "unknown.sqlite3"
    connection = sqlite3.connect(database)
    connection.execute("PRAGMA user_version = 7")
    connection.close()

    with pytest.raises(ViewerQueryError, match="unsupported result schema: 7"):
        ViewerQueries(database)


def test_queries_reject_schema_v6_without_preprocessing_tables(tmp_path) -> None:
    database = tmp_path / "invalid-v6.sqlite3"
    connection = sqlite3.connect(database)
    connection.execute("PRAGMA user_version = 6")
    connection.close()

    with pytest.raises(ViewerQueryError, match="lacks preprocessing provenance"):
        ViewerQueries(database)


def test_queries_derive_exact_and_similar_segments_without_writing(tmp_path) -> None:
    run = create_segment_run(tmp_path / "results")
    database = run / "result.sqlite3"
    before = database.read_bytes()
    reader = ViewerQueries(database)
    try:
        assert reader.documents() == [
            {"document_id": "d0001", "ordinal": 0},
            {"document_id": "d0002", "ordinal": 1},
        ]
        exact = reader.fetch_segment_page(
            "exact", "d0001", "d0002", page_size=20
        )
        similar = reader.fetch_segment_page(
            "similar", "d0001", "d0002", page_size=20
        )
        assert exact["total"] == 1
        assert exact["items"][0]["unit_count"] == 2
        assert similar["total"] == 1
        assert similar["items"][0]["unit_count"] == 2
        assert similar["items"][0]["track_count"] == 2
        assert similar["items"][0]["location_count"] == 2
        assert similar["items"][0]["worst_primary_value"] == 8

        detail = reader.fetch_segment_detail(
            "similar",
            similar["items"][0]["segment_id"],
            "d0001",
            "d0002",
        )
        assert detail["track_count"] == 2
        assert [unit["group_id"] for unit in detail["active_track"]["units"]] == [
            "similar-000001",
            "similar-000002",
        ]
        assert detail["active_track"]["locations"]["total"] == 1
        assert detail["active_track"]["locations"]["items"][0]["units"][0][
            "left_occurrence"
        ]["source_block_index"] == 2
        assert detail["active_track"]["locations"]["items"][0]["units"][0][
            "left_occurrence"
        ]["source_spans"]

        other_track_id = detail["tracks"][1]["track_id"]
        other = reader.fetch_segment_detail(
            "similar",
            similar["items"][0]["segment_id"],
            "d0001",
            "d0002",
            track_id=other_track_id,
        )
        assert other["active_track"]["track_id"] == other_track_id
        assert other["active_track"]["locations"]["items"][0]["units"][0][
            "right_occurrence"
        ]["source_block_index"] == 4
    finally:
        reader.close()
    assert database.read_bytes() == before


def test_queries_reject_segments_for_legacy_schema(tmp_path) -> None:
    run = create_completed_run(tmp_path / "results")
    connection = sqlite3.connect(run / "result.sqlite3")
    connection.execute("PRAGMA user_version = 3")
    connection.close()
    reader = ViewerQueries(run / "result.sqlite3")
    try:
        with pytest.raises(ViewerQueryError, match="schema 4"):
            reader.build_segment_index("exact", "d0001", "d0002")
    finally:
        reader.close()
