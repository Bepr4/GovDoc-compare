"""Named failures exposed by the research pipeline."""


class CompareError(Exception):
    """Base class for expected compare failures."""


class InvalidInputError(CompareError):
    """The caller supplied an invalid path, document, or configuration."""


class UnsupportedStudyScaleError(CompareError):
    """The input exceeds the currently approved study envelope."""


class BudgetExceededError(CompareError):
    """A runtime resource or output budget was exceeded."""


class ResultInvariantError(CompareError):
    """The algorithm or result store violated an internal invariant."""


class PreprocessingError(CompareError):
    """The approved Markdown preprocessing profile did not complete safely."""
