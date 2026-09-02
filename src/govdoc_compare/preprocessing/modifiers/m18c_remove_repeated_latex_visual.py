"""M18c：删除重复 LaTeX 视觉命令主导的退化行。"""

from __future__ import annotations

import re

from mdpolish import DocumentSnapshot, Modifier, ProposedChange

from ._pollution_support import (
    all_periodic_spans,
    periodic_spans_with_fragments,
    pollution_lines,
    proposal_for_pollution_spans,
)

_COMMANDS = (
    r"\textcolor",
    r"\rightarrow",
    r"\leftarrow",
    r"\to",
    r"\cdots",
    r"\ldots",
    r"\dots",
)
_COMMAND_RE = re.compile(r"\\(?:textcolor|rightarrow|leftarrow|to|cdots|ldots|dots)\b")
_MINIMUM_UNIT_LENGTH = 2
_MAXIMUM_UNIT_LENGTH = 64
_MINIMUM_REPETITIONS = 10
_MINIMUM_SPAN_LENGTH = 500


def build_m18c_modifier() -> Modifier:
    """构造 M18c Modifier。"""

    def propose(snapshot: DocumentSnapshot) -> tuple[ProposedChange, ...]:
        proposals: list[ProposedChange] = []
        for line in pollution_lines(snapshot.markdown, support_ordered_list=True):
            if _COMMAND_RE.search(line.body) is None:
                continue
            spans = all_periodic_spans(
                line.body,
                minimum_unit_length=_MINIMUM_UNIT_LENGTH,
                maximum_unit_length=_MAXIMUM_UNIT_LENGTH,
                minimum_repetitions=_MINIMUM_REPETITIONS,
                minimum_span_length=_MINIMUM_SPAN_LENGTH,
                unit_is_supported=lambda unit: _COMMAND_RE.search(unit) is not None,
            )
            if not spans:
                continue
            final_spans = periodic_spans_with_fragments(line.body, spans)
            proposals.append(
                proposal_for_pollution_spans(
                    snapshot,
                    line=line,
                    body_spans=final_spans,
                    rule_id="M18c",
                    evidence_type="重复 LaTeX 视觉命令精确周期区间",
                )
            )
        return tuple(proposals)

    return Modifier(
        modifier_id="govdoc.remove_repeated_latex_visual",
        version="2.0.0",
        parameters={
            "commands": _COMMANDS,
            "minimum_unit_length": _MINIMUM_UNIT_LENGTH,
            "maximum_unit_length": _MAXIMUM_UNIT_LENGTH,
            "minimum_repetitions": _MINIMUM_REPETITIONS,
            "minimum_span_length": _MINIMUM_SPAN_LENGTH,
            "overlap_tie_break": ("longer_span", "shorter_unit", "earlier_start"),
            "select_all_non_overlapping_spans": True,
            "delete_proven_period_fragments": True,
            "residue_without_text": ("whitespace", "unicode_punctuation", "unicode_symbol"),
            "unicode_normalization": None,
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
            "删除含批准 LaTeX 视觉命令、由 2—64 字符固定周期连续循环至少 10 次且范围至少 500 字符的全部"
            "互不重叠证据区间；保留区间外正文，仅在正文为空、纯空白、纯 Unicode 标点/符号或已证明周期残片时"
            "删除完整行内容。"
        ),
        propose=propose,
    )
