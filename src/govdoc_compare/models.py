"""Pure data models shared by the compare pipeline."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Mapping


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
class SourceBlock:
    """One original Markdown region retained once for context."""

    source_block_index: int
    block_kind: str
    raw_markdown: str
    source_span: SourceSpan


@dataclass(frozen=True)
class MatchUnit:
    """One eligible prose block or extracted table row."""

    block_index: int
    source_block_index: int
    source_unit_index: int
    unit_kind: str
    display_text: str
    canonical_text: str
    source_spans: tuple[SourceSpan, ...]


@dataclass(frozen=True)
class StructuredParseResult:
    """Structure-aware source blocks, match units, and safe diagnostics."""

    source_blocks: tuple[SourceBlock, ...]
    match_units: tuple[MatchUnit, ...]
    short_prose_blocks: int
    short_table_rows: int
    layout_noise_blocks: int
    non_content_blocks: int
    table_parse_failed_blocks: int
    html_table_blocks: int
    html_table_recovered_blocks: int
    pipe_table_blocks: int
    implicitly_closed_table_rows: int
    skipped_empty_table_rows: int
    unrecoverable_table_rows: int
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
class AlignmentOp:
    """One coalesced edit operation over two canonical item strings."""

    op: Literal["equal", "replace", "insert", "delete"]
    left_start: int
    left_end: int
    right_start: int
    right_end: int


@dataclass(frozen=True)
class EvidenceRecord:
    """Algorithm-neutral, direction-aware evidence persisted in schema v4."""

    left_item_id: int
    right_item_id: int
    verifier: str
    primary_metric: str
    primary_value: float
    threshold: float
    score_direction: Literal["lower", "higher"]
    metrics: tuple[tuple[str, float], ...] = ()
    alignment_ops: tuple[AlignmentOp, ...] = ()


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
