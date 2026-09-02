"""Frozen configurations for the approved comparison algorithms."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal, TypeAlias


TEXT_PARSER_VERSION = "structured-markdown-v2"
NORMALIZER_VERSION = "legacy-whitespace-v1"
SIMHASH_VERSION = "char-bigram-md5le64-v1"
STRUCTURED_SIMHASH_VERSION = "structured-simhash-v1"
HYBRID_TABLE_PROSE_VERSION = "hybrid-table-prose-v1"
MIH_VERSION = "mih-4x16-v1"
GROUPING_VERSION = "maximal-matching-star-v1"
LOCAL_REUSE_VERSION = "local-reuse-v2"
LOCAL_TEXT_STREAM_VERSION = "structured-continuous-v2"
LOCAL_GROUPING_VERSION = "maximal-matching-star-v2"
WINNOWING_VERSION = "robust-winnowing-64-v1"
ALIGNMENT_VERSION = "banded-local-edit-v1"
EDGE_BATCH_SIZE = 10_000

AlgorithmId: TypeAlias = Literal[
    "structured-simhash", "local-reuse", "hybrid-table-prose"
]
PreprocessingProfile: TypeAlias = Literal["none", "govdoc-v1"]


@dataclass(frozen=True)
class RunLimits:
    """Resource limits shared by both algorithms."""

    max_documents: int = 21
    max_input_bytes: int = 20 * 1024**2
    max_input_codepoints: int = 10_000_000
    max_blocks: int = 100_000
    max_source_block_codepoints: int = 300_000
    max_edge_spool_bytes: int = 1024**3
    max_result_bytes: int | None = 100 * 1024**2
    timeout_seconds: float | None = 300.0

    def validate(self) -> None:
        if self.max_documents < 2:
            raise ValueError("max_documents must be at least 2")
        positive_limits = {
            "max_input_bytes": self.max_input_bytes,
            "max_input_codepoints": self.max_input_codepoints,
            "max_blocks": self.max_blocks,
            "max_source_block_codepoints": self.max_source_block_codepoints,
            "max_edge_spool_bytes": self.max_edge_spool_bytes,
        }
        if self.max_result_bytes is not None:
            positive_limits["max_result_bytes"] = self.max_result_bytes
        for name, value in positive_limits.items():
            if value <= 0:
                raise ValueError(f"{name} must be positive")
        if self.timeout_seconds is not None and self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")

    def as_manifest(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class StructuredSimHashConfig:
    """Configuration owned only by the structure-aware SimHash algorithm."""

    hamming_threshold: int = 10
    min_match_chars: int = 8
    token_hash_cache_size: int = 131_072
    max_candidate_pairs: int = 50_000_000
    max_verified_edges: int = 10_000_000
    algorithm_id: Literal["structured-simhash"] = field(
        default="structured-simhash", init=False
    )

    def validate(self) -> None:
        if not 0 <= self.hamming_threshold <= 11:
            raise ValueError("hamming_threshold must be between 0 and 11")
        if self.min_match_chars != 8:
            raise ValueError("min_match_chars is fixed at 8 by design 0007")
        if self.token_hash_cache_size <= 0:
            raise ValueError("token_hash_cache_size must be positive")
        if self.max_candidate_pairs <= 0:
            raise ValueError("max_candidate_pairs must be positive")
        if self.max_verified_edges <= 0:
            raise ValueError("max_verified_edges must be positive")

    def as_manifest(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class LocalReuseConfig:
    """Configuration owned only by the local text-reuse algorithm."""

    stream_scope: Literal["all", "prose"]
    kgram_chars: int
    window_hashes: int
    min_match_chars: int
    max_seed_gap_chars: int
    max_diagonal_drift_chars: int
    alignment_band_chars: int
    max_edit_ratio: float
    max_seed_pair_product_per_key: int
    max_seed_pairs: int
    max_alignment_candidates: int
    algorithm_id: Literal["local-reuse"] = field(default="local-reuse", init=False)

    def validate(self) -> None:
        if self.stream_scope not in {"all", "prose"}:
            raise ValueError("stream_scope must be all or prose")
        if self.kgram_chars < 2:
            raise ValueError("kgram_chars must be at least 2")
        if self.window_hashes < 1:
            raise ValueError("window_hashes must be positive")
        if self.min_match_chars < self.kgram_chars + self.window_hashes - 1:
            raise ValueError(
                "min_match_chars must cover one complete winnowing window"
            )
        if self.max_seed_gap_chars < self.min_match_chars:
            raise ValueError("max_seed_gap_chars must be at least min_match_chars")
        if self.max_diagonal_drift_chars < 0:
            raise ValueError("max_diagonal_drift_chars must not be negative")
        if self.alignment_band_chars <= 0:
            raise ValueError("alignment_band_chars must be positive")
        if not 0.0 <= self.max_edit_ratio <= 0.5:
            raise ValueError("max_edit_ratio must be between 0 and 0.5")
        budgets = {
            "max_seed_pair_product_per_key": self.max_seed_pair_product_per_key,
            "max_seed_pairs": self.max_seed_pairs,
            "max_alignment_candidates": self.max_alignment_candidates,
        }
        for name, value in budgets.items():
            if value <= 0:
                raise ValueError(f"{name} must be positive")

    def as_manifest(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class HybridTableProseConfig:
    """Configuration for table SimHash plus prose-only local reuse."""

    table: StructuredSimHashConfig
    prose: LocalReuseConfig
    algorithm_id: Literal["hybrid-table-prose"] = field(
        default="hybrid-table-prose", init=False
    )

    def validate(self) -> None:
        self.table.validate()
        self.prose.validate()
        if self.prose.stream_scope != "prose":
            raise ValueError("hybrid prose stream_scope is fixed at prose")

    def as_manifest(self) -> dict[str, Any]:
        return asdict(self)


AlgorithmConfig: TypeAlias = (
    StructuredSimHashConfig | LocalReuseConfig | HybridTableProseConfig
)


# Kept as a source-compatible alias for callers of the completed baseline. New
# runs must still select the algorithm explicitly at the CLI boundary.
CompareConfig = StructuredSimHashConfig
