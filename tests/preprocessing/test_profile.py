from __future__ import annotations

from mdpolish import RunStatus

from govdoc_compare.preprocessing.profile import build_pipeline

def test_pipeline_preserves_clean_markdown_and_has_fixed_modifier_order() -> None:
    markdown = "第一行\r\n\r\n第二行\r\n"

    result = build_pipeline().transform(markdown)

    assert result.status is RunStatus.SUCCESS
    assert result.output_markdown == markdown
    assert tuple(modifier.modifier_id for modifier in result.modifiers) == (
        "govdoc.unwrap_center_div",
        "govdoc.remove_known_template_pollution",
        "govdoc.remove_repeated_latex_visual",
        "govdoc.remove_visual_fill",
        "govdoc.remove_low_diversity_cycle",
        "govdoc.remove_repeated_html_table_rows",
        "govdoc.remove_high_confidence_toc_blocks",
        "govdoc.unescape_plain_punctuation",
        "govdoc.unescape_hyphen",
    )
    assert tuple(modifier.version for modifier in result.modifiers) == (
        "1.0.0",
        "2.0.0",
        "2.0.0",
        "2.0.0",
        "2.0.0",
        "1.0.0",
        "1.0.0",
        "1.0.0",
        "1.0.0",
    )
    assert result.changes == ()


def test_pipeline_combines_nine_core_modifiers_and_is_idempotent() -> None:
    repeated_row = "<tr><td>" + "表格" * 25 + "</td></tr>"
    source = (
        '<div align="center">The steps are:</div>\r\n'
        + r"\rightarrow " * 50
        + "\r\n"
        + "." * 500
        + "\r\n"
        + "甲乙" * 250
        + "\r\n"
        + "<table>\r\n"
        + (repeated_row + "\r\n") * 10
        + "</table>\r\n"
        + "# 目录\r\n"
        + "投标函......1\r\n"
        + "资格文件......2\r\n"
        + "技术方案......3\r\n"
        + "代号 A\\~1\r\n"
        "编号 A\\-1\r\n"
    )
    expected = (
        "\r\n"
        "\r\n"
        "\r\n"
        "\r\n"
        + "<table>\r\n"
        + repeated_row
        + "\r\n\r\n</table>\r\n"
        + "\r\n"
        + "代号 A~1\r\n"
        "编号 A-1\r\n"
    )

    result = build_pipeline().transform(source)

    assert result.status is RunStatus.SUCCESS
    assert result.output_markdown == expected
    assert tuple(dict.fromkeys(change.modifier_id for change in result.changes)) == (
        "govdoc.unwrap_center_div",
        "govdoc.remove_known_template_pollution",
        "govdoc.remove_repeated_latex_visual",
        "govdoc.remove_visual_fill",
        "govdoc.remove_low_diversity_cycle",
        "govdoc.remove_repeated_html_table_rows",
        "govdoc.remove_high_confidence_toc_blocks",
        "govdoc.unescape_plain_punctuation",
        "govdoc.unescape_hyphen",
    )
    rerun = build_pipeline().transform(expected)
    assert rerun.status is RunStatus.SUCCESS
    assert rerun.changes == ()
    assert rerun.residual_proposals == ()


def test_pipeline_preserves_inputs_only_targeted_by_retained_inactive_modifiers() -> None:
    source = (
        "#  \n"
        "#标题\n"
        "[目录](#_Toc123)\n"
        "<tr></tr>\n"
        "<table><tr></tr><tr><td>甲</td></tr></table>\n"
        "正文\u00a0分隔\u200b\n"
        "# ![虚构图片](images/example.png)\n"
    )

    result = build_pipeline().transform(source)

    assert result.status is RunStatus.SUCCESS
    assert result.output_markdown == source
    assert result.changes == ()
    assert result.residual_proposals == ()


