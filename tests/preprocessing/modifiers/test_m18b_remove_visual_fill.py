from mdpolish import DocumentSnapshot, Pipeline, RunStatus

from govdoc_compare.preprocessing.modifiers import build_m18b_modifier


def test_m18b_metadata_and_exact_line_deletion() -> None:
    modifier = build_m18b_modifier()
    source = "- " + "." * 500 + "\r\n"
    snapshot = DocumentSnapshot(source)

    proposals = modifier.propose(snapshot)

    assert modifier.modifier_id == "govdoc.remove_visual_fill"
    assert modifier.version == "2.0.0"
    assert modifier.parameters
    assert modifier.applicability
    assert isinstance(proposals, tuple)
    assert len(proposals) == 1
    assert proposals[0].edits[0].expected_text == source.removesuffix("\r\n")

    result = Pipeline((modifier,)).transform(source)

    assert result.status is RunStatus.SUCCESS
    assert result.output_markdown == "\r\n"
    assert Pipeline((build_m18b_modifier(),)).transform(result.output_markdown).changes == ()


def test_m18b_preserves_short_low_coverage_and_unapproved_fill() -> None:
    source = (
        "." * 499
        + "\n"
        + "正文" * 14
        + "." * 500
        + "\n"
        + "目录......12\n"
        + "=" * 600
        + "\n"
    )

    result = Pipeline((build_m18b_modifier(),)).transform(source)

    assert result.status is RunStatus.SUCCESS
    assert result.output_markdown == (
        "." * 499
        + "\n"
        + "正文" * 14
        + "\n"
        + "目录......12\n"
        + "=" * 600
        + "\n"
    )
    assert len(result.changes) == 1

    exact_coverage = "正文" * 15 + "." * 570 + "\n"
    exact_result = Pipeline((build_m18b_modifier(),)).transform(exact_coverage)

    assert exact_result.status is RunStatus.SUCCESS
    assert exact_result.output_markdown == "正文" * 15 + "\n"
    assert len(exact_result.changes) == 1


def test_m18b_preserves_protected_contexts_and_empty_input() -> None:
    fill = "." * 500
    source = (
        f"`{fill}`\n"
        f"[{fill}](target)\n"
        f"| {fill} |\n"
        f"<span>{fill}</span>\n"
        f"> {fill}\n"
        f"```\n{fill}\n```\n"
    )

    result = Pipeline((build_m18b_modifier(),)).transform(source)

    assert result.status is RunStatus.SUCCESS
    assert result.output_markdown == source
    assert result.changes == ()
    assert build_m18b_modifier().propose(DocumentSnapshot("")) == ()
