from __future__ import annotations

import sqlite3

import pytest

from govdoc_compare.viewer.queries import ViewerQueries, ViewerQueryError
from tests.viewer.support import create_completed_run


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


def test_queries_reject_unknown_schema_v6(tmp_path) -> None:
    database = tmp_path / "unknown.sqlite3"
    connection = sqlite3.connect(database)
    connection.execute("PRAGMA user_version = 6")
    connection.close()

    with pytest.raises(ViewerQueryError, match="unsupported result schema: 6"):
        ViewerQueries(database)
