# src/core/errors/errors.py
"""Exception hierarchy."""

from __future__ import annotations


class OperonSIError(Exception):
    """Base class for all OperonSI errors."""

    def __str__(self) -> str:
        if len(self.args) > 1:
            return ": ".join(str(part) for part in self.args if part)
        return super().__str__()


class ValidationError(OperonSIError):
    """A Form fails its structural check."""


class ReaderError(OperonSIError):
    """A reader cannot parse the file or the spec."""


class ManifestError(OperonSIError):
    """The task manifest is malformed."""


class ContextError(OperonSIError):
    """A form referenced in the context is missing."""


class StepError(OperonSIError):
    """A step fails its input or execution check."""