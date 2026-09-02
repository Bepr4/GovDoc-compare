from mdpolish import DocumentSnapshot, Pipeline, RunStatus

from govdoc_compare.preprocessing.modifiers import build_m05_modifier


def test_m05_metadata_and_atomic_pair_edit() -> None:
    modifier = build_m05_modifier()
    snapshot = DocumentSnapshot('<div align="center">正文</div>')

    proposals = modifier.propose(snapshot)

    assert modifier.modifier_id == "govdoc.unwrap_center_div"
    assert modifier.version == "1.0.0"
    assert modifier.parameters
    assert modifier.applicability
    assert isinstance(proposals, tuple)
    assert len(proposals) == 1
    assert proposals[0].snapshot_sha256 == snapshot.sha256
    assert len(proposals[0].edits) == 2
    assert [edit.expected_text for edit in proposals[0].edits] == [
        '<div align="center">',
        "</div>",
    ]
    assert all(
        edit.snapshot_sha256 == snapshot.sha256
        and snapshot.markdown[edit.span.start : edit.span.end] == edit.expected_text
        for edit in proposals[0].edits
    )


def test_m05_uses_stack_pairing_and_preserves_inner_content() -> None:
    source = '<div align="center">\r\n<div>内部</div>\r\n</div>\r\n'
    expected = "\r\n<div>内部</div>\r\n\r\n"

    result = Pipeline((build_m05_modifier(),)).transform(source)

    assert result.status is RunStatus.SUCCESS
    assert result.output_markdown == expected
    assert len(result.changes) == 2
    assert result.changes[0].proposal_ref == result.changes[1].proposal_ref
    assert Pipeline((build_m05_modifier(),)).transform(expected).changes == ()


def test_m05_preserves_unsupported_unbalanced_and_protected_divs() -> None:
    cases = (
        '<div class="x" align="center">正文</div>',
        '<DIV align="center">正文</DIV>',
        '<div align="center">未闭合',
        '<div align="center"><div title="损坏>正文</div>',
        '<div align="center">\n```html\n<div>代码</div>\n```\n</div>',
        '`<div align="center">正文</div>`',
        '<!-- <div align="center">正文</div> -->',
    )
    for source in cases:
        assert Pipeline((build_m05_modifier(),)).transform(source).output_markdown == source
    assert build_m05_modifier().propose(DocumentSnapshot("")) == ()
