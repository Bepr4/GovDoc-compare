"""Frozen configuration for the approved structure-aware candidate."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


TEXT_PARSER_VERSION = "structured-markdown-v1"
NORMALIZER_VERSION = "legacy-whitespace-v1"
SIMHASH_VERSION = "char-bigram-md5le64-v1"
MIH_VERSION = "mih-4x16-v1"
GROUPING_VERSION = "maximal-matching-star-v1"
EDGE_BATCH_SIZE = 10_000


@dataclass(frozen=True)
class CompareConfig:
    """Explicit algorithm and resource limits for one research run."""

    hamming_threshold: int = 10
    min_match_chars: int = 8
    token_hash_cache_size: int = 131_072
    max_documents: int = 21
    max_input_bytes: int = 20 * 1024**2
    max_input_codepoints: int = 10_000_000
    max_blocks: int = 100_000
    max_source_block_codepoints: int = 300_000
    max_candidate_pairs: int = 50_000_000
    max_verified_edges: int = 10_000_000
    max_edge_spool_bytes: int = 1024**3
    max_result_bytes: int = 100 * 1024**2
    timeout_seconds: float = 300.0

    def validate(self) -> None:
        """Reject values outside the approved algorithm envelope."""

        if not 0 <= self.hamming_threshold <= 11:
            raise ValueError("hamming_threshold must be between 0 and 11")
        if self.min_match_chars != 8:
            raise ValueError("min_match_chars is fixed at 8 by design 0007")
        if self.token_hash_cache_size <= 0:
            raise ValueError("token_hash_cache_size must be positive")
        if self.max_documents < 2:
            raise ValueError("max_documents must be at least 2")

        positive_limits = {
            "max_input_bytes": self.max_input_bytes,
            "max_input_codepoints": self.max_input_codepoints,
            "max_blocks": self.max_blocks,
            "max_source_block_codepoints": self.max_source_block_codepoints,
            "max_candidate_pairs": self.max_candidate_pairs,
            "max_verified_edges": self.max_verified_edges,
            "max_edge_spool_bytes": self.max_edge_spool_bytes,
            "max_result_bytes": self.max_result_bytes,
        }
        for name, value in positive_limits.items():
            if value <= 0:
                raise ValueError(f"{name} must be positive")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")

    def as_manifest(self) -> dict[str, Any]:
        """Return the complete serializable configuration."""

        return asdict(self)
