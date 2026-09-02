from __future__ import annotations

import hashlib

import pytest
from mdpolish import DocumentSnapshot, Pipeline, RunStatus

import govdoc_compare.preprocessing.modifiers.m17_remove_known_template_pollution as m17
from govdoc_compare.preprocessing.modifiers import build_m17_modifier


def test_m17_metadata_and_exact_line_deletions() -> None:
    modifier = build_m17_modifier()
    snapshot = DocumentSnapshot(
        "# The quick brown fox jumps over the lazy dog.\r\n"
        "- The steps are:\r"
        "The image contains虚构内容\n"
    )

    proposals = modifier.propose(snapshot)

    assert modifier.modifier_id == "govdoc.remove_known_template_pollution"
    assert modifier.version == "2.0.0"
    assert modifier.parameters
    assert modifier.applicability
    assert isinstance(proposals, tuple)
    assert len(proposals) == 2
    assert [edit.expected_text for proposal in proposals for edit in proposal.edits] == [
        "# The quick brown fox jumps over the lazy dog.",
        "- The steps are:",
    ]
    assert all(proposal.snapshot_sha256 == snapshot.sha256 for proposal in proposals)

    result = Pipeline((modifier,)).transform(snapshot.markdown)

    assert result.status is RunStatus.SUCCESS
    assert result.output_markdown == "\r\n\rThe image contains虚构内容\n"
    assert Pipeline((build_m17_modifier(),)).transform(result.output_markdown).changes == ()


def test_m17_matches_anonymized_digest_without_storing_real_template(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    synthetic_template = "虚构匿名模板"
    monkeypatch.setattr(
        m17,
        "_ANONYMIZED_BODY_SHA256",
        hashlib.sha256(synthetic_template.encode("utf-8")).hexdigest(),
    )

    result = Pipeline((m17.build_m17_modifier(),)).transform(synthetic_template + "\n")

    assert result.status is RunStatus.SUCCESS
    assert result.output_markdown == "\n"


@pytest.mark.parametrize(
    "template",
    (
        "quick brown fox",
        "PYTHAGOREAN",
        "The steps are:",
        "Agree to be",
    ),
)
def test_m17_matches_each_public_template_case_insensitively(template: str) -> None:
    result = Pipeline((build_m17_modifier(),)).transform(f"前缀 {template} 后缀\n")

    assert result.status is RunStatus.SUCCESS
    assert result.output_markdown == "\n"
    assert len(result.changes) == 1


def test_m17_reports_multiple_template_signals_as_one_change() -> None:
    source = "The steps are: Agree to be\n"

    proposals = build_m17_modifier().propose(DocumentSnapshot(source))

    assert len(proposals) == 1
    assert "steps_are" in proposals[0].reason
    assert "agree_to_be" in proposals[0].reason


def test_m17_preserves_protected_and_unsupported_contexts() -> None:
    source = (
        "`The steps are:`\n"
        "[The steps are:](target)\n"
        "![The image contains](image.png)\n"
        "| The steps are: |\n"
        "<span>The steps are:</span>\n"
        "1. The steps are:\n"
        "> The steps are:\n"
        "```\nThe steps are:\n```\n"
        "<!-- The steps are: -->\n"
        "<table>\n<tr><td>The steps are:</td></tr>\n</table>\n"
        "普通英文内容\n"
    )

    result = Pipeline((build_m17_modifier(),)).transform(source)

    assert result.status is RunStatus.SUCCESS
    assert result.output_markdown == source
    assert result.changes == ()
    assert build_m17_modifier().propose(DocumentSnapshot("")) == ()
