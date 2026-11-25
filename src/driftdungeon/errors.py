"""Domain errors with actionable context."""


class DriftDungeonError(ValueError):
    """Base class for expected, user-facing failures."""


class ConfigurationError(DriftDungeonError):
    """The scenario or adapter configuration is invalid."""


class DataError(DriftDungeonError):
    """Input data cannot be processed safely."""


class PipelineError(DriftDungeonError):
    """A pipeline invocation failed."""


class ReportError(DriftDungeonError):
    """A report could not be read or written."""
