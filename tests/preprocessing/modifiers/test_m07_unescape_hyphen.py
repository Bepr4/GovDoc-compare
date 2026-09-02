from mdpolish import DocumentSnapshot, Pipeline, RunStatus

from govdoc_compare.preprocessing.modifiers import build_m07_modifier


def test_m07_metadata_and_exact_replacements() -> None:
    modifier = build_m07_modifier()
    snapshot = DocumentSnapshot("A\\-1 与 甲\\-2")

    proposals = modifier.propose(snapshot)

    assert modifier.modifier_id == "govdoc.unescape_hyphen"
    assert modifier.version == "1.0.0"
    assert modifier.parameters
    assert modifier.applicability
    assert isinstance(proposals, tuple)
    assert [edit.expected_text for proposal in proposals for edit in proposal.edits] == [r"\-", r"\-"]
    assert all(proposal.snapshot_sha256 == snapshot.sha256 for proposal in proposals)
    assert all(
        edit.snapshot_sha256 == snapshot.sha256
        and snapshot.markdown[edit.span.start : edit.span.end] == edit.expected_text
        for proposal in proposals
        for edit in proposal.edits
    )


def test_m07_unescapes_only_alphanumeric_visible_text() -> None:
    source = "A\\-1\r\n甲\\-2\r普通 \\- 项\n"
    expected = "A-1\r\n甲-2\r普通 \\- 项\n"

    result = Pipeline((build_m07_modifier(),)).transform(source)

    assert result.status is RunStatus.SUCCESS
    assert result.output_markdown == expected
    assert len(result.changes) == 2
    assert Pipeline((build_m07_modifier(),)).transform(expected).changes == ()


def test_m07_preserves_structural_and_malformed_contexts() -> None:
    source = (
        "`A\\-1` $A\\-1$ $$B\\-2$$ \\(C\\-3\\) \\[D\\-4\\]\n"
        '<span data-id="A\\-1">内容</span> [链接](path/A\\-1.png)\n'
        "<table>\n<tr><td>A\\-1</td></tr>\n</table>\n"
        "```\nA\\-1\n```\n    A\\-1\n<!-- A\\-1 -->\n"
        "$未闭合 A\\-1\n"
    )

    assert Pipeline((build_m07_modifier(),)).transform(source).output_markdown == source
    assert build_m07_modifier().propose(DocumentSnapshot("")) == ()
