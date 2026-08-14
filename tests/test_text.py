from __future__ import annotations

import random
import re

import pytest

from govdoc_compare.text import clean_markdown_line, normalize_text, parse_legacy_blocks


def _legacy_extract(source: str) -> list[str]:
    paragraphs: list[str] = []
    for block in re.split(r"\n\s*\n+", source.replace("\r", "\n")):
        lines = [clean_markdown_line(line) for line in block.splitlines()]
        text = normalize_text(" ".join(line for line in lines if line))
        if text:
            paragraphs.append(text)
    return paragraphs


@pytest.mark.parametrize(
    "source",
    [
        "# Heading\ncontinued line\n\nnext block",
        "| a | b |\n| --- | --- |\n| c | d |",
        "![ignored](image.png)\n\nvisible",
        "[label](https://example.invalid) and **bold**",
        "alpha\r\nbeta",
        "\u200balpha\u200c\n\u00a0beta",
        "",
    ],
)
def test_parser_display_text_matches_legacy(source: str) -> None:
    result = parse_legacy_blocks(source)

    assert [block.display_text for block in result.blocks] == _legacy_extract(source)
    assert [block.block_index for block in result.blocks] == list(
        range(len(result.blocks))
    )


def test_multiline_and_table_spans_are_line_level() -> None:
    source = "**alpha**\nbeta\n\n| c | d |"

    result = parse_legacy_blocks(source)

    assert [block.display_text for block in result.blocks] == ["alpha beta", "c d"]
    assert [(span.start, span.end) for span in result.blocks[0].source_spans] == [
        (0, 9),
        (10, 14),
    ]
    assert [(span.start, span.end) for span in result.blocks[1].source_spans] == [
        (16, 25)
    ]
    for block in result.blocks:
        assert all(
            0 <= span.start < span.end <= len(source) for span in block.source_spans
        )


def test_crlf_reproduces_legacy_replacement_behavior() -> None:
    result = parse_legacy_blocks("alpha\r\nbeta")

    assert [block.display_text for block in result.blocks] == ["alpha", "beta"]
    assert [(span.start, span.end) for span in result.blocks[1].source_spans] == [
        (7, 11)
    ]


def test_normalizer_is_idempotent_for_generated_unicode() -> None:
    generator = random.Random(20260813)
    alphabet = ["a", "中", "🙂", " ", "\t", "\r", "\n", "\xa0", "\u200b", "\u200c"]

    for _ in range(1_000):
        text = "".join(
            generator.choice(alphabet) for _ in range(generator.randrange(80))
        )
        assert normalize_text(normalize_text(text)) == normalize_text(text)
