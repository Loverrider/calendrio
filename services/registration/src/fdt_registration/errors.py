"""Exceptions of fdt_registration."""
from __future__ import annotations


class RegistrationError(Exception):
    """Base class."""


class NonLinearTransformError(RegistrationError):
    """A linear-only operation (``to_matrix``) was requested on a deformable transform."""


class RegistrationBlockedError(RegistrationError):
    """The QC verdict is BLOCK and no ``override_reason`` was supplied.

    The report that caused the refusal is available as ``.report``."""

    def __init__(self, message: str, report=None):
        super().__init__(message)
        self.report = report
