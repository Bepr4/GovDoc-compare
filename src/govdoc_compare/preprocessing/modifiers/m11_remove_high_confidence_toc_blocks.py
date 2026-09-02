"""M11：删除高置信多行目录块。"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
import re

from mdpolish import DocumentSnapshot, Modifier, ProposedChange
from mdpolish.text_ranges import PhysicalLine, physical_lines

from ._support import (
    RangeIndex,
    common_protected_ranges,
    has_unescaped_pipe,
    html_table_ranges,
    proposal_for_edit,
    sensitive_ranges,
)

_ATX_RE = re.compile(r"#{1,6}(?:[ \t]+|$)")
_UNORDERED_LIST_RE = re.compile(r"[-+*][ \t]+")
_ORDERED_LIST_RE = re.compile(r"(?P<marker>[0-9]{1,9}[.)])[ \t]+")
_REFERENCE_LINK_RE = re.compile(r"!?\[[^\]\r\n]*\]\[[^\]\r\n]*\]")
_PAGE_DIGITS = r"[0-9０-９]+"
_ENTRY_RE = re.compile(
    rf"(?P<title>.+?)[ \t]*(?P<leader>[.·…]{{6,}})[ \t]*"
    rf"(?:(?P<wrapper>[-–—])[ \t]*(?P<wrapped>{_PAGE_DIGITS})[ \t]*(?P=wrapper)"
    rf"|(?P<bare>{_PAGE_DIGITS}))[ \t]*"
)
_LEADER_RE = re.compile(r"[.·…]{6,}")
_ARABIC_FLAT_RE = re.compile(
    r"^(?:(?P<open>[(（])(?P<parenthesized>[0-9０-９]+)(?P<close>[)）])"
    r"|(?P<plain>[0-9０-９]+)(?P<separator>[.)、]))(?:[ \t]+|$)"
)
_ARABIC_HIERARCHICAL_RE = re.compile(
    r"^(?P<number>[0-9０-９]+(?:\.[0-9０-９]+)+)(?:[ \t]+|$)"
)
_ARABIC_BARE_RE = re.compile(r"^(?P<number>[0-9０-９]+)[ \t]+")
_CHINESE_FLAT_RE = re.compile(
    r"^(?:(?P<open>[(（])(?P<parenthesized>[零〇一二三四五六七八九十百两]+)(?P<close>[)）])"
    r"|(?P<plain>[零〇一二三四五六七八九十百两]+)(?P<separator>[.、]))(?:[ \t]+|$)"
)

_HEADING_ALLOWLIST = frozenset(("目录", "投标文件目录"))
_LEADER_CHARACTERS = (".", "·", "…")
_PAGE_WRAPPERS = ("-", "–", "—")
_MINIMUM_ENTRIES = 3
_MAXIMUM_BLANK_LINES = 2
_MINIMUM_REAPPEARANCE_LENGTH = 8
_CHINESE_DIGITS = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}


@dataclass(frozen=True, slots=True)
class _VisibleLine:
    body: str
    ordered_marker: str | None
    wrapper: str

    @property
    def title(self) -> str:
        if self.ordered_marker is None:
            return self.body
        return f"{self.ordered_marker} {self.body}"


@dataclass(frozen=True, slots=True)
class _TocEntry:
    line_index: int
    content_start: int
    content_end: int
    title: str
    normalized_title: str
    page: int


@dataclass(frozen=True, slots=True)
class _NumberToken:
    scheme: str
    shape: str
    components: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class _TocBlock:
    entries: tuple[_TocEntry, ...]
    header_line_index: int | None
    evidence_ids: tuple[str, ...]


def _ascii_number(text: str) -> int:
    return int(text.translate(str.maketrans("０１２３４５６７８９", "0123456789")))


def _visible_line(content: str, *, strip_ordered_marker: bool = False) -> _VisibleLine | None:
    indent = min(len(content) - len(content.lstrip(" ")), 3)
    if content[:indent] != " " * indent:
        return None
    rest = content[indent:]
    if not rest or rest.startswith(("\t", ">")):
        return None

    wrapper = "plain"
    ordered_marker: str | None = None
    match = _ATX_RE.match(rest)
    if match is not None:
        wrapper = "atx_heading"
        rest = rest[match.end() :]
    else:
        match = _UNORDERED_LIST_RE.match(rest)
        if match is not None:
            wrapper = "unordered_list"
            rest = rest[match.end() :]
        else:
            match = _ORDERED_LIST_RE.match(rest)
            if match is not None:
                wrapper = "ordered_list"
                if not strip_ordered_marker:
                    ordered_marker = match.group("marker")
                rest = rest[match.end() :]

    rest = rest.rstrip(" \t")
    if wrapper == "atx_heading":
        rest = re.sub(r"[ \t]+#{1,}[ \t]*$", "", rest)
    if not rest:
        return None
    return _VisibleLine(rest, ordered_marker, wrapper)


def _line_is_supported(
    markdown: str,
    line: PhysicalLine,
    common: RangeIndex,
    tables: RangeIndex,
) -> bool:
    if common.overlaps(line.content_start, line.full_end):
        return False
    if tables.overlaps(line.content_start, line.full_end):
        return False
    content = markdown[line.content_start : line.content_end]
    if not content or has_unescaped_pipe(content):
        return False
    visible = content.lstrip(" ")
    if visible.startswith(("\t", ">")) or len(content) - len(visible) > 3:
        return False
    sensitive, malformed = sensitive_ranges(content, line.content_start)
    if malformed or sensitive.spans:
        return False
    if _REFERENCE_LINK_RE.search(content) is not None or "![" in content:
        return False
    return True


def _parse_entry(
    markdown: str,
    line: PhysicalLine,
    line_index: int,
    supported: bool,
) -> _TocEntry | None:
    if not supported:
        return None
    content = markdown[line.content_start : line.content_end]
    visible = _visible_line(content)
    if visible is None:
        return None
    match = _ENTRY_RE.fullmatch(visible.body)
    if match is None:
        return None
    raw_title = match.group("title").strip(" \t")
    if not raw_title or not any(character.isalnum() for character in raw_title):
        return None
    # 更早的长点线通常表示一行压入了多个目录项；首版整行失败关闭。
    if _LEADER_RE.search(raw_title) is not None:
        return None
    page_text = match.group("wrapped") or match.group("bare")
    title = raw_title
    if visible.ordered_marker is not None:
        title = f"{visible.ordered_marker} {title}"
    return _TocEntry(
        line_index=line_index,
        content_start=line.content_start,
        content_end=line.content_end,
        title=title,
        normalized_title=_normalize_title(title),
        page=_ascii_number(page_text),
    )


def _normalize_title(text: str) -> str:
    return " ".join(text.split())


def _normalized_visible_text(content: str) -> str | None:
    visible = _visible_line(content)
    if visible is None:
        return None
    return _normalize_title(visible.title)


def _structural_blocks(
    entries: tuple[_TocEntry, ...],
    blank_lines: tuple[bool, ...],
) -> tuple[tuple[_TocEntry, ...], ...]:
    blocks: list[tuple[_TocEntry, ...]] = []
    current: list[_TocEntry] = []
    for entry in entries:
        if current:
            previous = current[-1]
            gap = entry.line_index - previous.line_index - 1
            can_continue = (
                0 <= gap <= _MAXIMUM_BLANK_LINES
                and all(blank_lines[index] for index in range(previous.line_index + 1, entry.line_index))
                and entry.page >= previous.page
            )
            if not can_continue:
                if len(current) >= _MINIMUM_ENTRIES:
                    blocks.append(tuple(current))
                current = []
        current.append(entry)
    if len(current) >= _MINIMUM_ENTRIES:
        blocks.append(tuple(current))
    return tuple(blocks)


def _dedicated_heading(
    markdown: str,
    lines: tuple[PhysicalLine, ...],
    supported_lines: tuple[bool, ...],
    first_entry_index: int,
) -> int | None:
    cursor = first_entry_index - 1
    blanks = 0
    while cursor >= 0 and blanks <= _MAXIMUM_BLANK_LINES:
        content = markdown[lines[cursor].content_start : lines[cursor].content_end]
        if not content.strip():
            blanks += 1
            cursor -= 1
            continue
        if not supported_lines[cursor]:
            return None
        visible = _visible_line(content, strip_ordered_marker=True)
        if visible is None:
            return None
        normalized = visible.body.replace(" ", "").replace("\t", "").replace("　", "")
        return cursor if normalized in _HEADING_ALLOWLIST else None
    return None


def _parse_chinese_integer(text: str) -> int | None:
    if not text or any(character not in _CHINESE_DIGITS and character not in "十百" for character in text):
        return None
    if "百" not in text and "十" not in text:
        digits = "".join(str(_CHINESE_DIGITS[character]) for character in text)
        return int(digits)

    total = 0
    current = 0
    for character in text:
        if character in _CHINESE_DIGITS:
            current = _CHINESE_DIGITS[character]
            continue
        unit = 100 if character == "百" else 10
        total += (current or 1) * unit
        current = 0
    return total + current


def _number_token(title: str) -> _NumberToken | None:
    match = _ARABIC_HIERARCHICAL_RE.match(title)
    if match is not None:
        return _NumberToken(
            "hierarchical_arabic",
            "dot_components",
            tuple(_ascii_number(part) for part in match.group("number").split(".")),
        )
    match = _ARABIC_FLAT_RE.match(title)
    if match is not None:
        if match.group("parenthesized") is not None:
            if (match.group("open"), match.group("close")) not in {("(", ")"), ("（", "）")}:
                return None
            value = _ascii_number(match.group("parenthesized"))
            shape = f"parenthesized:{match.group('open')}{match.group('close')}"
        else:
            value = _ascii_number(match.group("plain"))
            shape = f"separator:{match.group('separator')}"
        return _NumberToken("flat_arabic", shape, (value,))
    match = _CHINESE_FLAT_RE.match(title)
    if match is not None:
        raw = match.group("parenthesized") or match.group("plain")
        value = _parse_chinese_integer(raw)
        if value is None:
            return None
        if match.group("parenthesized") is not None:
            if (match.group("open"), match.group("close")) not in {("(", ")"), ("（", "）")}:
                return None
            shape = f"parenthesized:{match.group('open')}{match.group('close')}"
        else:
            shape = f"separator:{match.group('separator')}"
        return _NumberToken("flat_chinese", shape, (value,))
    match = _ARABIC_BARE_RE.match(title)
    if match is not None:
        return _NumberToken(
            "hierarchical_arabic",
            "dot_components",
            (_ascii_number(match.group("number")),),
        )
    return None


def _valid_hierarchical_transition(
    previous: tuple[int, ...],
    current: tuple[int, ...],
) -> bool:
    if len(current) == len(previous):
        return current[:-1] == previous[:-1] and current[-1] == previous[-1] + 1
    if len(current) == len(previous) + 1:
        return current[:-1] == previous and current[-1] == 1
    if len(current) < len(previous):
        return (
            current[:-1] == previous[: len(current) - 1]
            and current[-1] == previous[len(current) - 1] + 1
        )
    return False


def _has_complete_numbering(entries: tuple[_TocEntry, ...]) -> bool:
    tokens = tuple(_number_token(entry.title) for entry in entries)
    if any(token is None for token in tokens):
        return False
    concrete = tuple(token for token in tokens if token is not None)
    first = concrete[0]
    if any(token.scheme != first.scheme or token.shape != first.shape for token in concrete[1:]):
        return False
    for previous, current in zip(concrete, concrete[1:], strict=False):
        if first.scheme.startswith("flat_"):
            if current.components[0] != previous.components[0] + 1:
                return False
        elif not _valid_hierarchical_transition(previous.components, current.components):
            return False
    return True


def _recurrence_index(
    markdown: str,
    lines: tuple[PhysicalLine, ...],
    supported_lines: tuple[bool, ...],
    entry_lines: frozenset[int],
) -> dict[str, tuple[int, ...]]:
    mutable: dict[str, list[int]] = {}
    for index, line in enumerate(lines):
        if not supported_lines[index] or index in entry_lines:
            continue
        content = markdown[line.content_start : line.content_end]
        normalized = _normalized_visible_text(content)
        if normalized is None:
            continue
        mutable.setdefault(normalized, []).append(index)
    return {text: tuple(indexes) for text, indexes in mutable.items()}


def _has_later_recurrence(
    entries: tuple[_TocEntry, ...],
    recurrence: dict[str, tuple[int, ...]],
) -> bool:
    final_line = entries[-1].line_index
    for entry in entries:
        if sum(not character.isspace() for character in entry.normalized_title) < _MINIMUM_REAPPEARANCE_LENGTH:
            continue
        indexes = recurrence.get(entry.normalized_title, ())
        if bisect_right(indexes, final_line) < len(indexes):
            return True
    return False


def _high_confidence_blocks(markdown: str) -> tuple[_TocBlock, ...]:
    lines = physical_lines(markdown)
    common = common_protected_ranges(markdown)
    tables = html_table_ranges(markdown, common)
    supported_lines = tuple(
        _line_is_supported(markdown, line, common, tables) for line in lines
    )
    blank_lines = tuple(
        not markdown[line.content_start : line.content_end].strip() for line in lines
    )
    entries = tuple(
        entry
        for index, line in enumerate(lines)
        if (
            entry := _parse_entry(
                markdown,
                line,
                index,
                supported_lines[index],
            )
        )
        is not None
    )
    structural = _structural_blocks(entries, blank_lines)
    recurrence = _recurrence_index(
        markdown,
        lines,
        supported_lines,
        frozenset(entry.line_index for entry in entries),
    )

    blocks: list[_TocBlock] = []
    claimed_headers: set[int] = set()
    for candidate in structural:
        heading = _dedicated_heading(
            markdown,
            lines,
            supported_lines,
            candidate[0].line_index,
        )
        if heading in claimed_headers:
            heading = None
        evidence: list[str] = []
        if heading is not None:
            evidence.append("dedicated_heading")
        if _has_complete_numbering(candidate):
            evidence.append("complete_numbering")
        if _has_later_recurrence(candidate, recurrence):
            evidence.append("later_exact_recurrence")
        if not evidence:
            continue
        if heading is not None:
            claimed_headers.add(heading)
        blocks.append(_TocBlock(candidate, heading, tuple(evidence)))
    return tuple(blocks)


def build_m11_modifier() -> Modifier:
    """构造删除高置信目录块的 M11。"""

    def propose(snapshot: DocumentSnapshot) -> tuple[ProposedChange, ...]:
        lines = physical_lines(snapshot.markdown)
        proposals: list[ProposedChange] = []
        for block in _high_confidence_blocks(snapshot.markdown):
            start_line = (
                block.header_line_index
                if block.header_line_index is not None
                else block.entries[0].line_index
            )
            first_page = block.entries[0].page
            last_page = block.entries[-1].page
            proposals.append(
                proposal_for_edit(
                    snapshot,
                    start=lines[start_line].content_start,
                    end=block.entries[-1].content_end,
                    replacement="",
                    reason=(
                        "M11：删除高置信目录块；"
                        f"条目数={len(block.entries)}；页码={first_page}-{last_page}；"
                        f"证据={','.join(block.evidence_ids)}；动作=整块删除。"
                    ),
                )
            )
        return tuple(proposals)

    return Modifier(
        modifier_id="govdoc.remove_high_confidence_toc_blocks",
        version="1.0.0",
        parameters={
            "supported_line_wrappers": (
                "plain",
                "atx_heading",
                "unordered_list",
                "ordered_list",
            ),
            "leader_characters": _LEADER_CHARACTERS,
            "minimum_leader_length": 6,
            "page_digits": ("ascii", "fullwidth"),
            "page_wrappers": _PAGE_WRAPPERS,
            "paired_page_wrapper_required": True,
            "minimum_entries": _MINIMUM_ENTRIES,
            "maximum_blank_lines_between_entries": _MAXIMUM_BLANK_LINES,
            "page_order": "non_decreasing",
            "confidence_evidence_any": (
                "dedicated_heading",
                "complete_numbering",
                "later_exact_recurrence",
            ),
            "heading_allowlist": tuple(sorted(_HEADING_ALLOWLIST)),
            "heading_maximum_blank_lines": _MAXIMUM_BLANK_LINES,
            "numbering_schemes": (
                "flat_arabic",
                "flat_chinese",
                "hierarchical_arabic",
            ),
            "minimum_reappearance_length": _MINIMUM_REAPPEARANCE_LENGTH,
            "reappearance_match": "same_document_later_line_exact_collapsed_whitespace",
            "protected_contexts": (
                "code",
                "html_comment",
                "blockquote",
                "html_table_block",
                "gfm_table_candidate",
                "html_or_math",
                "markdown_link",
                "markdown_image",
                "malformed_structure",
                "single_line_compressed_toc",
                "mixed_content_line",
            ),
            "one_atomic_proposal_per_block": True,
            "edit_policy": "delete_block_content_preserve_final_line_ending",
        },
        applicability=(
            "删除至少三条完整多行目录项、页码单调不减且具有专用目录标题、完整编号体系或后续正文精确重现证据之一的"
            "高置信目录块；保留末行换行与全部不支持、混合或结构不确定内容。"
        ),
        propose=propose,
    )
