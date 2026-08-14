"""Structure-aware Markdown blocks with table-row extraction."""

from __future__ import annotations

from collections.abc import Iterator
import html
import re

from govdoc_compare.models import (
    MatchUnit,
    SourceBlock,
    SourceSpan,
    StructuredParseResult,
)
from govdoc_compare.text import clean_markdown_line, normalize_text


_BLOCK_SEPARATOR_RE = re.compile(
    r"(?:\r\n|\r|\n)[^\S\r\n]*(?:(?:\r\n|\r|\n)[^\S\r\n]*)+"
)
_HTML_TABLE_START_RE = re.compile(r"<table\b[^>]*>", re.IGNORECASE)
_HTML_TABLE_END_RE = re.compile(r"</table\s*>", re.IGNORECASE)
_HTML_ROW_RE = re.compile(r"<tr\b[^>]*>(.*?)</tr\s*>", re.IGNORECASE | re.DOTALL)
_HTML_ROW_START_RE = re.compile(r"<tr\b", re.IGNORECASE)
_HTML_CELL_RE = re.compile(r"<t[dh]\b[^>]*>(.*?)</t[dh]\s*>", re.IGNORECASE | re.DOTALL)
_HTML_CELL_START_RE = re.compile(r"<t[dh]\b", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"<[^>]+>", re.DOTALL)
_PIPE_SEPARATOR_RE = re.compile(r"\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?")
_PAGE_LABEL_RE = re.compile(r"第\s*\d+\s*页\s*共\s*\d+\s*页")
_LINE_BREAK_CHARS = "\r\n\v\f\x1c\x1d\x1e\x85\u2028\u2029"


def parse_structured_blocks(
    source: str,
    *,
    min_match_chars: int = 8,
) -> StructuredParseResult:
    """Parse source once while separating raw context from eligible match units."""

    source_blocks: list[SourceBlock] = []
    match_units: list[MatchUnit] = []
    short_prose_blocks = 0
    short_table_rows = 0
    layout_noise_blocks = 0
    non_content_blocks = 0
    table_parse_failed_blocks = 0
    html_table_blocks = 0
    pipe_table_blocks = 0
    max_source_block_codepoints = 0

    for start, end, detected_kind in _iter_source_regions(source):
        raw_markdown = source[start:end]
        if not raw_markdown or not raw_markdown.strip():
            continue
        source_block_index = len(source_blocks)
        max_source_block_codepoints = max(
            max_source_block_codepoints, len(raw_markdown)
        )
        block_units: list[tuple[int, str, str, tuple[SourceSpan, ...]]] = []
        block_kind = detected_kind

        if detected_kind == "table_parse_failed":
            table_parse_failed_blocks += 1
        elif detected_kind == "html_table":
            rows = _parse_html_table_rows(raw_markdown, start)
            if rows is None:
                block_kind = "table_parse_failed"
                table_parse_failed_blocks += 1
            else:
                html_table_blocks += 1
                block_units = rows
        elif detected_kind == "pipe_table":
            rows = _parse_pipe_table_rows(raw_markdown, start)
            if rows is None:
                block_kind = "table_parse_failed"
                table_parse_failed_blocks += 1
            else:
                pipe_table_blocks += 1
                block_units = rows
        else:
            parsed = _parse_prose(raw_markdown, start)
            if parsed is None:
                block_kind = "non_content"
                non_content_blocks += 1
            else:
                display_text, spans = parsed
                if _PAGE_LABEL_RE.fullmatch(display_text):
                    block_kind = "layout_noise"
                    layout_noise_blocks += 1
                elif not any(character.isalnum() for character in display_text):
                    block_kind = "non_content"
                    non_content_blocks += 1
                elif len(display_text) < min_match_chars:
                    short_prose_blocks += 1
                else:
                    block_units = [(0, display_text, "prose", spans)]

        source_blocks.append(
            SourceBlock(
                source_block_index=source_block_index,
                block_kind=block_kind,
                raw_markdown=raw_markdown,
                source_span=SourceSpan(start, end),
            )
        )
        for source_unit_index, display_text, unit_kind, spans in block_units:
            canonical_text = normalize_text(display_text)
            if len(canonical_text) < min_match_chars:
                if unit_kind == "table_row":
                    short_table_rows += 1
                else:
                    short_prose_blocks += 1
                continue
            match_units.append(
                MatchUnit(
                    block_index=len(match_units),
                    source_block_index=source_block_index,
                    source_unit_index=source_unit_index,
                    unit_kind=unit_kind,
                    display_text=display_text,
                    canonical_text=canonical_text,
                    source_spans=spans,
                )
            )

    return StructuredParseResult(
        source_blocks=tuple(source_blocks),
        match_units=tuple(match_units),
        short_prose_blocks=short_prose_blocks,
        short_table_rows=short_table_rows,
        layout_noise_blocks=layout_noise_blocks,
        non_content_blocks=non_content_blocks,
        table_parse_failed_blocks=table_parse_failed_blocks,
        html_table_blocks=html_table_blocks,
        pipe_table_blocks=pipe_table_blocks,
        max_source_block_codepoints=max_source_block_codepoints,
    )


def _iter_source_regions(source: str) -> Iterator[tuple[int, int, str]]:
    cursor = 0
    while cursor < len(source):
        table_start = _HTML_TABLE_START_RE.search(source, cursor)
        if table_start is None:
            yield from _iter_plain_regions(source, cursor, len(source))
            return
        yield from _iter_plain_regions(source, cursor, table_start.start())
        next_table_start = _HTML_TABLE_START_RE.search(source, table_start.end())
        table_end = _HTML_TABLE_END_RE.search(source, table_start.end())
        if table_end is not None and (
            next_table_start is None or table_end.start() < next_table_start.start()
        ):
            yield table_start.start(), table_end.end(), "html_table"
            cursor = table_end.end()
            continue
        if next_table_start is not None:
            yield table_start.start(), next_table_start.start(), "table_parse_failed"
            cursor = next_table_start.start()
            continue
        yield table_start.start(), len(source), "table_parse_failed"
        return


def _iter_plain_regions(
    source: str, start: int, end: int
) -> Iterator[tuple[int, int, str]]:
    cursor = start
    for separator in _BLOCK_SEPARATOR_RE.finditer(source, start, end):
        yield from _classify_plain_region(source, cursor, separator.start())
        cursor = separator.end()
    yield from _classify_plain_region(source, cursor, end)


def _classify_plain_region(
    source: str, start: int, end: int
) -> Iterator[tuple[int, int, str]]:
    if start >= end or not source[start:end].strip():
        return
    raw = source[start:end]
    kind = "pipe_table" if _looks_like_pipe_table(raw) else "prose"
    yield start, end, kind


def _looks_like_pipe_table(raw: str) -> bool:
    lines = [line.strip() for line, _, _ in _iter_lines(raw) if line.strip()]
    return (
        len(lines) >= 2
        and any(_PIPE_SEPARATOR_RE.fullmatch(line) for line in lines)
        and all("|" in line for line in lines)
    )


def _parse_prose(
    raw: str, base_offset: int
) -> tuple[str, tuple[SourceSpan, ...]] | None:
    cleaned_lines: list[str] = []
    spans: list[SourceSpan] = []
    for raw_line, line_start, line_end in _iter_lines(raw):
        cleaned = clean_markdown_line(raw_line)
        if not cleaned:
            continue
        cleaned_lines.append(cleaned)
        spans.append(SourceSpan(base_offset + line_start, base_offset + line_end))
    display_text = normalize_text(" ".join(cleaned_lines))
    if not display_text:
        return None
    return display_text, tuple(spans)


def _parse_html_table_rows(
    raw: str, base_offset: int
) -> list[tuple[int, str, str, tuple[SourceSpan, ...]]] | None:
    row_matches = list(_HTML_ROW_RE.finditer(raw))
    if not row_matches or len(row_matches) != len(_HTML_ROW_START_RE.findall(raw)):
        return None
    rows: list[tuple[int, str, str, tuple[SourceSpan, ...]]] = []
    for row_index, row_match in enumerate(row_matches):
        row_content = row_match.group(1)
        cell_matches = list(_HTML_CELL_RE.finditer(row_content))
        if not cell_matches or len(cell_matches) != len(
            _HTML_CELL_START_RE.findall(row_content)
        ):
            return None
        cells: list[str] = []
        for cell_match in cell_matches:
            fragment = cell_match.group(1)
            visible = _clean_html_fragment(fragment)
            if not visible:
                continue
            cells.append(visible)
        display_text = normalize_text(" ".join(cells))
        if display_text:
            rows.append(
                (
                    row_index,
                    display_text,
                    "table_row",
                    (
                        SourceSpan(
                            base_offset + row_match.start(),
                            base_offset + row_match.end(),
                        ),
                    ),
                )
            )
    return rows


def _clean_html_fragment(fragment: str) -> str:
    without_tags = _HTML_TAG_RE.sub(" ", fragment)
    decoded = html.unescape(without_tags)
    cleaned_lines = [
        clean_markdown_line(line) for line in decoded.splitlines() or [decoded]
    ]
    return normalize_text(" ".join(line for line in cleaned_lines if line))


def _parse_pipe_table_rows(
    raw: str, base_offset: int
) -> list[tuple[int, str, str, tuple[SourceSpan, ...]]] | None:
    rows: list[tuple[int, str, str, tuple[SourceSpan, ...]]] = []
    row_index = 0
    for line, line_start, _ in _iter_lines(raw):
        stripped = line.strip()
        if not stripped or _PIPE_SEPARATOR_RE.fullmatch(stripped):
            continue
        if "|" not in line:
            return None
        cells: list[str] = []
        boundaries = [
            -1,
            *(match.start() for match in re.finditer(r"\|", line)),
            len(line),
        ]
        for left, right in zip(boundaries, boundaries[1:]):
            cell_start = left + 1
            cell_end = right
            raw_cell = line[cell_start:cell_end]
            cleaned = clean_markdown_line(raw_cell)
            if not cleaned:
                continue
            cells.append(cleaned)
        display_text = normalize_text(" ".join(cells))
        if display_text:
            rows.append(
                (
                    row_index,
                    display_text,
                    "table_row",
                    (
                        SourceSpan(
                            base_offset + line_start,
                            base_offset + line_start + len(line),
                        ),
                    ),
                )
            )
        row_index += 1
    return rows


def _iter_lines(raw: str) -> Iterator[tuple[str, int, int]]:
    cursor = 0
    for chunk in raw.splitlines(keepends=True):
        line = chunk.rstrip(_LINE_BREAK_CHARS)
        yield line, cursor, cursor + len(line)
        cursor += len(chunk)
