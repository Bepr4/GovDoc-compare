"""Structure-aware Markdown blocks with table-row extraction."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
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
_HTML_STRUCTURE_TAG_RE = re.compile(
    r"<\s*(?P<closing>/)?\s*(?P<name>table|tr|td|th)\b[^>]*>",
    re.IGNORECASE | re.DOTALL,
)
_HTML_TAG_RE = re.compile(r"<[^>]+>", re.DOTALL)
_PIPE_SEPARATOR_RE = re.compile(r"\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?")
_PAGE_LABEL_RE = re.compile(r"第\s*\d+\s*页\s*共\s*\d+\s*页")
_LINE_BREAK_CHARS = "\r\n\v\f\x1c\x1d\x1e\x85\u2028\u2029"


@dataclass
class _OpenHtmlRow:
    source_unit_index: int
    source_start: int
    content_start: int
    cells: list[str] = field(default_factory=list)
    active_cell_start: int | None = None
    active_cell_name: str | None = None
    had_explicit_cell: bool = False
    used_implicit_close: bool = False


@dataclass(frozen=True)
class _HtmlTableRows:
    rows: list[tuple[int, str, str, tuple[SourceSpan, ...]]]
    recovered: bool
    implicitly_closed_rows: int
    skipped_empty_rows: int
    unrecoverable_rows: int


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
    html_table_recovered_blocks = 0
    pipe_table_blocks = 0
    implicitly_closed_table_rows = 0
    skipped_empty_table_rows = 0
    unrecoverable_table_rows = 0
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

        if detected_kind in {"html_table", "html_table_recovery_candidate"}:
            parsed_table = _parse_html_table_rows(
                raw_markdown,
                start,
                missing_table_end=detected_kind == "html_table_recovery_candidate",
            )
            implicitly_closed_table_rows += parsed_table.implicitly_closed_rows
            skipped_empty_table_rows += parsed_table.skipped_empty_rows
            unrecoverable_table_rows += parsed_table.unrecoverable_rows
            if not parsed_table.rows and (
                parsed_table.recovered or parsed_table.unrecoverable_rows
            ):
                block_kind = "table_parse_failed"
                table_parse_failed_blocks += 1
            elif parsed_table.recovered or parsed_table.unrecoverable_rows:
                block_kind = "html_table_recovered"
                html_table_recovered_blocks += 1
                block_units = parsed_table.rows
            else:
                html_table_blocks += 1
                block_units = parsed_table.rows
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
        html_table_recovered_blocks=html_table_recovered_blocks,
        pipe_table_blocks=pipe_table_blocks,
        implicitly_closed_table_rows=implicitly_closed_table_rows,
        skipped_empty_table_rows=skipped_empty_table_rows,
        unrecoverable_table_rows=unrecoverable_table_rows,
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
            yield (
                table_start.start(),
                next_table_start.start(),
                "html_table_recovery_candidate",
            )
            cursor = next_table_start.start()
            continue
        yield table_start.start(), len(source), "html_table_recovery_candidate"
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
    raw: str,
    base_offset: int,
    *,
    missing_table_end: bool = False,
) -> _HtmlTableRows:
    """Extract rows while repairing only boundaries established by explicit tags."""

    rows: list[tuple[int, str, str, tuple[SourceSpan, ...]]] = []
    current: _OpenHtmlRow | None = None
    next_row_index = 0
    recovered = missing_table_end
    implicitly_closed_rows = 0
    skipped_empty_rows = 0
    unrecoverable_rows = 0
    orphan_cell_region = False

    def finish_cell(boundary: int, *, implicit: bool) -> None:
        nonlocal current
        if current is None or current.active_cell_start is None:
            return
        visible = _clean_html_fragment(raw[current.active_cell_start : boundary])
        if visible:
            current.cells.append(visible)
        current.active_cell_start = None
        current.active_cell_name = None
        if implicit:
            current.used_implicit_close = True

    def finish_row(
        *,
        content_end: int,
        source_end: int,
        implicit: bool,
    ) -> None:
        nonlocal current, recovered, implicitly_closed_rows
        nonlocal skipped_empty_rows, unrecoverable_rows
        if current is None:
            return
        if current.active_cell_start is not None:
            finish_cell(content_end, implicit=True)
        if implicit:
            current.used_implicit_close = True
        if current.used_implicit_close:
            recovered = True
        display_text = normalize_text(" ".join(current.cells))
        if display_text:
            rows.append(
                (
                    current.source_unit_index,
                    display_text,
                    "table_row",
                    (
                        SourceSpan(
                            base_offset + current.source_start,
                            base_offset + source_end,
                        ),
                    ),
                )
            )
            if current.used_implicit_close:
                implicitly_closed_rows += 1
        elif current.had_explicit_cell or not _clean_html_fragment(
            raw[current.content_start : content_end]
        ):
            skipped_empty_rows += 1
        else:
            recovered = True
            unrecoverable_rows += 1
        current = None

    first_table_start_seen = False
    for tag in _HTML_STRUCTURE_TAG_RE.finditer(raw):
        name = tag.group("name").lower()
        closing = tag.group("closing") is not None
        if name == "table":
            if not closing and not first_table_start_seen:
                first_table_start_seen = True
                continue
            if closing:
                finish_row(
                    content_end=tag.start(),
                    source_end=tag.start(),
                    implicit=True,
                )
                break
            continue
        if name == "tr":
            if closing:
                finish_row(
                    content_end=tag.start(),
                    source_end=tag.end(),
                    implicit=False,
                )
            else:
                finish_row(
                    content_end=tag.start(),
                    source_end=tag.start(),
                    implicit=True,
                )
                current = _OpenHtmlRow(
                    source_unit_index=next_row_index,
                    source_start=tag.start(),
                    content_start=tag.end(),
                )
                next_row_index += 1
            continue
        if current is None:
            if not closing:
                orphan_cell_region = True
            continue
        if closing:
            if current.active_cell_start is not None:
                mismatched = current.active_cell_name != name
                finish_cell(tag.start(), implicit=mismatched)
            continue
        current.had_explicit_cell = True
        if current.active_cell_start is not None:
            finish_cell(tag.start(), implicit=True)
        current.active_cell_start = tag.end()
        current.active_cell_name = name

    if current is not None:
        finish_row(content_end=len(raw), source_end=len(raw), implicit=True)
    if orphan_cell_region:
        recovered = True
        unrecoverable_rows += 1
    return _HtmlTableRows(
        rows=rows,
        recovered=recovered,
        implicitly_closed_rows=implicitly_closed_rows,
        skipped_empty_rows=skipped_empty_rows,
        unrecoverable_rows=unrecoverable_rows,
    )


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
