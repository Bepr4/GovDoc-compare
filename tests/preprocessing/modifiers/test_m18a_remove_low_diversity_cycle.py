from __future__ import annotations

from mdpolish import DocumentSnapshot, Pipeline, RunStatus

from govdoc_compare.preprocessing.modifiers import build_m18a_modifier


def test_m18a_metadata_and_exact_line_deletion() -> None:
    modifier = build_m18a_modifier()
    source = "### " + "甲乙" * 250 + "\r\n"
    snapshot = DocumentSnapshot(source)

    proposals = modifier.propose(snapshot)

    assert modifier.modifier_id == "govdoc.remove_low_diversity_cycle"
    assert modifier.version == "2.0.0"
    assert modifier.parameters
    assert modifier.applicability
    assert isinstance(proposals, tuple)
    assert len(proposals) == 1
    edit = proposals[0].edits[0]
    assert edit.expected_text == source.removesuffix("\r\n")
    assert edit.snapshot_sha256 == snapshot.sha256

    result = Pipeline((modifier,)).transform(source)

    assert result.status is RunStatus.SUCCESS
    assert result.output_markdown == "\r\n"
    assert Pipeline((build_m18a_modifier(),)).transform(result.output_markdown).changes == ()


def test_m18a_enforces_span_and_unit_bounds() -> None:
    unit_20 = "abcdefghijklmnopqrst"
    unit_21 = "abcdefghijklmnopqrstu"
    source = (
        "甲" * 499
        + "\n"
        + "正文内容不是循环。" * 40
        + "\n"
        + "；".join(f"第{index}项包含不同编号和正文" for index in range(80))
        + "\n"
        + "正文" * 14
        + "甲" * 500
        + "\n"
        + unit_21 * 24
        + "\n"
    )

    result = Pipeline((build_m18a_modifier(),)).transform(source)

    assert result.status is RunStatus.SUCCESS
    assert result.output_markdown == (
        "甲" * 499
        + "\n"
        + "正文内容不是循环。" * 40
        + "\n"
        + "；".join(f"第{index}项包含不同编号和正文" for index in range(80))
        + "\n"
        + "正文" * 14
        + "\n"
        + unit_21 * 24
        + "\n"
    )
    assert len(result.changes) == 1

    positive = unit_20 * 25 + "\n" + "正文" * 15 + "甲" * 570 + "\n"
    positive_result = Pipeline((build_m18a_modifier(),)).transform(positive)

    assert positive_result.status is RunStatus.SUCCESS
    assert positive_result.output_markdown == "\n" + "正文" * 15 + "\n"
    assert len(positive_result.changes) == 2


def test_m18a_preserves_protected_contexts() -> None:
    cycle = "甲乙" * 250
    source = (
        f"`{cycle}`\n"
        f"[{cycle}](target)\n"
        f"![{cycle}](image.png)\n"
        f"| {cycle} |\n"
        f"<span>{cycle}</span>\n"
        f"> {cycle}\n"
        f"```\n{cycle}\n```\n"
        f"<table>\n<tr><td>{cycle}</td></tr>\n</table>\n"
    )

    result = Pipeline((build_m18a_modifier(),)).transform(source)

    assert result.status is RunStatus.SUCCESS
    assert result.output_markdown == source
    assert result.changes == ()
    assert build_m18a_modifier().propose(DocumentSnapshot("")) == ()


def test_m18a_handles_very_long_line_deterministically() -> None:
    source = "甲" * 300_000 + "\n"

    first = Pipeline((build_m18a_modifier(),)).transform(source)
    second = Pipeline((build_m18a_modifier(),)).transform(source)

    assert first.status is RunStatus.SUCCESS
    assert first.output_markdown == "\n"
    assert second.output_markdown == first.output_markdown
    assert len(first.changes) == len(second.changes) == 1
