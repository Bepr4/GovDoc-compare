"""M05：去除精确居中 div 外壳。"""

from __future__ import annotations

from dataclasses import dataclass
import re

from mdpolish import DocumentSnapshot, Modifier, ProposedChange

from ._support import RangeIndex, common_protected_ranges, fenced_code_ranges, proposal_for_edits

_DIV_TAG_RE = re.compile(r"<(?P<closing>/)?div(?P<body>(?:\s[^<>]*?)?)>", re.IGNORECASE)
_TARGET_OPENING = '<div align="center">'
_TARGET_CLOSING = "</div>"
_REASON = "删除精确居中 div 的成对外壳，并逐字保留其内部内容。"


@dataclass(frozen=True, slots=True)
class _OpeningTag:
    start: int
    end: int
    is_target: bool


def build_m05_modifier() -> Modifier:
    """构造 M05 Modifier。"""

    def propose(snapshot: DocumentSnapshot) -> tuple[ProposedChange, ...]:
        markdown = snapshot.markdown
        protected = common_protected_ranges(markdown)
        fences = fenced_code_ranges(markdown)
        stack: list[_OpeningTag] = []
        pairs: list[tuple[_OpeningTag, int, int]] = []
        matched_tag_spans: list[tuple[int, int]] = []

        for match in _DIV_TAG_RE.finditer(markdown):
            if protected.overlaps(match.start(), match.end()):
                continue
            matched_tag_spans.append((match.start(), match.end()))
            tag = match.group(0)
            if not match.group("closing"):
                if match.group("body").rstrip().endswith("/"):
                    return ()
                stack.append(_OpeningTag(match.start(), match.end(), tag == _TARGET_OPENING))
                continue
            if match.group("body").strip():
                return ()
            if not stack:
                return ()
            opening = stack.pop()
            if opening.is_target and tag == _TARGET_CLOSING:
                pairs.append((opening, match.start(), match.end()))

        matched_tags = RangeIndex.build(matched_tag_spans)
        for marker in re.finditer(r"</?div\b", markdown, re.IGNORECASE):
            if protected.contains(marker.start()):
                continue
            if not matched_tags.contains(marker.start()):
                return ()

        if stack:
            return ()

        proposals: list[ProposedChange] = []
        for opening, closing_start, closing_end in sorted(pairs, key=lambda item: item[0].start):
            if fences.overlaps(opening.start, closing_end):
                continue
            proposals.append(
                proposal_for_edits(
                    snapshot,
                    edits=(
                        (opening.start, opening.end, ""),
                        (closing_start, closing_end, ""),
                    ),
                    reason=_REASON,
                )
            )
        return tuple(proposals)

    return Modifier(
        modifier_id="govdoc.unwrap_center_div",
        version="1.0.0",
        parameters={
            "opening_tag": _TARGET_OPENING,
            "closing_tag": _TARGET_CLOSING,
            "pairing": "all_div_tags_stack",
            "atomic_pair_edit": True,
            "allow_cross_fenced_code": False,
        },
        applicability=(
            "栈式配对并原子删除字面量 <div align=\"center\"> 与对应字面量 </div>；"
            "保留属性或大小写不同、未闭合、结构不确定及跨围栏代码的外壳。"
        ),
        propose=propose,
    )
