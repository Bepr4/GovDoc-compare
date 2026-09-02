from __future__ import annotations

import hashlib

import pytest
from mdpolish import DocumentSnapshot, apply_modifier_batch, validate_modifier_batch

import govdoc_compare.preprocessing.modifiers.m17_remove_known_template_pollution as m17


def _apply(source: str) -> tuple[str, int]:
    modifier = m17.build_m17_modifier()
    snapshot = DocumentSnapshot(source)
    proposals = modifier.propose(snapshot)
    validate_modifier_batch(snapshot, proposals)
    applied = apply_modifier_batch(snapshot, proposals, modifier, 0)
    return applied.snapshot.markdown, len(applied.changes)


def test_m17_v2_metadata_and_strong_templates() -> None:
    modifier = m17.build_m17_modifier()
    patterns = {
        dict(item)["template_id"]
        for item in dict(modifier.parameters)["template_patterns"]
    }
    source = (
        "quick brown fox\n"
        "PYTHAGOREAN\r\n"
        "The steps are:\r"
        "Agree to be\n"
    )

    output, changes = _apply(source)

    assert modifier.modifier_id == "govdoc.remove_known_template_pollution"
    assert modifier.version == "2.0.0"
    assert patterns == {"quick_brown_fox", "pythagorean", "steps_are", "agree_to_be"}
    assert output == "\n\r\n\r\n"
    assert changes == 4


@pytest.mark.parametrize(
    "body",
    (
        "The image contains a normal description.",
        "中文正文 The image contains 后面仍有有效文字。",
        "有效正文" * 100 + " The image contains",
        "The concept of a concept is discussed once in this long paragraph.",
    ),
)
def test_m17_v2_preserves_removed_broad_phrases(body: str) -> None:
    output, changes = _apply(body + "\n")

    assert output == body + "\n"
    assert changes == 0


def test_m17_v2_keeps_approved_anonymized_digest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = "虚构匿名模板"
    monkeypatch.setattr(
        m17,
        "_ANONYMIZED_BODY_SHA256",
        hashlib.sha256(body.encode("utf-8")).hexdigest(),
    )

    output, changes = _apply(body + "\n")

    assert output == "\n"
    assert changes == 1


def test_m17_v2_is_idempotent_without_using_pipeline() -> None:
    first, changes = _apply("The steps are:\n普通正文\n")
    second, second_changes = _apply(first)

    assert changes == 1
    assert first == "\n普通正文\n"
    assert second == first
    assert second_changes == 0
