from __future__ import annotations

import pytest
from mdpolish import DocumentSnapshot, apply_modifier_batch, validate_modifier_batch

import govdoc_compare.preprocessing.modifiers as exported_modifiers
from govdoc_compare.preprocessing.modifiers.m11_remove_high_confidence_toc_blocks import (
    build_m11_modifier,
)


def _entry(title: str, page: str, *, leader: str = "." * 6) -> str:
    return f"{title}{leader}{page}"


def _apply(source: str) -> tuple[str, tuple[object, ...], int]:
    modifier = build_m11_modifier()
    snapshot = DocumentSnapshot(source)
    proposals = modifier.propose(snapshot)
    validate_modifier_batch(snapshot, proposals)
    applied = apply_modifier_batch(snapshot, proposals, modifier, 0)
    return applied.snapshot.markdown, proposals, len(applied.changes)


def test_formal_metadata_is_exported_without_candidate_marker() -> None:
    modifier = build_m11_modifier()
    parameters = dict(modifier.parameters)

    assert modifier.modifier_id == "govdoc.remove_high_confidence_toc_blocks"
    assert modifier.version == "1.0.0"
    assert "candidate_only" not in parameters
    assert parameters["minimum_entries"] == 3
    assert parameters["page_order"] == "non_decreasing"
    assert exported_modifiers.build_m11_modifier is build_m11_modifier
    assert not hasattr(exported_modifiers, "build_m11_candidate_modifier")


def test_dedicated_heading_deletes_complete_block_and_preserves_boundary() -> None:
    source = (
        "前文\n"
        "# 目　录\n"
        "\n"
        + _entry("投标函", "1")
        + "\n"
        + _entry("资格文件", "1", leader="······")
        + "\n"
        + _entry("技术方案", "2", leader="…" * 6)
        + "\n后文\n"
    )

    output, proposals, changes = _apply(source)

    assert output == "前文\n\n后文\n"
    assert len(proposals) == changes == 1
    assert len(proposals[0].edits) == 1
    assert proposals[0].edits[0].expected_text.startswith("# 目　录\n")
    assert not proposals[0].edits[0].expected_text.endswith("\n")
    assert "dedicated_heading" in proposals[0].reason


def test_requires_at_least_three_entries() -> None:
    source = "# 目录\n" + _entry("条目甲", "1") + "\n" + _entry("条目乙", "2") + "\n"

    output, proposals, changes = _apply(source)

    assert output == source
    assert proposals == ()
    assert changes == 0


def test_allows_two_blank_lines_but_not_three_or_nonblank_gaps() -> None:
    accepted = (
        "# 目录\n"
        + _entry("条目甲", "1")
        + "\n\n\n"
        + _entry("条目乙", "2")
        + "\n\n"
        + _entry("条目丙", "3")
        + "\n"
    )
    too_many = accepted.replace("\n\n\n", "\n\n\n\n", 1)
    nonblank = accepted.replace("\n\n\n", "\n说明\n", 1)

    assert _apply(accepted)[0] == "\n"
    assert _apply(too_many) == (too_many, (), 0)
    assert _apply(nonblank) == (nonblank, (), 0)


def test_page_sequence_allows_repeats_and_rejects_decrease() -> None:
    accepted = (
        "# 目录\n"
        + _entry("条目甲", "1")
        + "\n"
        + _entry("条目乙", "1")
        + "\n"
        + _entry("条目丙", "2")
        + "\n"
    )
    decreasing = accepted.replace(_entry("条目丙", "2"), _entry("条目丙", "0"))

    assert _apply(accepted)[0] == "\n"
    assert _apply(decreasing) == (decreasing, (), 0)


@pytest.mark.parametrize(
    "pages",
    (
        ("１", "２", "３"),
        ("- 1 -", "- 2 -", "- 3 -"),
        ("–１–", "–２–", "–３–"),
        ("—1—", "—2—", "—3—"),
    ),
)
def test_supported_page_forms(pages: tuple[str, str, str]) -> None:
    source = "# 目录\n" + "\n".join(
        _entry(f"条目{index}", page) for index, page in enumerate(pages, start=1)
    ) + "\n"

    output, proposals, changes = _apply(source)

    assert output == "\n"
    assert len(proposals) == changes == 1


@pytest.mark.parametrize(
    "page",
    ("1-2", "041:", "-1–", "1 后续正文", ""),
)
def test_unsupported_page_forms_preserve_block(page: str) -> None:
    source = (
        "# 目录\n"
        + _entry("条目甲", page)
        + "\n"
        + _entry("条目乙", page)
        + "\n"
        + _entry("条目丙", page)
        + "\n"
    )

    assert _apply(source) == (source, (), 0)


@pytest.mark.parametrize(
    "titles",
    (
        ("1. 条目甲", "2. 条目乙", "3. 条目丙"),
        ("（1） 条目甲", "（2） 条目乙", "（3） 条目丙"),
        ("一、 条目甲", "二、 条目乙", "三、 条目丙"),
        ("1 条目甲", "1.1 条目乙", "1.2 条目丙", "2 条目丁"),
    ),
)
def test_complete_numbering_is_independent_confidence_evidence(
    titles: tuple[str, ...],
) -> None:
    source = "\n".join(
        _entry(title, str(index)) for index, title in enumerate(titles, start=1)
    ) + "\n正文\n"

    output, proposals, changes = _apply(source)

    assert output == "\n正文\n"
    assert len(proposals) == changes == 1
    assert "complete_numbering" in proposals[0].reason


@pytest.mark.parametrize(
    "titles",
    (
        ("1. 条目甲", "3. 条目乙", "4. 条目丙"),
        ("一、 条目甲", "三、 条目乙", "四、 条目丙"),
        ("1 条目甲", "1.2 条目乙", "1.3 条目丙"),
        ("1. 条目甲", "2、 条目乙", "3. 条目丙"),
    ),
)
def test_incomplete_or_mixed_numbering_is_not_evidence(titles: tuple[str, ...]) -> None:
    source = "\n".join(
        _entry(title, str(index)) for index, title in enumerate(titles, start=1)
    ) + "\n"

    assert _apply(source) == (source, (), 0)


def test_later_exact_long_title_is_independent_confidence_evidence() -> None:
    repeated = "设备安装调试技术实施方案"
    source = (
        _entry(repeated, "1")
        + "\n"
        + _entry("质量控制实施要求", "2")
        + "\n"
        + _entry("售后服务响应安排", "3")
        + "\n正文\n# "
        + repeated
        + "\n"
    )

    output, proposals, changes = _apply(source)

    assert output == "\n正文\n# " + repeated + "\n"
    assert len(proposals) == changes == 1
    assert "later_exact_recurrence" in proposals[0].reason


def test_recurrence_requires_eight_characters_and_full_later_line() -> None:
    short = "短标题甲乙"
    long = "设备安装调试技术实施方案"
    short_source = (
        _entry(short, "1")
        + "\n"
        + _entry("其他条目甲", "2")
        + "\n"
        + _entry("其他条目乙", "3")
        + "\n"
        + short
        + "\n"
    )
    substring_source = (
        _entry(long, "1")
        + "\n"
        + _entry("质量控制实施要求", "2")
        + "\n"
        + _entry("售后服务响应安排", "3")
        + "\n这里提到"
        + long
        + "但不是完整标题\n"
    )

    assert _apply(short_source) == (short_source, (), 0)
    assert _apply(substring_source) == (substring_source, (), 0)


def test_other_toc_entries_cannot_prove_recurrence() -> None:
    repeated = "设备安装调试技术实施方案"
    first = "\n".join(
        (_entry(repeated, "1"), _entry("质量控制实施要求", "2"), _entry("售后服务响应安排", "3"))
    )
    second = "\n".join(
        (_entry(repeated, "4"), _entry("质量控制实施要求", "5"), _entry("售后服务响应安排", "6"))
    )
    source = first + "\n分隔正文\n" + second + "\n"

    assert _apply(source) == (source, (), 0)


def test_heading_allowlist_is_exact_and_only_claimed_heading_is_deleted() -> None:
    accepted = (
        "封面标题\n# 投标文件目录\n"
        + _entry("条目甲", "1")
        + "\n"
        + _entry("条目乙", "2")
        + "\n"
        + _entry("条目丙", "3")
        + "\n正文\n"
    )
    rejected = accepted.replace("# 投标文件目录", "# 投标文件目录说明")

    assert _apply(accepted)[0] == "封面标题\n\n正文\n"
    assert _apply(rejected) == (rejected, (), 0)


@pytest.mark.parametrize(
    "wrapper",
    (
        "```\n{block}```\n",
        "    {block}",
        "> {block}",
        "<!--\n{block}-->\n",
        "<table>\n{rows}</table>\n",
    ),
)
def test_protected_block_contexts_are_preserved(wrapper: str) -> None:
    block = (
        _entry("1. 条目甲", "1")
        + "\n"
        + _entry("2. 条目乙", "2")
        + "\n"
        + _entry("3. 条目丙", "3")
        + "\n"
    )
    source = wrapper.format(
        block=block,
        rows="".join(f"<tr><td>{line}</td></tr>\n" for line in block.splitlines()),
    )

    assert _apply(source) == (source, (), 0)


@pytest.mark.parametrize(
    "title",
    (
        "[条目甲](target)",
        "![条目甲](image.png)",
        "[条目甲][ref]",
        "条目`代码`甲",
        "条目$x$甲",
        "<span>条目甲</span>",
        "条目甲|表格",
    ),
)
def test_protected_inline_context_breaks_candidate_block(title: str) -> None:
    source = (
        "# 目录\n"
        + _entry(title, "1")
        + "\n"
        + _entry("条目乙", "2")
        + "\n"
        + _entry("条目丙", "3")
        + "\n"
    )

    assert _apply(source) == (source, (), 0)


def test_single_line_compressed_and_mixed_content_are_preserved() -> None:
    compressed = (
        _entry("条目甲", "1")
        + "  "
        + _entry("条目乙", "2")
        + "  "
        + _entry("条目丙", "3")
        + "\n"
    )
    mixed = (
        "# 目录\n"
        + _entry("条目甲", "1")
        + " 后续正文\n"
        + _entry("条目乙", "2")
        + "\n"
        + _entry("条目丙", "3")
        + "\n"
    )

    assert _apply(compressed) == (compressed, (), 0)
    assert _apply(mixed) == (mixed, (), 0)


def test_five_leaders_and_pure_fill_are_preserved() -> None:
    five = "# 目录\n" + "\n".join(
        _entry(f"条目{index}", str(index), leader=".....") for index in range(1, 4)
    ) + "\n"
    fill = "# 目录\n" + "." * 1000 + "\n" + "." * 1000 + "\n" + "." * 1000 + "\n"

    assert _apply(five) == (five, (), 0)
    assert _apply(fill) == (fill, (), 0)


@pytest.mark.parametrize("line_ending", ("\n", "\r\n", "\r"))
def test_line_endings_and_document_edges_are_preserved(line_ending: str) -> None:
    block = line_ending.join(
        (
            "# 目录",
            _entry("条目甲", "1"),
            _entry("条目乙", "2"),
            _entry("条目丙", "3"),
        )
    )
    source = "前文" + line_ending + block + line_ending + "后文"

    output, proposals, changes = _apply(source)

    assert output == "前文" + line_ending + line_ending + "后文"
    assert len(proposals) == changes == 1
    assert _apply(block)[0] == ""


def test_multiple_blocks_have_separate_atomic_proposals_and_are_idempotent() -> None:
    first = "# 目录\n" + "\n".join(
        _entry(f"甲条目{index}", str(index)) for index in range(1, 4)
    )
    second = "# 投标文件目录\n" + "\n".join(
        _entry(f"乙条目{index}", str(index)) for index in range(1, 4)
    )
    source = "前文\n" + first + "\n中间正文\n" + second + "\n后文\n"

    output, proposals, changes = _apply(source)
    rerun, rerun_proposals, rerun_changes = _apply(output)

    assert output == "前文\n\n中间正文\n\n后文\n"
    assert len(proposals) == changes == 2
    assert all(len(proposal.edits) == 1 for proposal in proposals)
    assert rerun == output
    assert rerun_proposals == ()
    assert rerun_changes == 0


def test_long_document_is_deterministic() -> None:
    source = (
        "普通正文\n" * 60_000
        + "# 目录\n"
        + _entry("条目甲", "1")
        + "\n"
        + _entry("条目乙", "2")
        + "\n"
        + _entry("条目丙", "3")
        + "\n"
    )
    assert len(source) >= 300_000

    first = _apply(source)
    second = _apply(source)

    assert first == second
    assert first[0] == "普通正文\n" * 60_000 + "\n"


def test_empty_document_is_preserved() -> None:
    assert _apply("") == ("", (), 0)
