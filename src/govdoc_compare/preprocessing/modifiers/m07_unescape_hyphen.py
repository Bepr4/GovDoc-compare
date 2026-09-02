"""M07：还原普通编号中的多余反斜杠连字符。"""

from __future__ import annotations

import re

from mdpolish import DocumentSnapshot, Modifier, ProposedChange
from mdpolish.text_ranges import physical_lines

from ._support import (
    common_protected_ranges,
    html_table_ranges,
    proposal_for_edit,
    sensitive_ranges,
)

_ESCAPED_HYPHEN_RE = re.compile(r"\\-")
_REASON = "删除字母或数字之间连字符前的多余 Markdown 反斜杠。"


def build_m07_modifier() -> Modifier:
    """构造 M07 Modifier。"""

    def propose(snapshot: DocumentSnapshot) -> tuple[ProposedChange, ...]:
        markdown = snapshot.markdown
        common = common_protected_ranges(markdown)
        html_tables = html_table_ranges(markdown, common)
        proposals: list[ProposedChange] = []
        for line in physical_lines(markdown):
            text = markdown[line.content_start : line.content_end]
            if r"\-" not in text:
                continue
            sensitive, malformed = sensitive_ranges(text, line.content_start)
            if malformed:
                continue
            for match in _ESCAPED_HYPHEN_RE.finditer(text):
                start = line.content_start + match.start()
                end = line.content_start + match.end()
                if start == line.content_start or end >= line.content_end:
                    continue
                if not (markdown[start - 1].isalnum() and markdown[end].isalnum()):
                    continue
                if (
                    common.overlaps(start, end)
                    or html_tables.overlaps(start, end)
                    or sensitive.overlaps(start, end)
                ):
                    continue
                proposals.append(
                    proposal_for_edit(
                        snapshot,
                        start=start,
                        end=end,
                        replacement="-",
                        reason=_REASON,
                    )
                )
        return tuple(proposals)

    return Modifier(
        modifier_id="govdoc.unescape_hyphen",
        version="1.0.0",
        parameters={
            "left_character": "str.isalnum",
            "right_character": "str.isalnum",
            "replacement": "-",
            "protected_contexts": (
                "code",
                "html_comment",
                "html_tag",
                "html_table_block",
                "link_or_image_destination",
                "math",
            ),
            "malformed_context_policy": "preserve_line_candidates",
        },
        applicability=(
            "把普通可见文字中左右紧邻 Unicode 字母或数字的 \\- 还原为 -；"
            "保留列表逃逸、代码、HTML、链接或图片目标、公式和无法安全解析的行。"
        ),
        propose=propose,
    )
