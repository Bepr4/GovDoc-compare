from __future__ import annotations

from mdpolish import DocumentSnapshot, Modifier, Pipeline, ProposedChange, TextEdit, TextSpan
import pytest

from govdoc_compare.preprocessing.modifiers import build_m07_modifier
from govdoc_compare.preprocessing.source_map import (
    OriginalSpan,
    SourceMapError,
    build_source_map,
    validate_source_map,
)


def test_identity_map_has_one_segment() -> None:
    source = "甲乙\n"
    result = Pipeline(()).transform(source)

    source_map = build_source_map(source, result)

    assert len(source_map.segments) == 1
    assert source_map.project(0, len(source)) == (OriginalSpan(0, len(source)),)


def test_deletion_maps_one_prepared_span_to_disjoint_original_spans() -> None:
    source = "前文[删除]后文\n"
    start = source.index("[")
    end = source.index("]") + 1
    result = _pipeline_for_edit(source, start, end, "").transform(source)

    source_map = build_source_map(source, result)

    assert result.output_markdown == "前文后文\n"
    assert source_map.project(0, len(result.output_markdown or "")) == (
        OriginalSpan(0, start),
        OriginalSpan(end, len(source)),
    )


def test_narrow_unescape_maps_to_original_visible_character() -> None:
    source = "编号 A\\-1\n"
    result = Pipeline((build_m07_modifier(),)).transform(source)

    source_map = build_source_map(source, result)
    prepared_hyphen = (result.output_markdown or "").index("-")
    original_hyphen = source.index("-")

    assert source_map.project(prepared_hyphen, prepared_hyphen + 1) == (
        OriginalSpan(original_hyphen, original_hyphen + 1),
    )


def test_multiple_stages_replay_against_each_snapshot() -> None:
    source = "A[删]B\\-1"
    delete_start = source.index("[")
    delete_end = source.index("]") + 1
    result = Pipeline(
        (
            _modifier_for_edit(
                "test.delete",
                delete_start,
                delete_end,
                "",
                source[delete_start:delete_end],
            ),
            build_m07_modifier(),
        )
    ).transform(source)

    source_map = build_source_map(source, result)

    assert result.output_markdown == "AB-1"
    assert source_map.project(0, 4) == (
        OriginalSpan(0, 1),
        OriginalSpan(delete_end, delete_end + 1),
        OriginalSpan(source.index("-"), len(source)),
    )


def test_generated_replacement_is_rejected() -> None:
    source = "ABC"
    result = _pipeline_for_edit(source, 1, 2, "X").transform(source)

    with pytest.raises(SourceMapError, match="outside the approved deletion model"):
        build_source_map(source, result)


def test_validator_rejects_wrong_original() -> None:
    source = "正文\n"
    result = Pipeline(()).transform(source)
    source_map = build_source_map(source, result)

    with pytest.raises(SourceMapError, match="original digest"):
        validate_source_map(source_map, original="伪造\n", prepared=source)


def _pipeline_for_edit(
    source: str,
    start: int,
    end: int,
    replacement: str,
) -> Pipeline:
    return Pipeline(
        (_modifier_for_edit("test.edit", start, end, replacement, source[start:end]),)
    )


def _modifier_for_edit(
    modifier_id: str,
    start: int,
    end: int,
    replacement: str,
    expected_text: str,
) -> Modifier:
    def propose(snapshot: DocumentSnapshot) -> tuple[ProposedChange, ...]:
        if snapshot.markdown[start:end] != expected_text:
            return ()
        return (
            ProposedChange(
                snapshot_sha256=snapshot.sha256,
                reason="synthetic source-map edit",
                edits=(
                    TextEdit(
                        snapshot_sha256=snapshot.sha256,
                        span=TextSpan(start, end),
                        expected_text=expected_text,
                        replacement=replacement,
                    ),
                ),
            ),
        )

    return Modifier(
        modifier_id=modifier_id,
        version="1.0.0",
        parameters={},
        applicability="synthetic source-map test",
        propose=propose,
    )
