"""Typed command failures mapped to stable codes and exit statuses."""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import JsonValue

from pbikit.codes import is_registered_code
from pbikit.contract import Diagnostic, Error, Location

__all__ = [
    "INTERNAL_ERROR_HINT",
    "INTERNAL_ERROR_MESSAGE",
    "INTERRUPTED_ERROR_MESSAGE",
    "PbikitError",
    "internal_error",
    "user_interrupt_error",
]

INTERNAL_ERROR_MESSAGE = "An unexpected internal error occurred."
INTERNAL_ERROR_HINT = "Re-run with --log-level debug to inspect stderr logs."
INTERRUPTED_ERROR_MESSAGE = "Command cancelled by the user."

type Diagnostics = tuple[Diagnostic, ...] | list[Diagnostic]
type Details = dict[str, JsonValue] | None


@dataclass(slots=True)
class PbikitError(Exception):
    """A deliberate command failure carrying a canonical code and optional context."""

    code: str
    message: str
    hint: str | None = None
    details: Details = None
    location: Location | None = None
    diagnostics: Diagnostics = ()
    warnings: Diagnostics = ()
    command_path: str | None = None

    def __post_init__(self) -> None:
        if not is_registered_code(self.code):
            msg = f"unregistered pbikit code: {self.code}"
            raise ValueError(msg)
        self.diagnostics = tuple(self.diagnostics)
        self.warnings = tuple(self.warnings)
        Exception.__init__(self, self.message)

    def to_error(self) -> Error:
        """Convert this failure into its JSON error model."""
        diagnostics = self.diagnostics if len(self.diagnostics) > 0 else None
        return Error(
            code=self.code,
            message=self.message,
            hint=self.hint,
            details=self.details,
            location=self.location,
            diagnostics=diagnostics,
        )


def internal_error() -> Error:
    """Build the generic error object used for unexpected failures."""
    return Error(
        code="internal.unexpected-error",
        message=INTERNAL_ERROR_MESSAGE,
        hint=INTERNAL_ERROR_HINT,
    )


def user_interrupt_error() -> Error:
    """Build the outcome for a command cancelled by the user."""
    return Error(code="cli.usage.interrupted", message=INTERRUPTED_ERROR_MESSAGE)
