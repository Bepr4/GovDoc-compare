from mdpolish import DocumentSnapshot, Pipeline, RunStatus

from govdoc_compare.preprocessing.modifiers import build_m18c_modifier


def test_m18c_metadata_and_exact_line_deletion() -> None:
    modifier = build_m18c_modifier()
    source = r"\rightarrow " * 50 + "\r\n"
    snapshot = DocumentSnapshot(source)

    proposals = modifier.propose(snapshot)

    assert modifier.modifier_id == "govdoc.remove_repeated_latex_visual"
    assert modifier.version == "2.0.0"
    assert modifier.parameters
    assert modifier.applicability
    assert isinstance(proposals, tuple)
    assert len(proposals) == 1
    assert proposals[0].edits[0].expected_text == source.removesuffix("\r\n")

    result = Pipeline((modifier,)).transform(source)

    assert result.status is RunStatus.SUCCESS
    assert result.output_markdown == "\r\n"
    assert Pipeline((build_m18c_modifier(),)).transform(result.output_markdown).changes == ()


def test_m18c_preserves_normal_formula_and_threshold_misses() -> None:
    unit_57 = r"\rightarrow " + "x" * 45
    unit_60 = r"\rightarrow " + "x" * 48
    unit_65 = r"\rightarrow " + "x" * 53
    source = (
        r"正常公式：A \rightarrow B"
        + "\n"
        + (r"\rightarrow " * 9)
        + "\n"
        + (r"\to" * 166)
        + "\n"
        + (unit_60 * 9)
        + "\n"
        + (unit_65 * 10)
        + "\n"
        + (r"\overline " * 60)
        + "\n"
    )

    result = Pipeline((build_m18c_modifier(),)).transform(source)

    assert result.status is RunStatus.SUCCESS
    assert result.output_markdown == source
    assert result.changes == ()

    exact_coverage = "正文" * 15 + unit_57 * 10 + "\n"
    exact_result = Pipeline((build_m18c_modifier(),)).transform(exact_coverage)

    assert exact_result.status is RunStatus.SUCCESS
    assert exact_result.output_markdown == "正文" * 15 + "\n"
    assert len(exact_result.changes) == 1


def test_m18c_preserves_protected_contexts_and_empty_input() -> None:
    cycle = r"\rightarrow " * 50
    source = (
        f"`{cycle}`\n"
        f"[{cycle}](target)\n"
        f"![{cycle}](image.png)\n"
        f"| {cycle} |\n"
        f"<span>{cycle}</span>\n"
        f"> {cycle}\n"
        f"```\n{cycle}\n```\n"
    )

    result = Pipeline((build_m18c_modifier(),)).transform(source)

    assert result.status is RunStatus.SUCCESS
    assert result.output_markdown == source
    assert result.changes == ()
    assert build_m18c_modifier().propose(DocumentSnapshot("")) == ()
