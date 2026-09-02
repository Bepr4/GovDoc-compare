from mdpolish import DocumentSnapshot, Pipeline, RunStatus

from govdoc_compare.preprocessing.modifiers import (
    build_m07_modifier,
    build_m18a_modifier,
    build_m19_modifier,
)


def test_m19_metadata_and_one_proposal_per_token() -> None:
    modifier = build_m19_modifier()
    snapshot = DocumentSnapshot(r"甲\~乙 A\#1 X\*Y")

    proposals = modifier.propose(snapshot)

    assert modifier.modifier_id == "govdoc.unescape_plain_punctuation"
    assert modifier.version == "1.0.0"
    assert dict(modifier.parameters) == {
        "replacements": ((r"\#", "#"), (r"\*", "*"), (r"\~", "~")),
        "backslash_run_length": 1,
        "left_character": "str.isalnum",
        "right_character": "str.isalnum",
        "asterisk_total_per_line": 1,
        "unescaped_pipe_line_policy": "preserve",
        "html_table_policy": "preserve_block",
        "protected_contexts": (
            "code",
            "html_comment",
            "html_tag",
            "link_or_image_destination",
            "math",
        ),
        "malformed_context_policy": "preserve_line_candidates",
    }
    assert modifier.applicability
    assert isinstance(proposals, tuple)
    assert [
        edit.expected_text for proposal in proposals for edit in proposal.edits
    ] == [r"\~", r"\#", r"\*"]
    assert [
        edit.replacement for proposal in proposals for edit in proposal.edits
    ] == ["~", "#", "*"]
    assert all(proposal.snapshot_sha256 == snapshot.sha256 for proposal in proposals)
    assert all(
        edit.snapshot_sha256 == snapshot.sha256
        and snapshot.markdown[edit.span.start : edit.span.end] == edit.expected_text
        for proposal in proposals
        for edit in proposal.edits
    )


def test_m19_unescapes_supported_visible_text_and_preserves_line_endings() -> None:
    source = "甲\\~乙\r\nA\\#1\rX\\*2\n"
    expected = "甲~乙\r\nA#1\rX*2\n"

    result = Pipeline((build_m19_modifier(),)).transform(source)

    assert result.status is RunStatus.SUCCESS
    assert result.output_markdown == expected
    assert len(result.changes) == 3
    rerun = Pipeline((build_m19_modifier(),)).transform(expected)
    assert rerun.status is RunStatus.SUCCESS
    assert rerun.changes == ()
    assert rerun.residual_proposals == ()


def test_m19_preserves_structural_unsupported_and_ambiguous_forms() -> None:
    source = (
        "\\#标题\n"
        "项 \\* 内容\n"
        "甲\\*乙 丙*丁\n"
        "甲\\*乙 丙\\*丁\n"
        "甲\\~\\~乙\n"
        "甲\\\\~乙\n"
        "甲\\%乙\n"
        "路径 C:\\\\temp\n"
        "A\\-1\n"
        "甲\\#\n"
        "\\~乙\n"
    )

    result = Pipeline((build_m19_modifier(),)).transform(source)

    assert result.status is RunStatus.SUCCESS
    assert result.output_markdown == source
    assert result.changes == ()
    assert build_m19_modifier().propose(DocumentSnapshot("")) == ()


def test_m19_preserves_protected_and_malformed_contexts() -> None:
    source = (
        "`甲\\~乙` $A\\#1$ $$B\\*2$$ \\(C\\~3\\) \\[D\\#4\\]\n"
        '<span data-id="A\\#1">内容</span>\n'
        "[链接](path/A\\#1.png)\n"
        "| 甲\\~乙 |\n"
        "<table>\n<tr><td>A\\#1</td></tr>\n</table>\n"
        "```\nA\\~1\n```\n"
        "    A\\#1\n"
        "<!-- A\\*1 -->\n"
        "$未闭合 A\\~1\n"
        "<span 未闭合 A\\#1\n"
        "[链接](未闭合 A\\*1\n"
    )

    result = Pipeline((build_m19_modifier(),)).transform(source)

    assert result.status is RunStatus.SUCCESS
    assert result.output_markdown == source
    assert result.changes == ()


def test_m19_changes_visible_link_label_but_preserves_destination() -> None:
    source = "[甲\\~乙](path/A\\#1.png)\r\n"
    expected = "[甲~乙](path/A\\#1.png)\r\n"

    result = Pipeline((build_m19_modifier(),)).transform(source)

    assert result.status is RunStatus.SUCCESS
    assert result.output_markdown == expected
    assert len(result.changes) == 1


def test_m19_runs_after_pollution_deletion_and_before_m07() -> None:
    source = r"A\~B" * 150 + "\r\n普通 A\\#1 与 A\\-2\r\n"
    expected = "\r\n普通 A#1 与 A-2\r\n"

    result = Pipeline(
        (
            build_m18a_modifier(),
            build_m19_modifier(),
            build_m07_modifier(),
        )
    ).transform(source)

    assert result.status is RunStatus.SUCCESS
    assert result.output_markdown == expected
    assert tuple(change.modifier_id for change in result.changes) == (
        "govdoc.remove_low_diversity_cycle",
        "govdoc.unescape_plain_punctuation",
        "govdoc.unescape_hyphen",
    )
    rerun = Pipeline(
        (
            build_m18a_modifier(),
            build_m19_modifier(),
            build_m07_modifier(),
        )
    ).transform(expected)
    assert rerun.status is RunStatus.SUCCESS
    assert rerun.changes == ()
    assert rerun.residual_proposals == ()
