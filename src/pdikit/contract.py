"""Pydantic models for the stable ``schema_version: 1`` JSON boundary."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

from pdikit.codes import is_registered_code

__all__ = [
    "Diagnostic",
    "Envelope",
    "Error",
    "FileChangeSummary",
    "Location",
    "Plan",
    "PlanTarget",
    "PlannedChange",
    "Position",
    "Severity",
]

Severity = Literal["error", "warning"]

_WINDOWS_DRIVE = re.compile(r"^[A-Za-z]:")


_EMPTY_DOCUMENT_ID = "document id must not be empty"
_RELATIVE_DOCUMENT_ID = "document id must be a relative POSIX path"
_BAD_DOCUMENT_ID_SEGMENT = "document id must not contain empty, '.', or '..' segments"
_UNREGISTERED_CODE = "unregistered pdikit code: {value}"
_ORDERED_SPAN = "location end offset must not precede start offset"
_CANONICAL_COMMAND = "command must be a canonical space-separated path"
_SUCCESS_WITH_ERROR = "successful envelope must not carry an error"
_FAILURE_WITHOUT_ERROR = "failed envelope must carry an error"
_FAILURE_WITH_DATA = "failed envelope must have null data"
_WARNING_SEVERITY = "top-level warnings must have warning severity"
_PLAN_WARNING_SEVERITY = "plan diagnostics must have warning severity"


def _validate_document_id(value: str) -> str:
    if not value:
        raise ValueError(_EMPTY_DOCUMENT_ID)
    if "\\" in value or value.startswith("/") or _WINDOWS_DRIVE.match(value):
        raise ValueError(_RELATIVE_DOCUMENT_ID)
    parts = value.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError(_BAD_DOCUMENT_ID_SEGMENT)
    return value


def _validate_registered_code(value: str) -> str:
    if not is_registered_code(value):
        msg = _UNREGISTERED_CODE.format(value=value)
        raise ValueError(msg)
    return value


class Position(BaseModel):
    """A code-point offset with a 1-based line and column."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    line: int = Field(ge=1)
    column: int = Field(ge=1)
    offset: int = Field(ge=0)


class Location(BaseModel):
    """A half-open source span inside a model-relative TMDL document."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    file: str
    start: Position
    end: Position

    @field_validator("file")
    @classmethod
    def _document_id(cls, value: str) -> str:
        return _validate_document_id(value)

    @model_validator(mode="after")
    def _ordered_span(self) -> Location:
        if self.end.offset < self.start.offset:
            raise ValueError(_ORDERED_SPAN)
        return self


class Diagnostic(BaseModel):
    """One parser, domain-rule, or DAX-analyzer finding."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    severity: Severity
    message: str
    hint: str | None = None
    details: dict[str, JsonValue] | None = None
    location: Location | None = None

    @field_validator("id")
    @classmethod
    def _registered_id(cls, value: str) -> str:
        return _validate_registered_code(value)


class Error(BaseModel):
    """A command failure outcome with its stable code and optional context."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str
    message: str
    hint: str | None = None
    details: dict[str, JsonValue] | None = None
    location: Location | None = None
    diagnostics: tuple[Diagnostic, ...] | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
    )

    @field_validator("code")
    @classmethod
    def _registered_code(cls, value: str) -> str:
        return _validate_registered_code(value)


class Envelope(BaseModel):
    """The single JSON object emitted on stdout under ``--json``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    command: str | None
    ok: bool
    data: JsonValue = None
    warnings: tuple[Diagnostic, ...] = ()
    error: Error | None = None

    @field_validator("command")
    @classmethod
    def _canonical_command(cls, value: str | None) -> str | None:
        if value is not None and (not value or value != value.strip()):
            raise ValueError(_CANONICAL_COMMAND)
        return value

    @model_validator(mode="after")
    def _outcome_consistency(self) -> Envelope:
        if self.ok and self.error is not None:
            raise ValueError(_SUCCESS_WITH_ERROR)
        if not self.ok and self.error is None:
            raise ValueError(_FAILURE_WITHOUT_ERROR)
        if not self.ok and self.data is not None:
            raise ValueError(_FAILURE_WITH_DATA)
        if any(warning.severity != "warning" for warning in self.warnings):
            raise ValueError(_WARNING_SEVERITY)
        return self


class PlanTarget(BaseModel):
    """The object a planned change targets."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: str
    name: str
    table: str | None = None


class FileChangeSummary(BaseModel):
    """A planned file write, identified by model-relative POSIX path."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str
    summary: str

    @field_validator("path")
    @classmethod
    def _document_id(cls, value: str) -> str:
        return _validate_document_id(value)


class PlannedChange(BaseModel):
    """One logical edit with its target, file effects, and before/after summary."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    operation: str
    target: PlanTarget
    files: tuple[FileChangeSummary, ...] = ()
    before: str | None = None
    after: str | None = None


class Plan(BaseModel):
    """An ordered change plan returned by dry-run and mutation outcomes."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    changes: tuple[PlannedChange, ...] = ()
    diagnostics: tuple[Diagnostic, ...] = ()

    @model_validator(mode="after")
    def _warning_only_diagnostics(self) -> Plan:
        if any(diagnostic.severity != "warning" for diagnostic in self.diagnostics):
            raise ValueError(_PLAN_WARNING_SEVERITY)
        return self
