from __future__ import annotations

import json
from pathlib import Path
import random
import sqlite3

import pytest

from govdoc_compare.alignment import AlignmentResult, _coalesce, align_local
from govdoc_compare.config import (
    LocalReuseConfig,
    RunLimits,
    StructuredSimHashConfig,
)
from govdoc_compare.local_reuse import (
    Anchor,
    ReuseRegion,
    SeedPair,
    _chain_pairs,
    _pair_seeds,
    _remove_dominated,
    find_reuse_regions,
)
from govdoc_compare.local_stream import LocalStream, MappedChar, build_local_streams
from govdoc_compare.models import InputDocument
from govdoc_compare.pipeline import run_compare
from govdoc_compare.storage import ResultReader
from govdoc_compare.structured_text import parse_structured_blocks
from govdoc_compare.viewer.queries import ViewerQueries
from govdoc_compare.viewer.catalog import ResultCatalog
from govdoc_compare.validation import validate_local_reuse
from govdoc_compare.errors import BudgetExceededError, ResultInvariantError
from govdoc_compare.winnowing import fingerprint_text


def _config(**overrides) -> LocalReuseConfig:
    values = {
        "stream_scope": "all",
        "kgram_chars": 4,
        "window_hashes": 3,
        "min_match_chars": 12,
        "max_seed_gap_chars": 24,
        "max_diagonal_drift_chars": 8,
        "alignment_band_chars": 24,
        "max_edit_ratio": 0.25,
        "max_seed_pair_product_per_key": 100,
        "max_seed_pairs": 10_000,
        "max_alignment_candidates": 1_000,
    }
    values.update(overrides)
    return LocalReuseConfig(**values)


def _stream(document_id: str, text: str, index: int) -> LocalStream:
    return LocalStream(
        stream_id=f"{document_id}-p{index:05d}",
        document_id=document_id,
        unit_kind="prose",
        text=text,
        source_map=tuple(MappedChar(f"{document_id}-s00000", offset) for offset in range(len(text))),
    )


def test_winnowing_guarantee_boundary() -> None:
    assert fingerprint_text("abcde", kgram_chars=4, window_hashes=3) == ()
    assert fingerprint_text("abcdef", kgram_chars=4, window_hashes=3)


def test_banded_alignment_records_a_normative_edit_path() -> None:
    result = align_local(
        "共同条款要求供应商按时提交全部证明材料",
        "共同条款要求供应商及时提交全部证明材料",
        band_chars=8,
    )

    assert result is not None
    assert result.edit_count == 1
    assert result.edit_ratio < 0.1
    assert any(operation.op == "replace" for operation in result.ops)
    assert result.ops[0].left_start == result.ops[0].right_start == 0
    assert result.ops[-1].left_end == result.left_end - result.left_start


def test_banded_alignment_records_insertions_and_is_deterministic() -> None:
    arguments = (
        "共同条款要求提交全部证明材料",
        "共同条款要求按时提交全部证明材料",
    )

    first = align_local(*arguments, band_chars=8)
    second = align_local(*arguments, band_chars=8)

    assert first == second
    assert first is not None
    assert first.edit_count == 2
    assert any(operation.op == "insert" for operation in first.ops)


def test_banded_alignment_reports_work_before_deadline_failure() -> None:
    reported_cells: list[int] = []

    def stop_after_first_batch() -> None:
        if reported_cells:
            raise BudgetExceededError("synthetic deadline")

    with pytest.raises(BudgetExceededError, match="synthetic deadline"):
        align_local(
            "甲" * 500,
            "甲" * 500,
            band_chars=24,
            check_deadline=stop_after_first_batch,
            on_cells=reported_cells.append,
        )

    assert reported_cells
    assert sum(reported_cells) > 0


def test_banded_alignment_matches_independent_small_matrix_oracle() -> None:
    generator = random.Random(20260816)
    alphabet = "甲乙丙丁"
    for _ in range(200):
        left = "".join(generator.choice(alphabet) for _ in range(generator.randrange(1, 13)))
        right = "".join(generator.choice(alphabet) for _ in range(generator.randrange(1, 13)))
        band_chars = generator.randrange(1, 6)
        expected_diagonal = generator.randrange(-3, 4)

        assert align_local(
            left,
            right,
            band_chars=band_chars,
            expected_diagonal=expected_diagonal,
        ) == _matrix_alignment_oracle(
            left,
            right,
            band_chars=band_chars,
            expected_diagonal=expected_diagonal,
        )


def _matrix_alignment_oracle(
    left: str, right: str, *, band_chars: int, expected_diagonal: int
) -> AlignmentResult | None:
    scores = [[0] * (len(right) + 1) for _ in range(len(left) + 1)]
    trace = [["stop"] * (len(right) + 1) for _ in range(len(left) + 1)]
    priorities = {"diag": 0, "delete": 1, "insert": 2, "stop": 3}
    best_score = 0
    best_cell = (0, 0)
    for i in range(1, len(left) + 1):
        center = i + expected_diagonal
        start = max(1, center - band_chars)
        end = min(len(right), center + band_chars)
        for j in range(start, end + 1):
            choices = (
                (
                    scores[i - 1][j - 1]
                    + (2 if left[i - 1] == right[j - 1] else -1),
                    "diag",
                ),
                (scores[i - 1][j] - 1, "delete"),
                (scores[i][j - 1] - 1, "insert"),
                (0, "stop"),
            )
            score, operation = max(
                choices, key=lambda value: (value[0], -priorities[value[1]])
            )
            scores[i][j] = score
            if score > 0:
                trace[i][j] = operation
            if score > best_score or (
                score == best_score and score > 0 and (i, j) < best_cell
            ):
                best_score = score
                best_cell = (i, j)
    if best_score <= 0:
        return None

    i, j = best_cell
    end_i, end_j = i, j
    steps: list[tuple[str, int, int, int, int]] = []
    while i > 0 and j >= 0:
        operation = trace[i][j]
        if operation == "stop":
            break
        if operation == "diag":
            op = "equal" if left[i - 1] == right[j - 1] else "replace"
            steps.append((op, i - 1, i, j - 1, j))
            i -= 1
            j -= 1
        elif operation == "delete":
            steps.append(("delete", i - 1, i, j, j))
            i -= 1
        else:
            steps.append(("insert", i, i, j - 1, j))
            j -= 1
    start_i, start_j = i, j
    steps.reverse()
    ops = _coalesce(
        [
            (op, ls - start_i, le - start_i, rs - start_j, re - start_j)
            for op, ls, le, rs, re in steps
        ]
    )
    edits = sum(
        max(op.left_end - op.left_start, op.right_end - op.right_start)
        for op in ops
        if op.op != "equal"
    )
    aligned = max(end_i - start_i, end_j - start_j, 1)
    return AlignmentResult(
        left_start=start_i,
        left_end=end_i,
        right_start=start_j,
        right_end=end_j,
        edit_count=edits,
        edit_ratio=edits / aligned,
        ops=ops,
    )


def test_stream_builder_joins_prose_but_keeps_table_rows_as_hard_boundaries() -> None:
    source = (
        "第一段连续正文内容\n\n第二段继续正文内容\n\n"
        "<table><tr><td>独立表格行内容</td></tr></table>\n\n"
        "表格之后正文内容"
    )
    parsed = parse_structured_blocks(source, min_match_chars=1)
    source_ids = {
        block.source_block_index: f"d0001-s{block.source_block_index:05d}"
        for block in parsed.source_blocks
    }

    streams = build_local_streams(
        "d0001", source, parsed, source_ids, stream_scope="all"
    )

    assert [stream.unit_kind for stream in streams] == [
        "prose",
        "table_row",
        "prose",
    ]
    assert streams[0].text == "第一段连续正文内容 第二段继续正文内容"
    assert streams[1].text == "独立表格行内容"
    assert streams[2].text == "表格之后正文内容"


def test_prose_stream_scope_skips_tables_without_joining_across_them() -> None:
    source = (
        "表格之前第一段正文\n\n表格之前第二段正文\n\n"
        "<table><tr><td>独立表格行内容</td></tr></table>\n\n"
        "表格之后正文内容"
    )
    parsed = parse_structured_blocks(source, min_match_chars=1)
    source_ids = {
        block.source_block_index: f"d0001-s{block.source_block_index:05d}"
        for block in parsed.source_blocks
    }

    streams = build_local_streams(
        "d0001", source, parsed, source_ids, stream_scope="prose"
    )

    assert [stream.unit_kind for stream in streams] == ["prose", "prose"]
    assert [stream.text for stream in streams] == [
        "表格之前第一段正文 表格之前第二段正文",
        "表格之后正文内容",
    ]


def test_high_frequency_seeds_are_context_refined_without_cartesian_materialization() -> None:
    streams = (_stream("d0001", "甲" * 100, 0), _stream("d0002", "甲" * 100, 1))
    regions, stats = find_reuse_regions(
        streams,
        _config(max_seed_pair_product_per_key=4),
    )
    repeated_regions, repeated_stats = find_reuse_regions(
        streams,
        _config(max_seed_pair_product_per_key=4),
    )

    assert regions == repeated_regions
    assert stats == repeated_stats
    assert stats.seed_pair_upper_bound > stats.seed_pairs_emitted
    assert stats.context_seed_pair_upper_bound > 0
    assert stats.common_seed_keys > 0
    assert stats.common_seed_occurrences > 0

    fingerprints = tuple(
        fingerprint_text(
            stream.text,
            kgram_chars=4,
            window_hashes=3,
        )
        for stream in streams
    )
    emitted, _seed_stats, common = _pair_seeds(
        streams,
        fingerprints,
        _config(max_seed_pair_product_per_key=4),
        lambda: None,
    )
    assert common
    assert all(
        pair.left not in common and pair.right not in common for pair in emitted
    )


def test_indexed_seed_chaining_matches_the_small_brute_force_definition() -> None:
    generator = random.Random(20260816)
    config = _config(max_seed_gap_chars=20, max_diagonal_drift_chars=5)
    for _ in range(20):
        pairs = []
        for selected_index in range(40):
            left_offset = generator.randrange(0, 100)
            right_offset = generator.randrange(0, 100)
            pairs.append(
                SeedPair(
                    Anchor("d0001", 0, selected_index, left_offset, selected_index),
                    Anchor("d0002", 1, selected_index, right_offset, selected_index),
                )
            )

        indexed = _chain_pairs(pairs, config, lambda: None)
        brute = _brute_chain_pairs(pairs, config)

        assert [chain.pairs for chain in indexed] == brute


def test_dominance_keeps_a_contained_region_with_a_better_metric() -> None:
    regions = [
        ReuseRegion(0, 1, 0, 20, 0, 20, "甲" * 20, "乙" * 20, 4, 0.2, ()),
        ReuseRegion(0, 1, 5, 15, 5, 15, "甲" * 10, "乙" * 10, 1, 0.1, ()),
        ReuseRegion(0, 1, 6, 14, 6, 14, "甲" * 8, "乙" * 8, 3, 0.3, ()),
    ]

    kept, dominated = _remove_dominated(regions)

    assert [(region.left_start, region.left_end) for region in kept] == [
        (0, 20),
        (5, 15),
    ]
    assert dominated == 1


def test_indexed_dominance_matches_the_global_scan_definition() -> None:
    generator = random.Random(20260819)
    regions = []
    for _ in range(500):
        left_stream = generator.randrange(10)
        right_stream = generator.randrange(10, 20)
        left_start = generator.randrange(100)
        right_start = generator.randrange(100)
        left_length = generator.randrange(8, 40)
        right_length = generator.randrange(8, 40)
        edit_ratio = generator.randrange(5) / 20
        regions.append(
            ReuseRegion(
                left_stream,
                right_stream,
                left_start,
                left_start + left_length,
                right_start,
                right_start + right_length,
                "甲" * left_length,
                "乙" * right_length,
                1,
                edit_ratio,
                (),
            )
        )

    indexed = _remove_dominated(regions)
    global_scan = _global_scan_remove_dominated(regions)

    assert indexed == global_scan


def _global_scan_remove_dominated(
    regions: list[ReuseRegion],
) -> tuple[list[ReuseRegion], int]:
    ordered = sorted(
        regions,
        key=lambda value: (
            -(len(value.left_text) + len(value.right_text)),
            value.edit_ratio,
            value.left_stream,
            value.left_start,
            value.right_stream,
            value.right_start,
        ),
    )
    kept: list[ReuseRegion] = []
    for region in ordered:
        if any(
            existing.left_stream == region.left_stream
            and existing.right_stream == region.right_stream
            and existing.left_start <= region.left_start
            and existing.left_end >= region.left_end
            and existing.right_start <= region.right_start
            and existing.right_end >= region.right_end
            and existing.edit_ratio <= region.edit_ratio
            for existing in kept
        ):
            continue
        kept.append(region)
    kept.sort(
        key=lambda value: (
            value.left_stream,
            value.left_start,
            value.right_stream,
            value.right_start,
        )
    )
    return kept, len(regions) - len(kept)


def _brute_chain_pairs(
    pairs: list[SeedPair], config: LocalReuseConfig
) -> list[list[SeedPair]]:
    chains: list[list[SeedPair]] = []
    for pair in sorted(
        pairs,
        key=lambda value: (value.left.offset, value.right.offset),
    ):
        best_index: int | None = None
        best_gap: int | None = None
        for chain_index, chain in enumerate(chains):
            previous = chain[-1]
            left_gap = pair.left.offset - previous.left.offset
            right_gap = pair.right.offset - previous.right.offset
            drift = abs(
                (pair.right.offset - pair.left.offset)
                - (previous.right.offset - previous.left.offset)
            )
            if (
                left_gap <= 0
                or right_gap <= 0
                or left_gap > config.max_seed_gap_chars
                or right_gap > config.max_seed_gap_chars
                or drift > config.max_diagonal_drift_chars
            ):
                continue
            gap = left_gap + right_gap
            if best_gap is None or gap < best_gap:
                best_index = chain_index
                best_gap = gap
        if best_index is None:
            chains.append([pair])
        else:
            chains[best_index].append(pair)
    return chains


def _prepare_local_pipeline_case(tmp_path, monkeypatch, run_id: str):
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
        "项目说明开始\n\n共同条款要求供应商按时提交\n\n全部证明材料并承担相应责任\n\n项目说明结束",
        encoding="utf-8",
    )
    second.write_text(
        "其他说明开始\n\n共同条款要求供应商及时提交\n\n全部证明材料并承担相应责任\n\n其他说明结束",
        encoding="utf-8",
    )
    output = tmp_path / "experiments" / "results" / "local-reuse" / run_id
    documents = [InputDocument("d0001", first), InputDocument("d0002", second)]
    return documents, output


def test_prose_scope_pipeline_keeps_table_context_without_table_matches(
    tmp_path, monkeypatch
) -> None:
    documents, output = _prepare_local_pipeline_case(
        tmp_path, monkeypatch, "prose-scope-v1"
    )
    for index, document in enumerate(documents):
        document.path.write_text(
            "共同正文要求供应商提交完整证明材料并承担责任\n\n"
            "<table><tr><td>共同表格局部内容需要继续查重</td></tr></table>\n\n"
            f"各自正文结尾{index}",
            encoding="utf-8",
        )

    summary = run_compare(
        documents,
        output,
        case_id="synthetic-2",
        comparison_id="cmp-prose-scope",
        limits=RunLimits(),
        algorithm=_config(stream_scope="prose"),
        preprocessing_profile="none",
    )

    assert summary.status == "completed"
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["config"]["algorithm"]["stream_scope"] == "prose"
    connection = sqlite3.connect(output / "result.sqlite3")
    try:
        occurrence_kinds = {
            row[0]
            for row in connection.execute(
                """
                SELECT DISTINCT sb.block_kind
                FROM occurrences o
                JOIN source_blocks sb ON sb.source_block_id = o.source_block_id
                """
            )
        }
        table_contexts = connection.execute(
            """
            SELECT COUNT(*)
            FROM source_blocks
            WHERE block_kind IN ('html_table', 'html_table_recovered', 'pipe_table')
            """
        ).fetchone()[0]
    finally:
        connection.close()
    assert occurrence_kinds == {"prose"}
    assert table_contexts == 2


def test_local_reuse_pipeline_writes_alignment_evidence(tmp_path, monkeypatch) -> None:
    documents, output = _prepare_local_pipeline_case(
        tmp_path, monkeypatch, "synthetic-v1"
    )

    summary = run_compare(
        documents,
        output,
        case_id="synthetic-2",
        comparison_id="cmp-synthetic-2",
        limits=RunLimits(),
        algorithm=_config(),
        preprocessing_profile="none",
    )

    assert summary.status == "completed"
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["algorithm"]["id"] == "local-reuse"
    assert manifest["algorithm"]["components"] == {
        "normalizer": "legacy-whitespace-v1",
        "text_stream": "structured-continuous-v2",
        "fingerprint": "robust-winnowing-64-v1",
        "verifier": "banded-local-edit-v1",
        "grouping": "maximal-matching-star-v2",
    }
    assert manifest["config"]["algorithm"] == _config().as_manifest()
    assert "seed_pair_upper_bound" in manifest["counts"]
    assert "context_seed_pair_upper_bound" in manifest["counts"]
    assert "seed_pairs_emitted" in manifest["counts"]
    assert manifest["counts"]["alignment_cells"] > 0
    assert manifest["counts"]["alignments_started"] == manifest["counts"][
        "alignments_completed"
    ]
    assert "overlapping_regions" in manifest["counts"]
    assert set(manifest["component_seconds"]) == {
        "stream_building",
        "fingerprinting",
        "seed_pairing",
        "seed_chaining",
        "alignment",
        "region_filtering",
    }

    structured_output = (
        tmp_path
        / "experiments"
        / "results"
        / "structured-simhash"
        / "synthetic-v1"
    )
    run_compare(
        documents,
        structured_output,
        case_id="synthetic-2",
        comparison_id="cmp-synthetic-2",
        limits=RunLimits(),
        algorithm=StructuredSimHashConfig(),
        preprocessing_profile="none",
    )
    catalog = ResultCatalog(tmp_path / "experiments" / "results")
    assert {
        record["algorithm_id"]
        for record in catalog.comparison_runs("local-reuse:synthetic-v1")
    } == {"local-reuse", "structured-simhash"}
    safe_manifest = catalog.read_safe_manifest("local-reuse:synthetic-v1")
    assert safe_manifest["counts"]["alignment_cells"] > 0
    assert "seed_pairing" in safe_manifest["component_seconds"]

    reader = ResultReader(output / "result.sqlite3")
    try:
        assert reader.counts()["similar_groups"] >= 1
        page = reader.fetch_group_page("similar")
        detail = reader.fetch_group_detail("similar", page["items"][0]["group_id"])
        edge = detail["evidence_edges"][0]
        assert edge["primary_metric"] == "edit_ratio"
        assert edge["metric_label"] == "编辑比例"
        assert edge["evidence_type"] == "alignment_evidence"
        assert edge["alignment_ops"]
        assert any(operation["op"] == "replace" for operation in edge["alignment_ops"])
        assert all(
            occurrence["source_spans"]
            for occurrence in detail["occurrences"]
        )
    finally:
        reader.close()

    viewer = ViewerQueries(output / "result.sqlite3")
    try:
        page = viewer.fetch_group_page("similar", page_size=20)
        detail = viewer.fetch_group_detail("similar", page["items"][0]["group_id"])
        occurrence = detail["occurrences"][0]
        context = viewer.fetch_context(
            occurrence["document_id"],
            occurrence["source_block_index"],
            occurrence_id=occurrence["occurrence_id"],
        )
        assert len(context["target_block_indexes"]) >= 2
        assert any(block["is_target"] for block in context["blocks"])
    finally:
        viewer.close()

    connection = sqlite3.connect(output / "result.sqlite3")
    try:
        replacement = connection.execute(
            "SELECT edge_id, ordinal FROM alignment_ops WHERE op = 'replace' LIMIT 1"
        ).fetchone()
        assert replacement is not None
        connection.execute(
            "UPDATE alignment_ops SET op = 'equal' WHERE edge_id = ? AND ordinal = ?",
            replacement,
        )
        with pytest.raises(ResultInvariantError, match="equal alignment"):
            validate_local_reuse(connection)
        connection.execute(
            "UPDATE alignment_ops SET op = 'replace' WHERE edge_id = ? AND ordinal = ?",
            replacement,
        )
        connection.execute("UPDATE evidence_edges SET threshold = 0.3")
        with pytest.raises(ResultInvariantError, match="threshold"):
            validate_local_reuse(connection, expected_threshold=0.25)
    finally:
        connection.close()


def test_local_reuse_failure_publishes_safe_alignment_progress(
    tmp_path, monkeypatch
) -> None:
    documents, output = _prepare_local_pipeline_case(
        tmp_path, monkeypatch, "failure-v1"
    )

    def fail_alignment(*_args, on_cells, **_kwargs):
        on_cells(321)
        raise BudgetExceededError("synthetic alignment deadline")

    monkeypatch.setattr("govdoc_compare.local_reuse.align_local", fail_alignment)

    with pytest.raises(BudgetExceededError, match="synthetic alignment deadline"):
        run_compare(
            documents,
            output,
            case_id="synthetic-failure",
            comparison_id="cmp-synthetic-failure",
            limits=RunLimits(),
            algorithm=_config(),
            preprocessing_profile="none",
        )

    assert sorted(path.name for path in output.iterdir()) == ["failure.json"]
    failure_text = (output / "failure.json").read_text(encoding="utf-8")
    failure = json.loads(failure_text)
    assert failure["schema_version"] == 3
    assert failure["stage"] == "matching"
    assert failure["counts"]["alignments_started"] == 1
    assert failure["counts"]["alignment_cells"] == 321
    assert failure["counts"]["current_alignment_cells"] == 321
    assert failure["counts"]["current_alignment_left_chars"] > 0
    assert failure["component_seconds"]["alignment"] >= 0
    assert "共同条款" not in failure_text
    assert "first.md" not in failure_text
