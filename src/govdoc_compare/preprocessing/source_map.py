"""Exact prepared-to-original coordinates for deletion-only preprocessing."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
import hashlib
from itertools import groupby

from mdpolish import Change, RunStatus, TransformResult, markdown_sha256


_NARROW_REPLACEMENT_MODIFIERS = frozenset(
    {
        "govdoc.unescape_hyphen",
        "govdoc.unescape_plain_punctuation",
    }
)


class SourceMapError(ValueError):
    """The transform cannot be represented by the approved source-map model."""


@dataclass(frozen=True, slots=True)
class OriginalSpan:
    start: int
    end: int

    def __post_init__(self) -> None:
        if self.start < 0 or self.end <= self.start:
            raise ValueError("an original span must be non-empty and ordered")


@dataclass(frozen=True, slots=True)
class SourceMapSegment:
    prepared_start: int
    prepared_end: int
    original_start: int
    original_end: int
    content_sha256: str

    def __post_init__(self) -> None:
        prepared_length = self.prepared_end - self.prepared_start
        original_length = self.original_end - self.original_start
        if self.prepared_start < 0 or prepared_length <= 0:
            raise ValueError("a prepared segment must be non-empty and ordered")
        if self.original_start < 0 or original_length != prepared_length:
            raise ValueError("source-map segment lengths must match")
        if len(self.content_sha256) != 64:
            raise ValueError("content_sha256 must be a SHA-256 hex digest")


@dataclass(frozen=True, slots=True)
class SourceMap:
    original_sha256: str
    prepared_sha256: str
    original_codepoints: int
    prepared_codepoints: int
    segments: tuple[SourceMapSegment, ...]

    def project(self, prepared_start: int, prepared_end: int) -> tuple[OriginalSpan, ...]:
        """Project one non-empty prepared half-open span into original spans."""
        if not 0 <= prepared_start < prepared_end <= self.prepared_codepoints:
            raise ValueError("prepared span is outside the mapped document")
        projected: list[OriginalSpan] = []
        segment_ends = [segment.prepared_end for segment in self.segments]
        index = bisect_right(segment_ends, prepared_start)
        while index < len(self.segments):
            segment = self.segments[index]
            if segment.prepared_start >= prepared_end:
                break
            overlap_start = max(prepared_start, segment.prepared_start)
            overlap_end = min(prepared_end, segment.prepared_end)
            if overlap_start < overlap_end:
                original_start = segment.original_start + (
                    overlap_start - segment.prepared_start
                )
                original_end = original_start + (overlap_end - overlap_start)
                if projected and projected[-1].end == original_start:
                    projected[-1] = OriginalSpan(projected[-1].start, original_end)
                else:
                    projected.append(OriginalSpan(original_start, original_end))
            index += 1
        if sum(span.end - span.start for span in projected) != prepared_end - prepared_start:
            raise SourceMapError("prepared span is not fully covered by the source map")
        return tuple(projected)


@dataclass(frozen=True, slots=True)
class _WorkingSegment:
    current_start: int
    current_end: int
    original_start: int
    original_end: int


def build_source_map(original: str, result: TransformResult) -> SourceMap:
    """Replay a successful transform and map every prepared character to source."""
    if result.status is not RunStatus.SUCCESS or result.output_markdown is None:
        raise SourceMapError("source maps require a successful transform")
    if result.errors or result.residual_proposals or result.partial_markdown is not None:
        raise SourceMapError("a successful transform contains inconsistent terminal data")
    if markdown_sha256(original) != result.input_sha256:
        raise SourceMapError("original Markdown does not match transform input_sha256")

    current = original
    working = (
        (_WorkingSegment(0, len(original), 0, len(original)),) if original else ()
    )
    previous_position = -1
    for modifier_position, grouped in groupby(
        result.changes, key=lambda change: change.modifier_position
    ):
        changes = tuple(grouped)
        if modifier_position <= previous_position:
            raise SourceMapError("modifier changes are not in pipeline order")
        previous_position = modifier_position
        current, working = _replay_modifier_batch(
            current=current,
            working=working,
            changes=changes,
            result=result,
        )

    if current != result.output_markdown:
        raise SourceMapError("replayed Markdown does not match successful output")
    if markdown_sha256(current) != result.current_sha256:
        raise SourceMapError("replayed Markdown does not match current_sha256")

    segments = tuple(
        SourceMapSegment(
            prepared_start=segment.current_start,
            prepared_end=segment.current_end,
            original_start=segment.original_start,
            original_end=segment.original_end,
            content_sha256=_content_sha256(
                current[segment.current_start : segment.current_end]
            ),
        )
        for segment in working
    )
    source_map = SourceMap(
        original_sha256=result.input_sha256,
        prepared_sha256=result.current_sha256,
        original_codepoints=len(original),
        prepared_codepoints=len(current),
        segments=segments,
    )
    validate_source_map(source_map, original=original, prepared=current)
    return source_map


def validate_source_map(source_map: SourceMap, *, original: str, prepared: str) -> None:
    """Validate hashes, full prepared coverage, equality, and monotonicity."""
    if markdown_sha256(original) != source_map.original_sha256:
        raise SourceMapError("source-map original digest is invalid")
    if len(original) != source_map.original_codepoints:
        raise SourceMapError("source-map original size is invalid")
    validate_persisted_source_map(source_map, prepared=prepared)

    for segment in source_map.segments:
        prepared_text = prepared[segment.prepared_start : segment.prepared_end]
        original_text = original[segment.original_start : segment.original_end]
        if prepared_text != original_text:
            raise SourceMapError("mapped prepared and original characters differ")


def validate_persisted_source_map(source_map: SourceMap, *, prepared: str) -> None:
    """Validate all invariants available without reopening the original file."""
    if markdown_sha256(prepared) != source_map.prepared_sha256:
        raise SourceMapError("source-map prepared digest is invalid")
    if len(prepared) != source_map.prepared_codepoints:
        raise SourceMapError("source-map prepared size is invalid")

    prepared_cursor = 0
    original_cursor = 0
    for segment in source_map.segments:
        if segment.prepared_start != prepared_cursor:
            raise SourceMapError("source map does not fully cover prepared Markdown")
        if segment.original_start < original_cursor:
            raise SourceMapError("source-map original spans are not monotonic")
        if segment.original_end > source_map.original_codepoints:
            raise SourceMapError("source-map original span exceeds the document")
        prepared_text = prepared[segment.prepared_start : segment.prepared_end]
        if _content_sha256(prepared_text) != segment.content_sha256:
            raise SourceMapError("source-map segment digest is invalid")
        prepared_cursor = segment.prepared_end
        original_cursor = segment.original_end
    if prepared_cursor != len(prepared):
        raise SourceMapError("source map does not fully cover prepared Markdown")


def _replay_modifier_batch(
    *,
    current: str,
    working: tuple[_WorkingSegment, ...],
    changes: tuple[Change, ...],
    result: TransformResult,
) -> tuple[str, tuple[_WorkingSegment, ...]]:
    if not changes:
        return current, working
    position = changes[0].modifier_position
    if position >= len(result.modifiers):
        raise SourceMapError("change modifier position is outside profile metadata")
    modifier = result.modifiers[position]
    before_sha256 = markdown_sha256(current)
    after_digests = {change.after_sha256 for change in changes}
    previous_end = 0
    chunks: list[str] = []
    retained: list[tuple[int, int]] = []

    for change in changes:
        if (
            change.modifier_id != modifier.modifier_id
            or change.modifier_version != modifier.version
            or change.before_sha256 != before_sha256
            or change.proposal_ref.snapshot_sha256 != before_sha256
        ):
            raise SourceMapError("change metadata does not match its modifier snapshot")
        start, end = change.span.start, change.span.end
        if start < previous_end or end > len(current):
            raise SourceMapError("modifier changes overlap or exceed the snapshot")
        if current[start:end] != change.before:
            raise SourceMapError("change before text does not match its snapshot")
        chunks.append(current[previous_end:start])
        chunks.append(change.after)
        if previous_end < start:
            retained.append((previous_end, start))
        retained.extend(_replacement_source_ranges(change))
        previous_end = end

    if len(after_digests) != 1:
        raise SourceMapError("one modifier batch has inconsistent after digests")
    chunks.append(current[previous_end:])
    if previous_end < len(current):
        retained.append((previous_end, len(current)))
    updated = "".join(chunks)
    if markdown_sha256(updated) != next(iter(after_digests)):
        raise SourceMapError("replayed modifier output digest is invalid")
    updated_working = _retain_ranges(working, retained)
    if sum(item.current_end - item.current_start for item in updated_working) != len(updated):
        raise SourceMapError("approved edits did not preserve one source per output character")
    return updated, updated_working


def _replacement_source_ranges(change: Change) -> tuple[tuple[int, int], ...]:
    if change.after == "":
        return ()
    if (
        change.modifier_id in _NARROW_REPLACEMENT_MODIFIERS
        and len(change.before) == 2
        and change.before[0] == "\\"
        and change.after == change.before[1]
    ):
        return ((change.span.start + 1, change.span.end),)
    raise SourceMapError("change replacement is outside the approved deletion model")


def _retain_ranges(
    working: tuple[_WorkingSegment, ...],
    ranges: list[tuple[int, int]],
) -> tuple[_WorkingSegment, ...]:
    segment_ends = [segment.current_end for segment in working]
    updated: list[_WorkingSegment] = []
    prepared_cursor = 0
    for start, end in ranges:
        if not 0 <= start < end:
            raise SourceMapError("retained source range is invalid")
        index = bisect_right(segment_ends, start)
        covered = 0
        while index < len(working):
            segment = working[index]
            if segment.current_start >= end:
                break
            overlap_start = max(start, segment.current_start)
            overlap_end = min(end, segment.current_end)
            if overlap_start < overlap_end:
                original_start = segment.original_start + (
                    overlap_start - segment.current_start
                )
                length = overlap_end - overlap_start
                _append_working_segment(
                    updated,
                    prepared_start=prepared_cursor + covered,
                    original_start=original_start,
                    length=length,
                )
                covered += length
            index += 1
        if covered != end - start:
            raise SourceMapError("retained range is not covered by the prior source map")
        prepared_cursor += covered
    return tuple(updated)


def _append_working_segment(
    segments: list[_WorkingSegment],
    *,
    prepared_start: int,
    original_start: int,
    length: int,
) -> None:
    prepared_end = prepared_start + length
    original_end = original_start + length
    if (
        segments
        and segments[-1].current_end == prepared_start
        and segments[-1].original_end == original_start
    ):
        previous = segments[-1]
        segments[-1] = _WorkingSegment(
            previous.current_start,
            prepared_end,
            previous.original_start,
            original_end,
        )
        return
    segments.append(
        _WorkingSegment(
            prepared_start,
            prepared_end,
            original_start,
            original_end,
        )
    )


def _content_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
