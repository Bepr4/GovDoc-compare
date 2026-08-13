"""Legacy-compatible Markdown parsing with source spans."""

from __future__ import annotations

from collections.abc import Iterator
import re

from govdoc_compare.models import LegacyParseResult, ParsedBlock, SourceSpan


_BLOCK_SEPARATOR_RE = re.compile(r"\n\s*\n+")
_TABLE_SEPARATOR_RE = re.compile(r"\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?")
_LINE_BREAK_CHARS = "\n\v\f\x1c\x1d\x1e\x85\u2028\u2029"


def normalize_text(text: str) -> str:
    """Apply the exact whitespace and zero-width rules from the legacy code."""

    text = text.replace("\xa0", " ")
    text = re.sub(r"[\u200b\u200c\u200d]", "", text)
    text = text.replace("\r", "\n")
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r"\n+", "\n", text)
    return text.strip()


def clean_markdown_line(line: str) -> str:
    """Remove the same limited Markdown markers as the legacy extractor."""

    item = line.strip()
    if not item or item.startswith("!["):
        return ""
    if _TABLE_SEPARATOR_RE.fullmatch(item):
        return ""

    item = re.sub(r"^#{1,6}\s*", "", item)
    item = re.sub(r"^>\s*", "", item)
    item = re.sub(r"^[-*+]\s+", "", item)
    item = re.sub(r"^\d+[.)]\s+", "", item)
    item = re.sub(r"^\[[ xX]\]\s+", "", item)
    item = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", item)
    item = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", item)
    item = item.replace("**", "").replace("__", "").replace("`", "")

    if "|" in item:
        cells = [cell.strip() for cell in item.strip("|").split("|")]
        item = " ".join(cell for cell in cells if cell)
    return normalize_text(item)


def _iter_source_blocks(source: str) -> Iterator[tuple[int, str]]:
    normalized_newlines = source.replace("\r", "\n")
    cursor = 0
    for separator in _BLOCK_SEPARATOR_RE.finditer(normalized_newlines):
        yield cursor, normalized_newlines[cursor : separator.start()]
        cursor = separator.end()
    yield cursor, normalized_newlines[cursor:]


def _iter_lines(block: str) -> Iterator[tuple[str, int, int]]:
    cursor = 0
    for chunk in block.splitlines(keepends=True):
        line = chunk.rstrip(_LINE_BREAK_CHARS)
        yield line, cursor, cursor + len(line)
        cursor += len(chunk)


def parse_legacy_blocks(source: str) -> LegacyParseResult:
    """Parse all blocks and retain diagnostics needed by the study envelope."""

    blocks: list[ParsedBlock] = []
    source_block_count = 0
    empty_block_count = 0
    max_source_block_codepoints = 0

    for block_start, raw_block in _iter_source_blocks(source):
        source_block_count += 1
        max_source_block_codepoints = max(max_source_block_codepoints, len(raw_block))
        cleaned_lines: list[str] = []
        spans: list[SourceSpan] = []
        for raw_line, line_start, line_end in _iter_lines(raw_block):
            cleaned = clean_markdown_line(raw_line)
            if not cleaned:
                continue
            cleaned_lines.append(cleaned)
            spans.append(SourceSpan(block_start + line_start, block_start + line_end))

        display_text = normalize_text(" ".join(cleaned_lines))
        if not display_text:
            empty_block_count += 1
            continue
        canonical_text = normalize_text(display_text)
        blocks.append(
            ParsedBlock(
                block_index=len(blocks),
                display_text=display_text,
                canonical_text=canonical_text,
                source_spans=tuple(spans),
            )
        )

    return LegacyParseResult(
        blocks=tuple(blocks),
        source_block_count=source_block_count,
        empty_block_count=empty_block_count,
        max_source_block_codepoints=max_source_block_codepoints,
    )


def iter_legacy_blocks(source: str) -> Iterator[ParsedBlock]:
    """Yield legacy-compatible non-empty blocks in stable order."""

    yield from parse_legacy_blocks(source).blocks
