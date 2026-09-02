from __future__ import annotations

import pytest
from mdpolish import DocumentSnapshot, Modifier, apply_modifier_batch, validate_modifier_batch

from govdoc_compare.preprocessing.modifiers.m18a_remove_low_diversity_cycle import (
    build_m18a_modifier,
)
from govdoc_compare.preprocessing.modifiers.m18b_remove_visual_fill import (
    build_m18b_modifier,
)
from govdoc_compare.preprocessing.modifiers.m18c_remove_repeated_latex_visual import (
    build_m18c_modifier,
)
from govdoc_compare.preprocessing.modifiers._pollution_support import all_periodic_spans


def _apply(modifier: Modifier, source: str) -> tuple[str, tuple[object, ...], int]:
    snapshot = DocumentSnapshot(source)
    proposals = modifier.propose(snapshot)
    validate_modifier_batch(snapshot, proposals)
    applied = apply_modifier_batch(snapshot, proposals, modifier, 0)
    return applied.snapshot.markdown, proposals, len(applied.changes)


def test_m18a_v2_locally_deletes_low_coverage_span_and_preserves_body() -> None:
    modifier = build_m18a_modifier()
    prefix = "有效前文" * 40
    suffix = "有效后文" * 40
    source = prefix + "甲乙" * 250 + suffix + "\n"

    output, proposals, changes = _apply(modifier, source)

    assert modifier.version == "2.0.0"
    assert output == prefix + suffix + "\n"
    assert len(proposals) == 1
    assert len(proposals[0].edits) == 1
    assert "动作=局部删除" in proposals[0].reason
    assert changes == 1


def test_m18a_v2_removes_all_non_overlapping_spans_atomically() -> None:
    modifier = build_m18a_modifier()
    source = "前文" + "甲" * 500 + "中段正文" + "乙丙" * 250 + "后文\n"

    output, proposals, changes = _apply(modifier, source)

    assert output == "前文中段正文后文\n"
    assert len(proposals) == 1
    assert len(proposals[0].edits) == 2
    assert "区间数=2" in proposals[0].reason
    assert changes == 2


def test_m18a_v2_ordered_list_fragment_and_empty_body_remove_full_line() -> None:
    modifier = build_m18a_modifier()
    source = "1. " + "甲乙丙丁" * 125 + "甲乙\r\n"

    output, proposals, changes = _apply(modifier, source)

    assert output == "\r\n"
    assert len(proposals) == 1
    assert proposals[0].edits[0].expected_text == source.removesuffix("\r\n")
    assert "动作=整行删除" in proposals[0].reason
    assert changes == 1


def test_m18a_v2_threshold_and_meaningful_residue_boundaries() -> None:
    modifier = build_m18a_modifier()
    source = "甲" * 499 + "\n" + "123" + "乙" * 500 + "\n" + "。" + "丙" * 500 + "！\n"

    output, proposals, changes = _apply(modifier, source)

    assert output == "甲" * 499 + "\n123\n\n"
    assert len(proposals) == 2
    assert ["动作=局部删除" in item.reason for item in proposals] == [True, False]
    assert changes == 2


def test_m18b_v2_deletes_multiple_fill_spans_and_keeps_text() -> None:
    modifier = build_m18b_modifier()
    source = "开始" + "." * 500 + "正文" + "—" * 500 + "结束\n"

    output, proposals, changes = _apply(modifier, source)

    assert output == "开始正文结束\n"
    assert len(proposals) == 1
    assert len(proposals[0].edits) == 2
    assert changes == 2


def test_m18c_v2_enforces_span_and_repetition_thresholds() -> None:
    modifier = build_m18c_modifier()
    unit = r"\rightarrow "
    unit_60 = r"\rightarrow " + "x" * 48
    source = unit * 41 + "\n" + unit_60 * 9 + "\n" + "正文" + unit * 42 + "结尾\n"

    output, proposals, changes = _apply(modifier, source)

    assert output == unit * 41 + "\n" + unit_60 * 9 + "\n正文结尾\n"
    assert len(proposals) == 1
    assert changes == 1


def test_m18c_v2_accepts_exactly_ten_repetitions_at_500_characters() -> None:
    modifier = build_m18c_modifier()
    unit_50 = r"\rightarrow " + "x" * 38
    assert len(unit_50) == 50
    source = "正文" + unit_50 * 10 + "结尾\n"

    output, proposals, changes = _apply(modifier, source)

    assert output == "正文结尾\n"
    assert len(proposals) == 1
    assert changes == 1


def test_m18a_v2_enforces_unit_length_and_overlap_tie_break() -> None:
    unit_20 = "abcdefghijklmnopqrst"
    unit_21 = "abcdefghijklmnopqrstu"
    source = unit_20 * 25 + "\n" + unit_21 * 24 + "\n"

    output, proposals, changes = _apply(build_m18a_modifier(), source)
    selected = all_periodic_spans(
        "甲乙" * 250,
        minimum_unit_length=1,
        maximum_unit_length=20,
        minimum_repetitions=10,
        minimum_span_length=500,
    )

    assert output == "\n" + unit_21 * 24 + "\n"
    assert len(proposals) == 1
    assert changes == 1
    assert len(selected) == 1
    assert selected[0].unit_length == 2


@pytest.mark.parametrize(
    "wrapper",
    (
        "`{cycle}`\n",
        "[{cycle}](target)\n",
        "![{cycle}](image.png)\n",
        "| {cycle} |\n",
        "<span>{cycle}</span>\n",
        "> {cycle}\n",
        "    {cycle}\n",
        "<!-- {cycle} -->\n",
        "<table>\n<tr><td>{cycle}</td></tr>\n</table>\n",
    ),
)
def test_m18a_v2_preserves_protected_contexts(wrapper: str) -> None:
    source = wrapper.format(cycle="甲乙" * 250)

    output, proposals, changes = _apply(build_m18a_modifier(), source)

    assert output == source
    assert proposals == ()
    assert changes == 0


@pytest.mark.parametrize(
    "factory",
    (
        build_m18a_modifier,
        build_m18b_modifier,
        build_m18c_modifier,
    ),
)
def test_m18_v2_modifiers_are_idempotent(factory: object) -> None:
    modifier = factory()  # type: ignore[operator]
    if modifier.modifier_id.endswith("low_diversity_cycle"):
        source = "正文" + "甲" * 500 + "结尾\n"
    elif modifier.modifier_id.endswith("visual_fill"):
        source = "正文" + "." * 500 + "结尾\n"
    else:
        source = "正文" + r"\rightarrow " * 42 + "结尾\n"

    first, _, _ = _apply(modifier, source)
    second, proposals, changes = _apply(factory(), first)  # type: ignore[operator]

    assert second == first
    assert proposals == ()
    assert changes == 0


def test_m18a_v2_handles_very_long_line_deterministically() -> None:
    source = "甲" * 300_000 + "\n"

    first, first_proposals, _ = _apply(build_m18a_modifier(), source)
    second, second_proposals, _ = _apply(build_m18a_modifier(), source)

    assert first == second == "\n"
    assert len(first_proposals) == len(second_proposals) == 1
