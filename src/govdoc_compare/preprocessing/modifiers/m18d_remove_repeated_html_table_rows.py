"""M18d：删除同一 HTML 表格内连续重复的原始完整行副本。"""

from __future__ import annotations

from dataclasses import dataclass
from html import unescape
import re

from mdpolish import DocumentSnapshot, Modifier, ProposedChange

from ._support import RangeIndex, common_protected_ranges, proposal_for_edits

_TABLE_TAG_RE = re.compile(
    r"<\s*(?P<closing>/\s*)?table\b[^<>]*>",
    re.IGNORECASE,
)
_TR_TAG_RE = re.compile(
    r"<\s*(?P<closing>/\s*)?tr\b[^<>]*>",
    re.IGNORECASE,
)
_HTML_TAG_RE = re.compile(r"<[^<>]*>")
_ROWSPAN_RE = re.compile(r"\browspan\s*=", re.IGNORECASE)
_HTML_CODE_RE = re.compile(r"<\s*/?\s*code\b", re.IGNORECASE)
_MINIMUM_UNIT_ROWS = 1
_MAXIMUM_UNIT_ROWS = 20
_MINIMUM_REPETITIONS = 10
_MINIMUM_VISIBLE_LENGTH = 500


@dataclass(slots=True)
class _OpenTable:
    start: int
    has_nested_table: bool
    is_nested_table: bool


@dataclass(frozen=True, slots=True)
class _TableRange:
    start: int
    end: int


@dataclass(slots=True)
class _OpenRow:
    start: int
    has_nested_row: bool


@dataclass(frozen=True, slots=True)
class _Row:
    start: int
    end: int
    raw: str
    safe: bool


@dataclass(frozen=True, slots=True)
class _RowCycle:
    start: int
    end: int
    unit_rows: int
    repetitions: int

    @property
    def row_count(self) -> int:
        return self.end - self.start


def _standalone_table_ranges(
    markdown: str,
    common: RangeIndex | None = None,
) -> tuple[_TableRange, ...]:
    if common is None:
        common = common_protected_ranges(markdown)
    stack: list[_OpenTable] = []
    tables: list[_TableRange] = []
    for match in _TABLE_TAG_RE.finditer(markdown):
        if common.overlaps(match.start(), match.end()):
            continue
        if match.group("closing") is None:
            if stack:
                for opened in stack:
                    opened.has_nested_table = True
            stack.append(
                _OpenTable(
                    start=match.start(),
                    has_nested_table=False,
                    is_nested_table=bool(stack),
                )
            )
            continue
        if not stack:
            continue
        opened = stack.pop()
        if not opened.has_nested_table and not opened.is_nested_table:
            tables.append(_TableRange(opened.start, match.end()))
    return tuple(tables)


def _complete_rows(
    markdown: str,
    table: _TableRange,
    common: RangeIndex | None = None,
) -> tuple[_Row, ...]:
    if common is None:
        common = common_protected_ranges(markdown)
    stack: list[_OpenRow] = []
    rows: list[_Row] = []
    for match in _TR_TAG_RE.finditer(markdown, table.start, table.end):
        if match.group("closing") is None:
            if stack:
                for opened in stack:
                    opened.has_nested_row = True
            stack.append(_OpenRow(start=match.start(), has_nested_row=False))
            continue
        if not stack:
            continue
        opened = stack.pop()
        if stack or opened.has_nested_row:
            continue
        raw = markdown[opened.start : match.end()]
        safe = not common.overlaps(opened.start, match.end()) and not _row_is_protected(raw)
        rows.append(_Row(opened.start, match.end(), raw, safe))
    return tuple(rows)


def _row_is_protected(raw: str) -> bool:
    return any(
        (
            _ROWSPAN_RE.search(raw) is not None,
            _HTML_CODE_RE.search(raw) is not None,
            "`" in raw,
            "](" in raw,
            "![" in raw,
            _TABLE_TAG_RE.search(raw) is not None,
        )
    )


def _safe_row_groups(markdown: str, rows: tuple[_Row, ...]) -> tuple[tuple[_Row, ...], ...]:
    groups: list[tuple[_Row, ...]] = []
    current: list[_Row] = []
    for row in rows:
        if not row.safe:
            if current:
                groups.append(tuple(current))
                current = []
            continue
        if current and markdown[current[-1].end : row.start].strip():
            groups.append(tuple(current))
            current = []
        current.append(row)
    if current:
        groups.append(tuple(current))
    return tuple(groups)


def _visible_length(text: str) -> int:
    visible = unescape(_HTML_TAG_RE.sub(" ", text))
    return len(" ".join(visible.split()))


def _row_cycle_candidates(
    rows: tuple[_Row, ...],
) -> tuple[_RowCycle, ...]:
    candidates: set[_RowCycle] = set()
    for unit_rows in range(_MINIMUM_UNIT_ROWS, _MAXIMUM_UNIT_ROWS + 1):
        if len(rows) < unit_rows * _MINIMUM_REPETITIONS:
            continue
        equal_run_start: int | None = None
        comparison_count = len(rows) - unit_rows
        for position in range(comparison_count + 1):
            equal = (
                position < comparison_count
                and rows[position].raw == rows[position + unit_rows].raw
            )
            if equal:
                if equal_run_start is None:
                    equal_run_start = position
                continue
            if equal_run_start is not None:
                region_end = position + unit_rows
                candidates.update(
                    _cycles_from_region(
                        rows,
                        region_start=equal_run_start,
                        region_end=region_end,
                        unit_rows=unit_rows,
                    )
                )
                equal_run_start = None

    selected: list[_RowCycle] = []
    for candidate in sorted(
        candidates,
        key=lambda item: (-item.row_count, item.unit_rows, item.start),
    ):
        if any(candidate.start < item.end and item.start < candidate.end for item in selected):
            continue
        selected.append(candidate)
    return tuple(sorted(selected, key=lambda item: item.start))


def _cycles_from_region(
    rows: tuple[_Row, ...],
    *,
    region_start: int,
    region_end: int,
    unit_rows: int,
) -> tuple[_RowCycle, ...]:
    minimum_rows = unit_rows * _MINIMUM_REPETITIONS
    if region_end - region_start < minimum_rows:
        return ()
    maximum_offset = min(unit_rows - 1, region_end - region_start - minimum_rows)
    cycles: list[_RowCycle] = []
    for offset in range(maximum_offset + 1):
        start = region_start + offset
        repetitions = (region_end - start) // unit_rows
        if repetitions < _MINIMUM_REPETITIONS:
            continue
        end = start + repetitions * unit_rows
        visible_length = sum(_visible_length(row.raw) for row in rows[start:end])
        if visible_length < _MINIMUM_VISIBLE_LENGTH:
            continue
        cycles.append(_RowCycle(start, end, unit_rows, repetitions))
    return tuple(cycles)


def build_m18d_modifier() -> Modifier:
    """构造 M18d Modifier。"""

    def propose(snapshot: DocumentSnapshot) -> tuple[ProposedChange, ...]:
        proposals: list[ProposedChange] = []
        common = common_protected_ranges(snapshot.markdown)
        for table in _standalone_table_ranges(snapshot.markdown, common):
            table_edits: list[tuple[int, int, str]] = []
            sequence_count = 0
            removed_rows = 0
            rows = _complete_rows(snapshot.markdown, table, common)
            for group in _safe_row_groups(snapshot.markdown, rows):
                for cycle in _row_cycle_candidates(group):
                    redundant_start = cycle.start + cycle.unit_rows
                    table_edits.append(
                        (
                            group[redundant_start].start,
                            group[cycle.end - 1].end,
                            "",
                        )
                    )
                    sequence_count += 1
                    removed_rows += cycle.row_count - cycle.unit_rows
            if not table_edits:
                continue
            proposals.append(
                proposal_for_edits(
                    snapshot,
                    edits=tuple(table_edits),
                    reason=(
                        "M18d：删除同表连续 raw-exact 完整行副本；"
                        f"序列数={sequence_count}；删除副本行数={removed_rows}；动作=保留首周期单元。"
                    ),
                )
            )
        return tuple(proposals)

    return Modifier(
        modifier_id="govdoc.remove_repeated_html_table_rows",
        version="1.0.0",
        parameters={
            "minimum_unit_rows": _MINIMUM_UNIT_ROWS,
            "maximum_unit_rows": _MAXIMUM_UNIT_ROWS,
            "minimum_repetitions": _MINIMUM_REPETITIONS,
            "minimum_visible_length": _MINIMUM_VISIBLE_LENGTH,
            "row_equality": "raw_code_point_exact",
            "keep_first_unit": True,
            "overlap_tie_break": ("more_rows", "shorter_unit", "earlier_start"),
            "one_atomic_proposal_per_table": True,
            "protected_contexts": (
                "code",
                "html_comment",
                "nested_table",
                "incomplete_table",
                "incomplete_or_nested_tr",
                "rowspan",
                "markdown_link",
                "markdown_image",
                "non_whitespace_row_separator",
            ),
        },
        applicability=(
            "在显式闭合且无嵌套的 HTML 表格内，识别 1—20 行原始 HTML 完全相同、至少连续重复 10 次且"
            "可见文字总长至少 500 字符的周期；保留首个周期单元，只删除后续完整行副本。"
        ),
        propose=propose,
    )
