"""M18b：删除灾难性视觉填充行。"""

from __future__ import annotations

from mdpolish import DocumentSnapshot, Modifier, ProposedChange

from ._pollution_support import fill_spans, pollution_lines, proposal_for_pollution_spans

_FILL_CHARACTERS = frozenset(".·…_-–—~＊*•●○▪▫□■─━ \t")
_MINIMUM_SPAN_LENGTH = 500


def build_m18b_modifier() -> Modifier:
    """构造 M18b Modifier。"""

    def propose(snapshot: DocumentSnapshot) -> tuple[ProposedChange, ...]:
        proposals: list[ProposedChange] = []
        for line in pollution_lines(snapshot.markdown, support_ordered_list=True):
            spans = fill_spans(
                line.body,
                fill_characters=_FILL_CHARACTERS,
                minimum_span_length=_MINIMUM_SPAN_LENGTH,
            )
            if not spans:
                continue
            proposals.append(
                proposal_for_pollution_spans(
                    snapshot,
                    line=line,
                    body_spans=spans,
                    rule_id="M18b",
                    evidence_type="灾难性视觉填充区间",
                )
            )
        return tuple(proposals)

    return Modifier(
        modifier_id="govdoc.remove_visual_fill",
        version="2.0.0",
        parameters={
            "fill_characters": tuple(sorted(_FILL_CHARACTERS)),
            "minimum_span_length": _MINIMUM_SPAN_LENGTH,
            "select_all_non_overlapping_spans": True,
            "residue_without_text": ("whitespace", "unicode_punctuation", "unicode_symbol"),
            "supported_line_wrappers": (
                "plain",
                "atx_heading",
                "unordered_list",
                "ordered_list",
            ),
            "protected_contexts": (
                "code",
                "html_comment",
                "html_table_block",
                "gfm_table_candidate",
                "html_tag",
                "markdown_link",
                "markdown_image",
                "blockquote",
                "unsupported_markdown_wrapper",
            ),
            "edit_policy": "delete_spans_then_classify_residue",
            "preserve_line_ending": True,
        },
        applicability=(
            "删除批准视觉填充字符组成且长度至少 500 字符的全部最大连续区间；保留区间外正文，"
            "仅在正文为空、纯空白或纯 Unicode 标点/符号时删除完整行内容。"
        ),
        propose=propose,
    )
