"""GovDoc compare algorithm research package."""

from govdoc_compare.config import (
    AlgorithmConfig,
    CompareConfig,
    HybridTableProseConfig,
    LocalReuseConfig,
    PreprocessingProfile,
    RunLimits,
    StructuredSimHashConfig,
)
from govdoc_compare.models import InputDocument, RunSummary
from govdoc_compare.pipeline import run_compare
from govdoc_compare.preprocessing.bundle import (
    PreparedBundle,
    PreparedDocument,
    PreparedModifier,
    load_prepared_bundle,
    prepare_documents,
)

__all__ = [
    "AlgorithmConfig",
    "CompareConfig",
    "InputDocument",
    "HybridTableProseConfig",
    "LocalReuseConfig",
    "PreparedBundle",
    "PreparedDocument",
    "PreparedModifier",
    "PreprocessingProfile",
    "RunLimits",
    "RunSummary",
    "StructuredSimHashConfig",
    "load_prepared_bundle",
    "prepare_documents",
    "run_compare",
]
