from __future__ import annotations

import json
import sqlite3

import pytest

from govdoc_compare.config import (
    HybridTableProseConfig,
    LocalReuseConfig,
    RunLimits,
    StructuredSimHashConfig,
)
from govdoc_compare.errors import BudgetExceededError, ResultInvariantError
from govdoc_compare.models import InputDocument
from govdoc_compare.pipeline import run_compare
from govdoc_compare.storage import ResultReader, ResultStorage
from govdoc_compare.validation import validate_hybrid_table_prose
from govdoc_compare.viewer.catalog import ResultCatalog
from govdoc_compare.viewer.queries import ViewerQueries


def _config() -> HybridTableProseConfig:
    return HybridTableProseConfig(
        table=StructuredSimHashConfig(hamming_threshold=10),
        prose=LocalReuseConfig(
            stream_scope="prose",
            kgram_chars=4,
            window_hashes=3,
            min_match_chars=12,
            max_seed_gap_chars=24,
            max_diagonal_drift_chars=8,
            alignment_band_chars=24,
            max_edit_ratio=0.25,
            max_seed_pair_product_per_key=100,
            max_seed_pairs=10_000,
            max_alignment_candidates=1_000,
        ),
    )


def _prepare_case(tmp_path, monkeypatch):
    monkeypatch.setattr("govdoc_compare.pipeline._repository_root", lambda: tmp_path)
    (tmp_path / "experiments" / "results").mkdir(parents=True)
    (tmp_path / "experiments" / "tmp").mkdir(parents=True)
    (tmp_path / "src" / "govdoc_compare").mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_text("[project]\nname='test'\n", encoding="utf-8")
    (tmp_path / "src" / "govdoc_compare" / "pipeline.py").write_text(
        "# synthetic implementation\n", encoding="utf-8"
    )
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    first = inputs / "first.md"
    second = inputs / "second.md"
    first.write_text(
        "项目说明开始\n\n共同条款要求供应商按时提交全部证明材料并承担相应责任\n\n"
        "<table><tr><td>共同表格内容需要完整保留用于查重甲</td></tr></table>\n\n"
        "项目说明结束",
        encoding="utf-8",
    )
    second.write_text(
        "其他说明开始\n\n共同条款要求供应商及时提交全部证明材料并承担相应责任\n\n"
        "<table><tr><td>共同表格内容需要完整保留用于查重乙</td></tr></table>\n\n"
        "其他说明结束",
        encoding="utf-8",
    )
    output = (
        tmp_path
        / "experiments"
        / "results"
        / "hybrid-table-prose"
        / "synthetic-v1"
    )
    return [InputDocument("d0001", first), InputDocument("d0002", second)], output


def test_hybrid_pipeline_keeps_table_and_prose_evidence_separate(
    tmp_path, monkeypatch
) -> None:
    documents, output = _prepare_case(tmp_path, monkeypatch)

    summary = run_compare(
        documents,
        output,
        case_id="synthetic-2",
        comparison_id="cmp-hybrid",
        limits=RunLimits(),
        algorithm=_config(),
        preprocessing_profile="none",
    )

    assert summary.status == "completed"
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["algorithm"]["id"] == "hybrid-table-prose"
    assert manifest["algorithm"]["result_schema"] == 5
    assert manifest["config"]["algorithm"] == _config().as_manifest()
    connection = sqlite3.connect(output / "result.sqlite3")
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 5
        evidence = set(
            connection.execute(
                "SELECT verifier, primary_metric FROM evidence_edges"
            ).fetchall()
        )
        assert evidence == {
            ("simhash-v1", "simhash_hamming"),
            ("banded-local-edit-v1", "edit_ratio"),
        }
        assert connection.execute(
            """SELECT COUNT(*) FROM evidence_edges e
            JOIN match_items li ON li.item_id = e.left_item_id
            JOIN match_items ri ON ri.item_id = e.right_item_id
            WHERE li.item_kind != ri.item_kind"""
        ).fetchone()[0] == 0
        group_ids = {
            value for (value,) in connection.execute("SELECT group_id FROM match_groups")
        }
        assert any(value.startswith("table-") for value in group_ids)
        assert any(value.startswith("prose-") for value in group_ids)
        validate_hybrid_table_prose(
            connection,
            expected_hamming_threshold=10,
            expected_edit_threshold=0.25,
        )
    finally:
        connection.close()

    counts = manifest["counts"]
    assert counts["exact_groups"] == (
        counts["table_exact_groups"] + counts["prose_exact_groups"]
    )
    assert counts["similar_groups"] == (
        counts["table_similar_groups"] + counts["prose_similar_groups"]
    )
    reader = ResultReader(output / "result.sqlite3", schema_version=5)
    try:
        assert reader.counts()["similar_groups"] >= 2
    finally:
        reader.close()
    catalog = ResultCatalog(tmp_path / "experiments" / "results")
    record = catalog.get_record("hybrid-table-prose:synthetic-v1")
    assert record.result_schema == 5
    safe_manifest = catalog.read_safe_manifest("hybrid-table-prose:synthetic-v1")
    assert safe_manifest["config"]["algorithm"]["table"]["hamming_threshold"] == 10
    viewer = ViewerQueries(output / "result.sqlite3")
    try:
        page = viewer.fetch_group_page("similar", page_size=20)
        assert {item["item_kind"] for item in page["items"]} == {
            "structured_unit",
            "aligned_region",
        }
        assert all(
            viewer.fetch_group_detail("similar", item["group_id"])["members"]
            for item in page["items"]
        )
    finally:
        viewer.close()


def test_schema_v5_separates_identical_table_and_prose_items(tmp_path) -> None:
    storage = ResultStorage(tmp_path / "hybrid.sqlite3", schema_version=5)
    table_item = storage.insert_match_item(
        item_kind="structured_unit", display_text="相同文字", canonical_text="相同文字"
    )
    prose_item = storage.insert_match_item(
        item_kind="aligned_region", display_text="相同文字", canonical_text="相同文字"
    )

    assert table_item != prose_item
    assert storage.connection.execute("SELECT COUNT(*) FROM strings").fetchone()[0] == 1
    storage.close()


def test_hybrid_pipeline_groups_same_text_once_per_branch(tmp_path, monkeypatch) -> None:
    documents, output = _prepare_case(tmp_path, monkeypatch)
    shared = "完全相同的跨类型文本用于测试身份冲突"
    for document in documents:
        document.path.write_text(
            f"{shared}\n\n<table><tr><td>{shared}</td></tr></table>",
            encoding="utf-8",
        )

    run_compare(
        documents,
        output,
        case_id="synthetic-2",
        comparison_id="cmp-shared-text",
        limits=RunLimits(),
        algorithm=_config(),
        preprocessing_profile="none",
    )

    connection = sqlite3.connect(output / "result.sqlite3")
    try:
        rows = connection.execute(
            """SELECT i.item_kind, g.group_id
            FROM strings s
            JOIN match_items i ON i.canonical_string_id = s.string_id
            JOIN group_members m ON m.item_id = i.item_id
            JOIN match_groups g ON g.group_id = m.group_id
            WHERE s.text = ? ORDER BY i.item_kind""",
            (shared,),
        ).fetchall()
    finally:
        connection.close()
    assert rows == [
        ("aligned_region", "prose-exact-000001"),
        ("structured_unit", "table-exact-000001"),
    ]


def test_hybrid_branches_match_table_and_prose_oracles(tmp_path, monkeypatch) -> None:
    documents, hybrid_output = _prepare_case(tmp_path, monkeypatch)
    config = _config()
    run_compare(
        documents,
        hybrid_output,
        case_id="synthetic-2",
        comparison_id="cmp-oracle",
        limits=RunLimits(),
        algorithm=config,
        preprocessing_profile="none",
    )

    local_output = (
        tmp_path / "experiments" / "results" / "local-reuse" / "oracle-v1"
    )
    run_compare(
        documents,
        local_output,
        case_id="synthetic-2",
        comparison_id="cmp-oracle",
        limits=RunLimits(),
        algorithm=config.prose,
        preprocessing_profile="none",
    )

    table_inputs = tmp_path / "table-inputs"
    table_inputs.mkdir()
    table_documents = []
    for index, text in enumerate(
        (
            "共同表格内容需要完整保留用于查重甲",
            "共同表格内容需要完整保留用于查重乙",
        ),
        start=1,
    ):
        path = table_inputs / f"table-{index}.md"
        path.write_text(f"<table><tr><td>{text}</td></tr></table>", encoding="utf-8")
        table_documents.append(InputDocument(f"d{index:04d}", path))
    table_output = (
        tmp_path
        / "experiments"
        / "results"
        / "structured-simhash"
        / "oracle-v1"
    )
    run_compare(
        table_documents,
        table_output,
        case_id="synthetic-2",
        comparison_id="cmp-oracle",
        limits=RunLimits(),
        algorithm=config.table,
        preprocessing_profile="none",
    )

    assert _group_signature(
        hybrid_output / "result.sqlite3", "aligned_region"
    ) == _group_signature(local_output / "result.sqlite3", "aligned_region")
    assert _group_signature(
        hybrid_output / "result.sqlite3", "structured_unit"
    ) == _group_signature(table_output / "result.sqlite3", "structured_unit")


def test_hybrid_validator_rejects_wrong_group_namespace(tmp_path) -> None:
    storage = ResultStorage(tmp_path / "invalid.sqlite3", schema_version=5)
    item = storage.insert_match_item(
        item_kind="structured_unit", display_text="表格内容足够长", canonical_text="表格内容足够长"
    )
    storage.connection.execute(
        "INSERT INTO match_groups VALUES ('prose-exact-000001', 'exact', ?)",
        (item,),
    )
    storage.connection.execute(
        "INSERT INTO group_members VALUES ('prose-exact-000001', ?)", (item,)
    )

    with pytest.raises(ResultInvariantError, match="ownership"):
        validate_hybrid_table_prose(
            storage.connection,
            expected_hamming_threshold=10,
            expected_edit_threshold=0.25,
        )
    storage.close()


def test_hybrid_failure_never_publishes_a_partial_database(
    tmp_path, monkeypatch
) -> None:
    documents, output = _prepare_case(tmp_path, monkeypatch)

    def fail_prose(*args, **kwargs):
        raise BudgetExceededError("synthetic prose budget")

    monkeypatch.setattr("govdoc_compare.pipeline._run_local_reuse", fail_prose)
    with pytest.raises(BudgetExceededError, match="synthetic prose budget"):
        run_compare(
            documents,
            output,
            case_id="synthetic-2",
            comparison_id="cmp-partial-failure",
            limits=RunLimits(),
            algorithm=_config(),
            preprocessing_profile="none",
        )

    assert {path.name for path in output.iterdir()} == {"failure.json"}


def _group_signature(database, item_kind: str) -> tuple:
    connection = sqlite3.connect(database)
    try:
        groups = []
        for group_id, category, representative_text in connection.execute(
            """SELECT g.group_id, g.category, s.text
            FROM match_groups g
            JOIN match_items i ON i.item_id = g.representative_item_id
            JOIN strings s ON s.string_id = i.canonical_string_id
            WHERE i.item_kind = ? ORDER BY g.group_id""",
            (item_kind,),
        ):
            members = tuple(
                text
                for (text,) in connection.execute(
                    """SELECT s.text FROM group_members m
                    JOIN match_items i ON i.item_id = m.item_id
                    JOIN strings s ON s.string_id = i.canonical_string_id
                    WHERE m.group_id = ? ORDER BY s.text""",
                    (group_id,),
                )
            )
            evidence = []
            for edge_id, left_text, right_text, verifier, metric, value, threshold in connection.execute(
                """SELECT e.edge_id, ls.text, rs.text, e.verifier,
                          e.primary_metric, e.primary_value, e.threshold
                FROM group_evidence ge
                JOIN evidence_edges e ON e.edge_id = ge.edge_id
                JOIN match_items li ON li.item_id = e.left_item_id
                JOIN strings ls ON ls.string_id = li.canonical_string_id
                JOIN match_items ri ON ri.item_id = e.right_item_id
                JOIN strings rs ON rs.string_id = ri.canonical_string_id
                WHERE ge.group_id = ? ORDER BY ls.text, rs.text""",
                (group_id,),
            ):
                ops = tuple(
                    row
                    for row in connection.execute(
                        """SELECT op, left_start, left_end, right_start, right_end
                        FROM alignment_ops WHERE edge_id = ? ORDER BY ordinal""",
                        (edge_id,),
                    )
                )
                evidence.append(
                    (left_text, right_text, verifier, metric, value, threshold, ops)
                )
            groups.append((category, representative_text, members, tuple(evidence)))
        return tuple(sorted(groups))
    finally:
        connection.close()
