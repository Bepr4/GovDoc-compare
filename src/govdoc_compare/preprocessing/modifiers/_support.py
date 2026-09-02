"""GovDoc Modifier 共用的精确范围辅助。"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
import re
from typing import Iterable

from mdpolish import DocumentSnapshot, ProposedChange, TextEdit, TextSpan
from mdpolish.text_ranges import physical_lines

_TABLE_TAG_RE = re.compile(r"<\s*(?P<closing>/)?table\b[^<>]*>", re.IGNORECASE)
_LINK_RE = re.compile(r"!?\[[^\[\]\r\n]*\]\((?P<target>[^()\r\n]*)\)")


@dataclass(frozen=True, slots=True)
class RangeIndex:
    """提供稳定、只读的保护范围查询。"""

    spans: tuple[tuple[int, int], ...]
    starts: tuple[int, ...]

    @classmethod
    def build(cls, spans: Iterable[tuple[int, int]]) -> RangeIndex:
        ordered = sorted((start, end) for start, end in spans if start < end)
        merged: list[tuple[int, int]] = []
        for start, end in ordered:
            if merged and start <= merged[-1][1]:
                previous_start, previous_end = merged[-1]
                merged[-1] = (previous_start, max(previous_end, end))
            else:
                merged.append((start, end))
        frozen = tuple(merged)
        return cls(frozen, tuple(start for start, _ in frozen))

    def contains(self, position: int) -> bool:
        """判断字符位置是否落在保护范围内。"""
        index = bisect_right(self.starts, position) - 1
        return index >= 0 and position < self.spans[index][1]

    def overlaps(self, start: int, end: int) -> bool:
        """判断半开区间是否与任一保护范围相交。"""
        if start == end:
            return self.contains(start)
        index = bisect_right(self.starts, start) - 1
        if index >= 0 and self.spans[index][1] > start:
            return True
        next_index = index + 1
        return next_index < len(self.spans) and self.spans[next_index][0] < end

_FENCE_OPEN_RE = re.compile(r"^ {0,3}(?P<marker>`{3,}|~{3,})(?P<rest>.*)$")


def fenced_code_ranges(markdown: str) -> RangeIndex:
    """保守识别 CommonMark 风格围栏代码块。"""
    spans: list[tuple[int, int]] = []
    opening_start: int | None = None
    marker_character = ""
    marker_length = 0

    for line in physical_lines(markdown):
        content = markdown[line.content_start : line.content_end]
        if opening_start is None:
            match = _FENCE_OPEN_RE.fullmatch(content)
            if match is None:
                continue
            marker = match.group("marker")
            if marker[0] == "`" and "`" in match.group("rest"):
                continue
            opening_start = line.content_start
            marker_character = marker[0]
            marker_length = len(marker)
            continue

        close_match = re.fullmatch(
            rf" {{0,3}}{re.escape(marker_character)}{{{marker_length},}}[ \t]*",
            content,
        )
        if close_match is not None:
            spans.append((opening_start, line.full_end))
            opening_start = None
            marker_character = ""
            marker_length = 0

    if opening_start is not None:
        spans.append((opening_start, len(markdown)))
    return RangeIndex.build(spans)


def _inline_code_ranges(markdown: str, blocked_lines: RangeIndex) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for line in physical_lines(markdown):
        if blocked_lines.overlaps(line.content_start, line.full_end):
            continue
        cursor = line.content_start
        while cursor < line.content_end:
            if markdown[cursor] != "`":
                cursor += 1
                continue
            run_end = cursor + 1
            while run_end < line.content_end and markdown[run_end] == "`":
                run_end += 1
            run_length = run_end - cursor
            search = run_end
            closing_end: int | None = None
            while search < line.content_end:
                candidate = markdown.find("`", search, line.content_end)
                if candidate < 0:
                    break
                candidate_end = candidate + 1
                while candidate_end < line.content_end and markdown[candidate_end] == "`":
                    candidate_end += 1
                if candidate_end - candidate == run_length:
                    closing_end = candidate_end
                    break
                search = candidate_end
            if closing_end is None:
                # 未闭合代码跨度无法安全解析，保护到当前物理行末。
                spans.append((cursor, line.content_end))
                break
            spans.append((cursor, closing_end))
            cursor = closing_end
    return spans


def _html_comment_ranges(markdown: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    cursor = 0
    while True:
        start = markdown.find("<!--", cursor)
        if start < 0:
            break
        closing = markdown.find("-->", start + 4)
        if closing < 0:
            spans.append((start, len(markdown)))
            break
        end = closing + 3
        spans.append((start, end))
        cursor = end
    return spans


def common_protected_ranges(markdown: str) -> RangeIndex:
    """返回围栏、缩进、行内代码和 HTML 注释保护范围。"""
    fences = fenced_code_ranges(markdown)
    indented: list[tuple[int, int]] = []
    for line in physical_lines(markdown):
        if fences.overlaps(line.content_start, line.full_end):
            continue
        content = markdown[line.content_start : line.content_end]
        if content.startswith("    ") or content.startswith("\t"):
            indented.append((line.content_start, line.full_end))
    blocked_lines = RangeIndex.build((*fences.spans, *indented))
    return RangeIndex.build(
        (
            *blocked_lines.spans,
            *_inline_code_ranges(markdown, blocked_lines),
            *_html_comment_ranges(markdown),
        )
    )


def has_unescaped_pipe(text: str) -> bool:
    """判断物理行是否含未被奇数个反斜杠转义的管道符。"""
    for position, character in enumerate(text):
        if character != "|":
            continue
        backslashes = 0
        cursor = position - 1
        while cursor >= 0 and text[cursor] == "\\":
            backslashes += 1
            cursor -= 1
        if backslashes % 2 == 0:
            return True
    return False


def html_table_ranges(markdown: str, common: RangeIndex) -> RangeIndex:
    """保守返回 HTML table 范围；未闭合开标签保护到文档末尾。"""
    stack: list[int] = []
    spans: list[tuple[int, int]] = []
    lines = physical_lines(markdown)
    for match in _TABLE_TAG_RE.finditer(markdown):
        if common.overlaps(match.start(), match.end()):
            continue
        if not match.group("closing"):
            stack.append(match.start())
            continue
        if stack:
            spans.append((stack.pop(), match.end()))
            continue
        for line in lines:
            if line.content_start <= match.start() < line.full_end:
                spans.append((line.content_start, line.full_end))
                break
    if stack:
        spans.append((min(stack), len(markdown)))
    return RangeIndex.build(spans)


def _is_escaped(text: str, position: int) -> bool:
    backslashes = 0
    cursor = position - 1
    while cursor >= 0 and text[cursor] == "\\":
        backslashes += 1
        cursor -= 1
    return backslashes % 2 == 1


def _html_ranges(text: str, offset: int) -> tuple[list[tuple[int, int]], bool]:
    spans: list[tuple[int, int]] = []
    cursor = 0
    while True:
        start = text.find("<", cursor)
        if start < 0:
            return spans, False
        end = text.find(">", start + 1)
        if end < 0 or text.find("<", start + 1, end) >= 0:
            return spans, True
        spans.append((offset + start, offset + end + 1))
        cursor = end + 1


def _link_destination_ranges(
    text: str,
    offset: int,
) -> tuple[list[tuple[int, int]], bool]:
    matches = tuple(_LINK_RE.finditer(text))
    spans = [
        (offset + match.start("target"), offset + match.end("target"))
        for match in matches
    ]
    for marker in re.finditer(r"\]\(", text):
        if not any(match.start() <= marker.start() < match.end() for match in matches):
            return spans, True
    return spans, False


def _paired_escape_math_ranges(
    text: str,
    offset: int,
    opening: str,
    closing: str,
) -> tuple[list[tuple[int, int]], bool]:
    spans: list[tuple[int, int]] = []
    cursor = 0
    while cursor < len(text):
        opening_at = text.find(opening, cursor)
        closing_at = text.find(closing, cursor)
        if closing_at >= 0 and (opening_at < 0 or closing_at < opening_at):
            return spans, True
        if opening_at < 0:
            return spans, False
        closing_at = text.find(closing, opening_at + len(opening))
        if closing_at < 0:
            return spans, True
        end = closing_at + len(closing)
        spans.append((offset + opening_at, offset + end))
        cursor = end
    return spans, False


def _dollar_math_ranges(
    text: str,
    offset: int,
) -> tuple[list[tuple[int, int]], bool]:
    tokens: list[tuple[int, int]] = []
    cursor = 0
    while cursor < len(text):
        if text[cursor] != "$" or _is_escaped(text, cursor):
            cursor += 1
            continue
        end = cursor + 1
        while end < len(text) and text[end] == "$":
            end += 1
        if end - cursor > 2:
            return [], True
        tokens.append((cursor, end))
        cursor = end

    spans: list[tuple[int, int]] = []
    token_index = 0
    while token_index < len(tokens):
        if token_index + 1 >= len(tokens):
            return spans, True
        opening, opening_end = tokens[token_index]
        closing, closing_end = tokens[token_index + 1]
        if opening_end - opening != closing_end - closing:
            return spans, True
        spans.append((offset + opening, offset + closing_end))
        token_index += 2
    return spans, False


def sensitive_ranges(text: str, offset: int) -> tuple[RangeIndex, bool]:
    """返回单行 HTML、链接目标和公式范围；边界异常时失败关闭。"""
    html, malformed_html = _html_ranges(text, offset)
    links, malformed_links = _link_destination_ranges(text, offset)
    parentheses, malformed_parentheses = _paired_escape_math_ranges(
        text,
        offset,
        r"\(",
        r"\)",
    )
    brackets, malformed_brackets = _paired_escape_math_ranges(
        text,
        offset,
        r"\[",
        r"\]",
    )
    dollars, malformed_dollars = _dollar_math_ranges(text, offset)
    return RangeIndex.build((*html, *links, *parentheses, *brackets, *dollars)), any(
        (
            malformed_html,
            malformed_links,
            malformed_parentheses,
            malformed_brackets,
            malformed_dollars,
        )
    )


def proposal_for_edit(
    snapshot: DocumentSnapshot,
    *,
    start: int,
    end: int,
    replacement: str,
    reason: str,
) -> ProposedChange:
    """构造绑定当前快照的一条精确修改提议。"""
    return ProposedChange(
        snapshot_sha256=snapshot.sha256,
        reason=reason,
        edits=(
            TextEdit(
                snapshot_sha256=snapshot.sha256,
                span=TextSpan(start, end),
                expected_text=snapshot.markdown[start:end],
                replacement=replacement,
            ),
        ),
    )


def proposal_for_edits(
    snapshot: DocumentSnapshot,
    *,
    edits: tuple[tuple[int, int, str], ...],
    reason: str,
) -> ProposedChange:
    """把同一语义动作的多处不相交编辑绑定为原子提议。"""
    return ProposedChange(
        snapshot_sha256=snapshot.sha256,
        reason=reason,
        edits=tuple(
            TextEdit(
                snapshot_sha256=snapshot.sha256,
                span=TextSpan(start, end),
                expected_text=snapshot.markdown[start:end],
                replacement=replacement,
            )
            for start, end, replacement in edits
        ),
    )
