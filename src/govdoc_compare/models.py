"""Pure data models shared by the compare pipeline."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


@dataclass(frozen=True)
class InputDocument:
    """One anonymous Markdown input document."""

    document_id: str
    path: Path


@dataclass(frozen=True)
class SourceSpan:
    """A half-open code-point interval in the original Markdown source."""

    start: int
    end: int


@dataclass(frozen=True)
class ParsedBlock:
    """One legacy-compatible display block with source provenance."""

    block_index: int
    display_text: str
    canonical_text: str
    source_spans: tuple[SourceSpan, ...]


@dataclass(frozen=True)
class LegacyParseResult:
    """Blocks and diagnostics produced by the legacy parser."""

    blocks: tuple[ParsedBlock, ...]
    source_block_count: int
    empty_block_count: int
    max_source_block_codepoints: int


@dataclass(frozen=True)
class CanonicalRecord:
    """A deduplicated canonical string eligible for similar matching."""

    string_id: int
    text: str
    document_id: str
    fingerprint: int


@dataclass(frozen=True)
class EvidenceEdge:
    """A verified canonical-text edge."""

    left_string_id: int
    right_string_id: int
    distance: int


@dataclass(frozen=True)
class SimilarGroupSpec:
    """A representative-centered group before result persistence."""

    representative_string_id: int
    member_string_ids: tuple[int, ...]


@dataclass(frozen=True)
class RunSummary:
    """Safe completion summary returned to the local caller."""

    case_id: str
    output_dir: Path
    status: str
    counts: Mapping[str, int]
