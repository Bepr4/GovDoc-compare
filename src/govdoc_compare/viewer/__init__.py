"""Local read-only viewer for completed compare results."""

from govdoc_compare.viewer.catalog import ResultCatalog
from govdoc_compare.viewer.document_labels import DocumentLabelResolver
from govdoc_compare.viewer.queries import ViewerQueries

__all__ = ["DocumentLabelResolver", "ResultCatalog", "ViewerQueries"]
