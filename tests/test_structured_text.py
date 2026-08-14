from __future__ import annotations

from govdoc_compare.structured_text import parse_structured_blocks


def test_html_table_is_one_source_block_and_rows_use_visible_content() -> None:
    table = (
        '<table border="1">\n\n'
        "<tr><th>项目名称</th><th>金额</th><th></th></tr>\n"
        "<tr><td>设备采购</td><td>12345</td><td>   </td></tr>\n"
        "</table>"
    )
    source = f"普通正文内容足够长\n\n{table}\n\n第 49 页 共 58 页\n\n短句"

    result = parse_structured_blocks(source)

    assert [block.block_kind for block in result.source_blocks] == [
        "prose",
        "html_table",
        "layout_noise",
        "prose",
    ]
    assert result.source_blocks[1].raw_markdown == table
    assert [unit.display_text for unit in result.match_units] == [
        "普通正文内容足够长",
        "设备采购 12345",
    ]
    assert [unit.unit_kind for unit in result.match_units] == [
        "prose",
        "table_row",
    ]
    assert result.match_units[1].source_block_index == 1
    assert result.match_units[1].source_unit_index == 1
    assert result.layout_noise_blocks == 1
    assert result.short_prose_blocks == 1
    assert result.short_table_rows == 1
    for unit in result.match_units:
        assert all(source[span.start : span.end] for span in unit.source_spans)


def test_all_match_units_use_the_same_eight_character_boundary() -> None:
    source = (
        "1234567\n\n12345678\n\n"
        "<table><tr><td>abcdefg</td></tr><tr><td>abcdefgh</td></tr></table>"
    )

    result = parse_structured_blocks(source)

    assert [unit.canonical_text for unit in result.match_units] == [
        "12345678",
        "abcdefgh",
    ]
    assert result.short_prose_blocks == 1
    assert result.short_table_rows == 1


def test_pipe_table_uses_row_content_and_retains_original_markdown() -> None:
    source = "| 项目名称 | 金额 |\n| --- | ---: |\n| 设备采购 | 12345 |"

    result = parse_structured_blocks(source)

    assert len(result.source_blocks) == 1
    assert result.source_blocks[0].block_kind == "pipe_table"
    assert result.source_blocks[0].raw_markdown == source
    assert [unit.display_text for unit in result.match_units] == [
        "设备采购 12345",
    ]
    assert result.pipe_table_blocks == 1
    assert result.short_table_rows == 1
    assert all(unit.unit_kind == "table_row" for unit in result.match_units)


def test_malformed_html_table_is_context_only_without_raw_fallback() -> None:
    source = "前文内容足够匹配\n\n<table><tr><td>未闭合表格"

    result = parse_structured_blocks(source)

    assert [block.block_kind for block in result.source_blocks] == [
        "prose",
        "table_parse_failed",
    ]
    assert [unit.display_text for unit in result.match_units] == ["前文内容足够匹配"]
    assert result.table_parse_failed_blocks == 1


def test_malformed_html_table_does_not_swallow_the_next_table() -> None:
    malformed = "<table><tr><td>未闭合表格内容足够"
    valid = "<table><tr><td>下一张有效表格内容</td></tr></table>"
    source = f"{malformed}{valid}"

    result = parse_structured_blocks(source)

    assert [block.block_kind for block in result.source_blocks] == [
        "table_parse_failed",
        "html_table",
    ]
    assert result.source_blocks[0].raw_markdown == malformed
    assert result.source_blocks[1].raw_markdown == valid
    assert [unit.display_text for unit in result.match_units] == ["下一张有效表格内容"]
    assert result.table_parse_failed_blocks == 1
    assert result.html_table_blocks == 1


def test_page_pattern_must_cover_the_whole_normalized_block() -> None:
    source = "第49页 共58页\n\n正文引用第49页 共58页中的要求"

    result = parse_structured_blocks(source)

    assert result.source_blocks[0].block_kind == "layout_noise"
    assert result.source_blocks[1].block_kind == "prose"
    assert [unit.display_text for unit in result.match_units] == [
        "正文引用第49页 共58页中的要求"
    ]
