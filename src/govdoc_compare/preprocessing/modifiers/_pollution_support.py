"""内容污染 Modifier 共用的结构筛选与固定周期算法。"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
import re
import unicodedata

from mdpolish import DocumentSnapshot, ProposedChange
from mdpolish.text_ranges import physical_lines

from ._support import (
    common_protected_ranges,
    has_unescaped_pipe,
    html_table_ranges,
    proposal_for_edit,
    proposal_for_edits,
)

_ATX_RE = re.compile(r"#{1,6}(?:[ \t]+|$)")
_UNORDERED_LIST_RE = re.compile(r"[-+*][ \t]+")
_ORDERED_LIST_RE = re.compile(r"[0-9]{1,9}[.)][ \t]+")
_INLINE_LINK_OR_IMAGE_RE = re.compile(r"!?\[[^\]\r\n]*\]\([^()\r\n]*\)")


@dataclass(frozen=True, slots=True)
class PollutionLine:
    """一个允许内容污染规则检查的物理行及其正文视图。"""

    content_start: int
    content_end: int
    body_start: int
    body_end: int
    body: str


@dataclass(frozen=True, slots=True)
class PeriodicSpan:
    """正文中由同一固定周期连续构成的半开范围。"""

    start: int
    end: int
    unit_length: int
    repetitions: int

    @property
    def length(self) -> int:
        return self.end - self.start


def _body_span(
    content: str,
    *,
    support_ordered_list: bool = False,
) -> tuple[int, int] | None:
    indent = min(len(content) - len(content.lstrip(" ")), 3)
    if content[:indent] != " " * indent:
        return None
    rest = content[indent:]
    ordered_list = _ORDERED_LIST_RE.match(rest)
    if rest.startswith("\t") or rest.startswith(">"):
        return None
    if ordered_list is not None and not support_ordered_list:
        return None

    marker = _ATX_RE.match(rest)
    if marker is None:
        marker = _UNORDERED_LIST_RE.match(rest)
    if marker is None and support_ordered_list:
        marker = ordered_list
    body_start = indent + (marker.end() if marker is not None else 0)
    body_end = len(content.rstrip(" \t"))
    if body_start >= body_end:
        return None
    return body_start, body_end


def pollution_lines(
    markdown: str,
    *,
    support_ordered_list: bool = False,
) -> Iterator[PollutionLine]:
    """按批准的结构边界产出可检查物理行。"""
    common = common_protected_ranges(markdown)
    tables = html_table_ranges(markdown, common)
    for line in physical_lines(markdown):
        if common.overlaps(line.content_start, line.full_end):
            continue
        if tables.overlaps(line.content_start, line.full_end):
            continue
        content = markdown[line.content_start : line.content_end]
        if has_unescaped_pipe(content):
            continue
        if "<" in content or ">" in content:
            continue
        if _INLINE_LINK_OR_IMAGE_RE.search(content) or "](" in content or "![" in content:
            continue
        span = _body_span(content, support_ordered_list=support_ordered_list)
        if span is None:
            continue
        body_start, body_end = span
        absolute_body_start = line.content_start + body_start
        absolute_body_end = line.content_start + body_end
        yield PollutionLine(
            content_start=line.content_start,
            content_end=line.content_end,
            body_start=absolute_body_start,
            body_end=absolute_body_end,
            body=markdown[absolute_body_start:absolute_body_end],
        )


def all_periodic_spans(
    text: str,
    *,
    minimum_unit_length: int,
    maximum_unit_length: int,
    minimum_repetitions: int,
    minimum_span_length: int,
    unit_is_supported: Callable[[str], bool] | None = None,
) -> tuple[PeriodicSpan, ...]:
    """选择全部互不重叠的确定性最大周期范围。"""
    candidates: set[PeriodicSpan] = set()
    for unit_length in range(minimum_unit_length, maximum_unit_length + 1):
        required_length = max(
            minimum_span_length,
            unit_length * minimum_repetitions,
        )
        if len(text) < required_length:
            continue
        equal_run_start: int | None = None
        comparison_count = len(text) - unit_length
        for position in range(comparison_count + 1):
            equal = position < comparison_count and text[position] == text[position + unit_length]
            if equal:
                if equal_run_start is None:
                    equal_run_start = position
                continue
            if equal_run_start is not None:
                region_end = position + unit_length
                candidates.update(
                    _periodic_candidates(
                        text,
                        region_start=equal_run_start,
                        region_end=region_end,
                        unit_length=unit_length,
                        minimum_repetitions=minimum_repetitions,
                        minimum_span_length=minimum_span_length,
                        unit_is_supported=unit_is_supported,
                    )
                )
                equal_run_start = None

    selected: list[PeriodicSpan] = []
    for candidate in sorted(
        candidates,
        key=lambda item: (-item.length, item.unit_length, item.start),
    ):
        if any(candidate.start < item.end and item.start < candidate.end for item in selected):
            continue
        selected.append(candidate)
    return tuple(sorted(selected, key=lambda item: item.start))


def _periodic_candidates(
    text: str,
    *,
    region_start: int,
    region_end: int,
    unit_length: int,
    minimum_repetitions: int,
    minimum_span_length: int,
    unit_is_supported: Callable[[str], bool] | None,
) -> tuple[PeriodicSpan, ...]:
    minimum_length = max(minimum_span_length, unit_length * minimum_repetitions)
    if region_end - region_start < minimum_length:
        return ()
    maximum_offset = min(
        unit_length - 1,
        region_end - region_start - minimum_length,
    )
    candidates: list[PeriodicSpan] = []
    for offset in range(maximum_offset + 1):
        start = region_start + offset
        unit = text[start : start + unit_length]
        if unit_is_supported is not None and not unit_is_supported(unit):
            continue
        repetitions = (region_end - start) // unit_length
        length = repetitions * unit_length
        if repetitions < minimum_repetitions or length < minimum_span_length:
            continue
        candidates.append(
            PeriodicSpan(
                start=start,
                end=start + length,
                unit_length=unit_length,
                repetitions=repetitions,
            )
        )
    return tuple(candidates)


def periodic_spans_with_fragments(
    text: str,
    spans: tuple[PeriodicSpan, ...],
) -> tuple[tuple[int, int], ...]:
    """把可证明的相邻周期头尾残片并入删除范围。"""
    expanded: list[tuple[int, int]] = []
    for index, span in enumerate(spans):
        left_boundary = spans[index - 1].end if index > 0 else 0
        right_boundary = spans[index + 1].start if index + 1 < len(spans) else len(text)
        unit = text[span.start : span.start + span.unit_length]

        left_length = 0
        for length in range(min(span.unit_length - 1, span.start - left_boundary), 0, -1):
            if text[span.start - length : span.start] == unit[-length:]:
                left_length = length
                break

        right_length = 0
        for length in range(min(span.unit_length - 1, right_boundary - span.end), 0, -1):
            if text[span.end : span.end + length] == unit[:length]:
                right_length = length
                break
        expanded.append((span.start - left_length, span.end + right_length))
    return merge_spans(tuple(expanded))


def fill_spans(
    text: str,
    *,
    fill_characters: frozenset[str],
    minimum_span_length: int,
) -> tuple[tuple[int, int], ...]:
    """返回全部达到门槛的最大连续视觉填充范围。"""
    spans: list[tuple[int, int]] = []
    current_start: int | None = None
    for position in range(len(text) + 1):
        is_fill = position < len(text) and text[position] in fill_characters
        if is_fill:
            if current_start is None:
                current_start = position
            continue
        if current_start is not None and position - current_start >= minimum_span_length:
            spans.append((current_start, position))
        current_start = None
    return tuple(spans)


def merge_spans(spans: tuple[tuple[int, int], ...]) -> tuple[tuple[int, int], ...]:
    """合并相交或相邻范围，保持确定顺序。"""
    merged: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if start >= end:
            continue
        if merged and start <= merged[-1][1]:
            previous_start, previous_end = merged[-1]
            merged[-1] = (previous_start, max(previous_end, end))
        else:
            merged.append((start, end))
    return tuple(merged)


def has_meaningful_residue(
    text: str,
    removal_spans: tuple[tuple[int, int], ...],
) -> bool:
    """判断删除证据后是否还剩空白、标点和符号之外的正文。"""
    cursor = 0
    for start, end in removal_spans:
        for character in text[cursor:start]:
            if not character.isspace() and unicodedata.category(character)[0] not in {"P", "S"}:
                return True
        cursor = end
    return any(
        not character.isspace() and unicodedata.category(character)[0] not in {"P", "S"}
        for character in text[cursor:]
    )


def proposal_for_pollution_spans(
    snapshot: DocumentSnapshot,
    *,
    line: PollutionLine,
    body_spans: tuple[tuple[int, int], ...],
    rule_id: str,
    evidence_type: str,
) -> ProposedChange:
    """按剩余正文决定局部删除或完整物理行内容删除。"""
    merged = merge_spans(body_spans)
    if not merged:
        raise ValueError("污染范围不能为空")
    if not has_meaningful_residue(line.body, merged):
        return proposal_for_edit(
            snapshot,
            start=line.content_start,
            end=line.content_end,
            replacement="",
            reason=f"{rule_id}：删除{evidence_type}；区间数={len(merged)}；动作=整行删除。",
        )
    return proposal_for_edits(
        snapshot,
        edits=tuple(
            (line.body_start + start, line.body_start + end, "")
            for start, end in merged
        ),
        reason=f"{rule_id}：删除{evidence_type}；区间数={len(merged)}；动作=局部删除。",
    )
