"""Core domain value objects shared by documents, snapshots, and diagnostics."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import override

__all__ = [
    "DocumentId",
    "Expression",
    "ExpressionForm",
    "ExpressionLanguage",
    "ObjectName",
    "QualifiedName",
    "Severity",
    "SourceRef",
    "parse_qualified_name",
    "split_reference_segments",
]

_EMPTY_DOCUMENT_ID = "document id must not be empty"
_RELATIVE_DOCUMENT_ID = "document id must be a relative POSIX path"
_BAD_DOCUMENT_ID_SEGMENT = "document id must not contain empty, '.', or '..' segments"
_EMPTY_NAME = "object name must not be empty"
_QUALIFIED_SEGMENTS = 2


@dataclass(frozen=True, slots=True)
class DocumentId:
    """A model-relative POSIX path identifying one TMDL document."""

    value: str

    def __post_init__(self) -> None:
        if not self.value:
            raise ValueError(_EMPTY_DOCUMENT_ID)
        if "\\" in self.value or self.value.startswith("/") or self.value[1:2] == ":":
            raise ValueError(_RELATIVE_DOCUMENT_ID)
        if any(part in {"", ".", ".."} for part in self.value.split("/")):
            raise ValueError(_BAD_DOCUMENT_ID_SEGMENT)

    @override
    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True, eq=False)
class ObjectName:
    """A decoded TMDL object name compared case-insensitively."""

    value: str
    raw: str | None = None
    _key: str = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not self.value:
            raise ValueError(_EMPTY_NAME)
        object.__setattr__(self, "_key", self.value.casefold())

    @property
    def key(self) -> str:
        return self._key

    @override
    def __eq__(self, other: object) -> bool:
        if not isinstance(other, ObjectName):
            return NotImplemented
        return self.key == other.key

    @override
    def __hash__(self) -> int:
        return hash(self.key)

    @override
    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True)
class QualifiedName:
    """A two-segment reference such as ``Table.Column``."""

    table: ObjectName
    name: ObjectName

    @override
    def __str__(self) -> str:
        return f"{self.table.value}.{self.name.value}"


def split_reference_segments(text: str) -> tuple[str, ...] | None:
    """Split a possibly quoted reference into non-empty decoded segments."""
    segments: list[str] = []
    current: list[str] = []
    index = 0
    in_quote = False
    while index < len(text):
        char = text[index]
        if char == "'":
            if in_quote and index + 1 < len(text) and text[index + 1] == "'":
                current.append("'")
                index += 2
                continue
            in_quote = not in_quote
            index += 1
            continue
        if char == "." and not in_quote:
            segments.append("".join(current))
            current = []
            index += 1
            continue
        current.append(char)
        index += 1
    if in_quote:
        return None
    segments.append("".join(current))
    cleaned = tuple(segment.strip() for segment in segments)
    if any(segment == "" for segment in cleaned):
        return None
    return cleaned


def parse_qualified_name(
    text: str,
    *,
    default_table: ObjectName | None = None,
) -> QualifiedName | None:
    """Parse a possibly quoted ``Table.Column`` reference."""
    cleaned = split_reference_segments(text)
    if cleaned is None:
        return None
    if len(cleaned) == _QUALIFIED_SEGMENTS:
        return QualifiedName(table=ObjectName(cleaned[0]), name=ObjectName(cleaned[1]))
    if len(cleaned) == 1 and default_table is not None:
        return QualifiedName(table=default_table, name=ObjectName(cleaned[0]))
    return None


@dataclass(frozen=True, slots=True)
class SourceRef:
    """A half-open source span with 1-based line/column coordinates."""

    document: DocumentId
    start: int
    end: int
    start_line: int
    start_column: int
    end_line: int
    end_column: int

    def __post_init__(self) -> None:
        if self.start < 0 or self.end < self.start:
            msg = "source span offsets must be ordered and non-negative"
            raise ValueError(msg)
        if self.start_line < 1 or self.end_line < 1:
            msg = "source span lines are 1-based"
            raise ValueError(msg)
        if self.start_column < 1 or self.end_column < 1:
            msg = "source span columns are 1-based"
            raise ValueError(msg)

    @property
    def document_id(self) -> DocumentId:
        return self.document


class Severity(StrEnum):
    """Diagnostic severity level."""

    ERROR = "error"
    WARNING = "warning"


class ExpressionForm(StrEnum):
    """How an expression is written in a TMDL document."""

    INLINE = "inline"
    INDENTED = "indented"
    FENCED = "fenced"


class ExpressionLanguage(StrEnum):
    """Inferred expression payload language; the payload is never parsed here."""

    DAX = "dax"
    M = "m"
    JSON = "json"
    XML = "xml"
    NATIVE_QUERY = "native_query"
    TEXT = "text"


@dataclass(frozen=True, slots=True)
class Expression:
    """An expression payload with its raw span and dedented semantic value."""

    raw_span: SourceRef
    value: str
    form: ExpressionForm
    language: ExpressionLanguage

    @property
    def is_empty(self) -> bool:
        return self.value.strip() == ""
