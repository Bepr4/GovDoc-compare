"""GovDoc compare algorithm research package."""

from govdoc_compare.config import (
    AlgorithmConfig,
    CompareConfig,
    HybridTableProseConfig,
    LocalReuseConfig,
    RunLimits,
    StructuredSimHashConfig,
)
from govdoc_compare.models import InputDocument, RunSummary
from govdoc_compare.pipeline import run_compare

__all__ = [
    "AlgorithmConfig",
    "CompareConfig",
    "InputDocument",
    "HybridTableProseConfig",
    "LocalReuseConfig",
    "RunLimits",
    "RunSummary",
    "StructuredSimHashConfig",
    "run_compare",
]
