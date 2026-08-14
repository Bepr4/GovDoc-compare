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
    assert result.html_table_recovered_blocks == 0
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


def test_empty_html_row_is_skipped_without_rejecting_the_table() -> None:
    source = (
        "<table><tr>   </tr>"
        "<tr><td>有效表格内容足够匹配</td></tr></table>"
    )

    result = parse_structured_blocks(source)

    assert result.source_blocks[0].block_kind == "html_table"
    assert [unit.display_text for unit in result.match_units] == [
        "有效表格内容足够匹配"
    ]
    assert result.skipped_empty_table_rows == 1
    assert result.table_parse_failed_blocks == 0


def test_missing_cell_and_row_end_tags_are_recovered_at_explicit_boundaries() -> None:
    source = (
        "<table><tr><td>第一列内容足够<td>第二列内容足够"
        "<tr><td>下一行完整内容足够</td></tr></table>"
    )

    result = parse_structured_blocks(source)

    assert result.source_blocks[0].block_kind == "html_table_recovered"
    assert [unit.display_text for unit in result.match_units] == [
        "第一列内容足够 第二列内容足够",
        "下一行完整内容足够",
    ]
    assert result.html_table_recovered_blocks == 1
    assert result.implicitly_closed_table_rows == 1
    first_span = result.match_units[0].source_spans[0]
    assert (
        source[first_span.start : first_span.end]
        == "<tr><td>第一列内容足够<td>第二列内容足够"
    )
    assert all(
        source[unit.source_spans[0].start : unit.source_spans[0].end]
        for unit in result.match_units
    )


def test_html_without_explicit_row_boundary_remains_context_only() -> None:
    source = "<table><td>无法确定属于哪一行的内容</td></table>"

    result = parse_structured_blocks(source)

    assert result.source_blocks[0].block_kind == "table_parse_failed"
    assert result.match_units == ()
    assert result.table_parse_failed_blocks == 1
    assert result.unrecoverable_table_rows == 1


def test_ambiguous_fragment_does_not_discard_recoverable_rows() -> None:
    source = (
        "<table><td>没有显式行起点的内容</td>"
        "<tr><td>仍可确定归属的完整行内容</td></tr>"
    )

    result = parse_structured_blocks(source)

    assert result.source_blocks[0].block_kind == "html_table_recovered"
    assert [unit.display_text for unit in result.match_units] == [
        "仍可确定归属的完整行内容"
    ]
    assert result.table_parse_failed_blocks == 0
    assert result.html_table_recovered_blocks == 1
    assert result.unrecoverable_table_rows == 1


def test_malformed_html_table_does_not_swallow_the_next_table() -> None:
    malformed = "<table><tr><td>未闭合表格内容足够"
    valid = "<table><tr><td>下一张有效表格内容</td></tr></table>"
    source = f"{malformed}{valid}"

    result = parse_structured_blocks(source)

    assert [block.block_kind for block in result.source_blocks] == [
        "html_table_recovered",
        "html_table",
    ]
    assert result.source_blocks[0].raw_markdown == malformed
    assert result.source_blocks[1].raw_markdown == valid
    assert [unit.display_text for unit in result.match_units] == [
        "未闭合表格内容足够",
        "下一张有效表格内容",
    ]
    assert result.table_parse_failed_blocks == 0
    assert result.html_table_recovered_blocks == 1
    assert result.html_table_blocks == 1


def test_page_pattern_must_cover_the_whole_normalized_block() -> None:
    source = "第49页 共58页\n\n正文引用第49页 共58页中的要求"

    result = parse_structured_blocks(source)

    assert result.source_blocks[0].block_kind == "layout_noise"
    assert result.source_blocks[1].block_kind == "prose"
    assert [unit.display_text for unit in result.match_units] == [
        "正文引用第49页 共58页中的要求"
    ]
