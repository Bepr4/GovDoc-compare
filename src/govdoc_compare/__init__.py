"""GovDoc compare algorithm research package."""

from govdoc_compare.config import CompareConfig
from govdoc_compare.models import InputDocument, RunSummary
from govdoc_compare.pipeline import run_compare

__all__ = ["CompareConfig", "InputDocument", "RunSummary", "run_compare"]
