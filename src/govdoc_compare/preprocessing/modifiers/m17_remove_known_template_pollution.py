"""M17：删除已确认固定模板污染行。"""

from __future__ import annotations

import hashlib
import re

from mdpolish import DocumentSnapshot, Modifier, ProposedChange

from ._pollution_support import pollution_lines
from ._support import proposal_for_edit

_TEMPLATE_PATTERNS = (
    ("quick_brown_fox", re.compile(r"quick brown fox", re.IGNORECASE | re.ASCII)),
    ("pythagorean", re.compile(r"Pythagorean", re.IGNORECASE | re.ASCII)),
    ("steps_are", re.compile(r"The steps are:", re.IGNORECASE | re.ASCII)),
    ("agree_to_be", re.compile(r"Agree to be", re.IGNORECASE | re.ASCII)),
)
_ANONYMIZED_BODY_SHA256 = "4b8af1803b7ab20eff0d84d3d173ac67eebd5ce05ff789cb3a0aab2865d15b66"


def build_m17_modifier() -> Modifier:
    """构造 M17 Modifier。"""

    def propose(snapshot: DocumentSnapshot) -> tuple[ProposedChange, ...]:
        proposals: list[ProposedChange] = []
        for line in pollution_lines(snapshot.markdown):
            template_ids = [
                template_id
                for template_id, pattern in _TEMPLATE_PATTERNS
                if pattern.search(line.body)
            ]
            if hashlib.sha256(line.body.encode("utf-8")).hexdigest() == _ANONYMIZED_BODY_SHA256:
                template_ids.append("anonymized_zh_template")
            if not template_ids:
                continue
            proposals.append(
                proposal_for_edit(
                    snapshot,
                    start=line.content_start,
                    end=line.content_end,
                    replacement="",
                    reason=f"M17：删除已确认固定模板污染行：{', '.join(template_ids)}。",
                )
            )
        return tuple(proposals)

    return Modifier(
        modifier_id="govdoc.remove_known_template_pollution",
        version="2.0.0",
        parameters={
            "ascii_case_sensitive": False,
            "template_patterns": tuple(
                {"template_id": template_id, "pattern": pattern.pattern}
                for template_id, pattern in _TEMPLATE_PATTERNS
            ),
            "anonymized_body_sha256": (_ANONYMIZED_BODY_SHA256,),
            "supported_line_wrappers": ("plain", "atx_heading", "unordered_list"),
            "delete_full_line_content": True,
            "preserve_line_ending": True,
            "protected_contexts": (
                "code",
                "html_comment",
                "html_table_block",
                "gfm_table_candidate",
                "html_tag",
                "markdown_link",
                "markdown_image",
                "unsupported_markdown_wrapper",
            ),
        },
        applicability=(
            "删除普通物理行、ATX 标题或无序列表项中命中四类强模板或批准完整正文摘要的完整行内容；"
            "不再仅凭两个通用英语短语删除正文，并保留代码、HTML、表格、链接、图片和不支持的 Markdown 结构。"
        ),
        propose=propose,
    )
