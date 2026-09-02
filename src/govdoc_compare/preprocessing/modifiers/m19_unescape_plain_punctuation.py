"""M19：还原普通可见文字中的窄标点转义。"""

from __future__ import annotations

import re

from mdpolish import DocumentSnapshot, Modifier, ProposedChange
from mdpolish.text_ranges import physical_lines

from ._support import (
    common_protected_ranges,
    has_unescaped_pipe,
    html_table_ranges,
    proposal_for_edit,
    sensitive_ranges,
)

_ESCAPED_PUNCTUATION_RE = re.compile(r"(?<!\\)\\(?P<punctuation>[~#*])")
_REASON = {
    "~": "删除普通文字中波浪号前的多余 Markdown 反斜杠。",
    "#": "删除普通文字中井号前的多余 Markdown 反斜杠。",
    "*": "删除普通文字中孤立星号前的多余 Markdown 反斜杠。",
}


def build_m19_modifier() -> Modifier:
    """构造 M19 Modifier。"""

    def propose(snapshot: DocumentSnapshot) -> tuple[ProposedChange, ...]:
        markdown = snapshot.markdown
        common = common_protected_ranges(markdown)
        html_tables = html_table_ranges(markdown, common)
        proposals: list[ProposedChange] = []

        for line in physical_lines(markdown):
            text = markdown[line.content_start : line.content_end]
            if not any(token in text for token in (r"\~", r"\#", r"\*")):
                continue
            if has_unescaped_pipe(text) or html_tables.overlaps(
                line.content_start,
                line.content_end,
            ):
                continue

            sensitive, malformed = sensitive_ranges(text, line.content_start)
            if malformed:
                continue
            for match in _ESCAPED_PUNCTUATION_RE.finditer(text):
                punctuation = match.group("punctuation")
                start = line.content_start + match.start()
                end = line.content_start + match.end()
                if start == line.content_start or end >= line.content_end:
                    continue
                if not (markdown[start - 1].isalnum() and markdown[end].isalnum()):
                    continue
                if punctuation == "*" and text.count("*") != 1:
                    continue
                if common.overlaps(start, end) or sensitive.overlaps(start, end):
                    continue
                proposals.append(
                    proposal_for_edit(
                        snapshot,
                        start=start,
                        end=end,
                        replacement=punctuation,
                        reason=_REASON[punctuation],
                    )
                )

        return tuple(proposals)

    return Modifier(
        modifier_id="govdoc.unescape_plain_punctuation",
        version="1.0.0",
        parameters={
            "replacements": {r"\~": "~", r"\#": "#", r"\*": "*"},
            "backslash_run_length": 1,
            "left_character": "str.isalnum",
            "right_character": "str.isalnum",
            "asterisk_total_per_line": 1,
            "unescaped_pipe_line_policy": "preserve",
            "html_table_policy": "preserve_block",
            "protected_contexts": (
                "code",
                "html_comment",
                "html_tag",
                "link_or_image_destination",
                "math",
            ),
            "malformed_context_policy": "preserve_line_candidates",
        },
        applicability=(
            "把普通可见文字中字母或数字之间、前面恰好一个反斜杠的 \\~ 和 \\# 还原为标点，"
            "并在整行只有一个星号时同样还原 \\*；保留代码、HTML、表格、链接或图片目标、"
            "公式、多星号行、其他转义和无法安全解析的行。"
        ),
        propose=propose,
    )
