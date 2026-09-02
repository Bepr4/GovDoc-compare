from __future__ import annotations

from mdpolish import DocumentSnapshot, apply_modifier_batch, validate_modifier_batch

from govdoc_compare.preprocessing.modifiers.m18d_remove_repeated_html_table_rows import (
    build_m18d_modifier,
)


def _row(text: str, *, attributes: str = "") -> str:
    return f"<tr{attributes}><td>{text}</td></tr>"


def _apply(source: str) -> tuple[str, tuple[object, ...], int]:
    modifier = build_m18d_modifier()
    snapshot = DocumentSnapshot(source)
    proposals = modifier.propose(snapshot)
    validate_modifier_batch(snapshot, proposals)
    applied = apply_modifier_batch(snapshot, proposals, modifier, 0)
    return applied.snapshot.markdown, proposals, len(applied.changes)


def test_m18d_metadata_and_single_row_cycle_keeps_first_row() -> None:
    modifier = build_m18d_modifier()
    row = _row("甲" * 50)
    source = "<table>\n" + (row + "\n") * 10 + "</table>\n"

    output, proposals, changes = _apply(source)

    assert modifier.modifier_id == "govdoc.remove_repeated_html_table_rows"
    assert modifier.version == "1.0.0"
    assert output == "<table>\n" + row + "\n\n</table>\n"
    assert len(proposals) == 1
    assert len(proposals[0].edits) == 1
    assert "删除副本行数=9" in proposals[0].reason
    assert changes == 1


def test_m18d_two_row_unit_and_multiple_sequences_are_atomic_per_table() -> None:
    first = _row("甲" * 25)
    second = _row("乙" * 25)
    third = _row("丙" * 50)
    source = (
        "<table>\n<tbody>\n"
        + ((first + "\n" + second + "\n") * 10)
        + "</tbody>\n<tfoot>\n"
        + ((third + "\n") * 10)
        + "</tfoot>\n</table>\n"
    )

    output, proposals, changes = _apply(source)

    assert output.count(first) == 1
    assert output.count(second) == 1
    assert output.count(third) == 1
    assert len(proposals) == 1
    assert len(proposals[0].edits) == 2
    assert changes == 2


def test_m18d_enforces_repetition_and_visible_text_thresholds() -> None:
    nine_repetitions = _row("甲" * 60)
    visible_499 = _row("乙" * 49)
    source = (
        "<table>\n"
        + ((nine_repetitions + "\n") * 9)
        + "</table>\n"
        + "<table>\n"
        + ((visible_499 + "\n") * 10)
        + "</table>\n"
    )

    output, proposals, changes = _apply(source)

    assert output == source
    assert proposals == ()
    assert changes == 0


def test_m18d_accepts_exactly_500_visible_characters() -> None:
    row = _row("甲" * 50)
    source = "<table>\n" + ((row + "\n") * 10) + "</table>\n"

    output, proposals, changes = _apply(source)

    assert output.count(row) == 1
    assert len(proposals) == 1
    assert changes == 1


def test_m18d_raw_exact_and_non_whitespace_boundaries_prevent_matching() -> None:
    row = _row("甲" * 60)
    changed = _row("甲" * 60, attributes=' class="different"')
    source = (
        "<table>\n"
        + ((row + "\n") * 5)
        + changed
        + "\n"
        + ((row + "\n") * 5)
        + "</table>\n"
        + "<table>\n"
        + ((row + "\n") * 5)
        + "<tbody></tbody>\n"
        + ((row + "\n") * 5)
        + "</table>\n"
    )

    output, proposals, changes = _apply(source)

    assert output == source
    assert proposals == ()
    assert changes == 0


def test_m18d_preserves_nested_incomplete_rowspan_link_image_and_code() -> None:
    protected_rows = (
        _row("甲" * 60, attributes=' rowspan="2"'),
        _row("[" + "乙" * 60 + "](target)"),
        _row("![" + "丙" * 60 + "](image.png)"),
        _row("`" + "丁" * 60 + "`"),
        _row("<code>" + "戊" * 60 + "</code>"),
    )
    source = "".join(
        "<table>\n" + ((row + "\n") * 10) + "</table>\n"
        for row in protected_rows
    )
    nested_row = _row("己" * 60)
    source += (
        "<table><tr><td><table>"
        + nested_row * 10
        + "</table></td></tr></table>\n"
        + "<table>\n"
        + nested_row * 10
        + "\n"
    )

    output, proposals, changes = _apply(source)

    assert output == source
    assert proposals == ()
    assert changes == 0


def test_m18d_allows_raw_exact_colspan_and_is_idempotent() -> None:
    row = _row("甲" * 50, attributes=' colspan="2"')
    source = "<table>\n" + ((row + "\n") * 10) + "</table>\n"

    first, proposals, changes = _apply(source)
    second, second_proposals, second_changes = _apply(first)

    assert len(proposals) == 1
    assert changes == 1
    assert first.count(row) == 1
    assert second == first
    assert second_proposals == ()
    assert second_changes == 0
