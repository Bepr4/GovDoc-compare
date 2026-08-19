"""Build boundary-aware continuous streams with Markdown source provenance."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Literal

from govdoc_compare.models import MatchUnit, SourceSpan, StructuredParseResult
from govdoc_compare.text import clean_markdown_line, normalize_text


@dataclass(frozen=True)
class MappedChar:
    source_block_id: str
    source_offset: int


@dataclass(frozen=True)
class LocalStream:
    stream_id: str
    document_id: str
    unit_kind: str
    text: str
    source_map: tuple[MappedChar | None, ...]

    def source_spans(self, start: int, end: int) -> tuple[tuple[str, SourceSpan], ...]:
        """Map a normalized half-open range back to ordered raw Markdown spans."""

        if not 0 <= start < end <= len(self.text):
            raise ValueError("stream range is invalid")
        selected = [entry for entry in self.source_map[start:end] if entry is not None]
        if not selected:
            raise ValueError("stream range has no source provenance")
        spans: list[tuple[str, SourceSpan]] = []
        for entry in selected:
            assert entry is not None
            if (
                spans
                and spans[-1][0] == entry.source_block_id
                and spans[-1][1].end >= entry.source_offset
            ):
                previous_id, previous = spans[-1]
                spans[-1] = (
                    previous_id,
                    SourceSpan(previous.start, max(previous.end, entry.source_offset + 1)),
                )
            else:
                spans.append(
                    (entry.source_block_id, SourceSpan(entry.source_offset, entry.source_offset + 1))
                )
        return tuple(spans)


def build_local_streams(
    document_id: str,
    source: str,
    parsed: StructuredParseResult,
    source_block_ids: dict[int, str],
    *,
    stream_scope: Literal["all", "prose"],
    check_deadline: Callable[[], None] | None = None,
) -> tuple[LocalStream, ...]:
    """Join consecutive prose while preserving tables as optional hard streams."""

    if stream_scope not in {"all", "prose"}:
        raise ValueError("stream_scope must be all or prose")

    streams: list[LocalStream] = []
    prose_units: list[MatchUnit] = []
    last_source_index: int | None = None

    def flush_prose() -> None:
        nonlocal prose_units
        if not prose_units:
            return
        text_parts: list[str] = []
        map_parts: list[MappedChar | None] = []
        for unit in prose_units:
            if text_parts:
                text_parts.append(" ")
                map_parts.append(None)
            unit_map = _map_unit(
                unit,
                source,
                source_block_ids[unit.source_block_index],
                check_deadline=check_deadline,
            )
            text_parts.append(unit.canonical_text)
            map_parts.extend(unit_map)
        stream_index = len(streams)
        streams.append(
            LocalStream(
                stream_id=f"{document_id}-p{stream_index:05d}",
                document_id=document_id,
                unit_kind="prose",
                text="".join(text_parts),
                source_map=tuple(map_parts),
            )
        )
        prose_units = []

    for unit_index, unit in enumerate(parsed.match_units):
        if unit.unit_kind == "prose":
            if last_source_index is not None and unit.source_block_index != last_source_index + 1:
                flush_prose()
            prose_units.append(unit)
            last_source_index = unit.source_block_index
            continue
        flush_prose()
        last_source_index = None
        if stream_scope == "prose":
            continue
        unit_map = _map_unit(
            unit,
            source,
            source_block_ids[unit.source_block_index],
            check_deadline=check_deadline,
        )
        stream_index = len(streams)
        streams.append(
            LocalStream(
                stream_id=f"{document_id}-t{stream_index:05d}",
                document_id=document_id,
                unit_kind="table_row",
                text=unit.canonical_text,
                source_map=unit_map,
            )
        )
        if check_deadline is not None and unit_index % 100 == 0:
            check_deadline()
    flush_prose()
    return tuple(streams)


def _map_unit(
    unit: MatchUnit,
    source: str,
    source_block_id: str,
    *,
    check_deadline: Callable[[], None] | None = None,
) -> tuple[MappedChar | None, ...]:
    """Compose cleanup and normalization mappings without changing match text."""

    candidate_chars: list[str] = []
    candidate_map: list[MappedChar | None] = []
    for span_index, span in enumerate(unit.source_spans):
        raw = source[span.start : span.end]
        cleaned = normalize_text(clean_markdown_line(raw))
        if span_index and cleaned:
            candidate_chars.append(" ")
            candidate_map.append(None)
        cursor = 0
        for char_index, char in enumerate(cleaned):
            found = raw.find(char, cursor)
            if found < 0:
                found = min(cursor, max(len(raw) - 1, 0))
            else:
                cursor = found + 1
            candidate_chars.append(char)
            candidate_map.append(
                MappedChar(source_block_id, span.start + found) if raw else None
            )
            if check_deadline is not None and char_index % 10_000 == 0:
                check_deadline()

    candidate = "".join(candidate_chars)
    if candidate == unit.canonical_text:
        return tuple(candidate_map)

    mapped: list[MappedChar | None] = [None] * len(unit.canonical_text)
    matcher = SequenceMatcher(None, unit.canonical_text, candidate, autojunk=False)
    for block_index, (left, right, size) in enumerate(matcher.get_matching_blocks()):
        for offset in range(size):
            mapped[left + offset] = candidate_map[right + offset]
        if check_deadline is not None and block_index % 100 == 0:
            check_deadline()
    known = [index for index, value in enumerate(mapped) if value is not None]
    fallback = (
        MappedChar(source_block_id, unit.source_spans[0].start)
        if unit.source_spans
        else None
    )
    for index, value in enumerate(mapped):
        if value is not None:
            continue
        nearest = min(known, key=lambda known_index: abs(known_index - index)) if known else None
        mapped[index] = mapped[nearest] if nearest is not None else fallback
        if check_deadline is not None and index % 10_000 == 0:
            check_deadline()
    return tuple(mapped)
