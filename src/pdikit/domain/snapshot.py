"""Immutable merged semantic-model snapshot entities."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pdikit.domain.document import TmdlDocument
    from pdikit.domain.values import DocumentId, Expression, ObjectName, QualifiedName, SourceRef

__all__ = [
    "Column",
    "Measure",
    "ReadOnlyKind",
    "ReadOnlyObject",
    "Relationship",
    "SemanticModel",
    "Snapshot",
    "Table",
]

type PropertyList = tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class Column:
    """A typed table column; calculated columns carry their expression."""

    table: ObjectName
    name: ObjectName
    data_type: str | None = None
    source_column: QualifiedName | None = None
    expression: Expression | None = None
    format_string: str | None = None
    display_folder: str | None = None
    summarize_by: str | None = None
    sort_by_column: QualifiedName | None = None
    is_hidden: bool = False
    description: str | None = None
    source: SourceRef | None = None
    document_id: DocumentId | None = None
    properties: PropertyList = ()

    @property
    def is_calculated(self) -> bool:
        return self.expression is not None


@dataclass(frozen=True, slots=True)
class Measure:
    """A typed measure with its DAX expression and editable properties."""

    table: ObjectName
    name: ObjectName
    expression: Expression | None = None
    format_string: str | None = None
    display_folder: str | None = None
    is_hidden: bool = False
    description: str | None = None
    source: SourceRef | None = None
    document_id: DocumentId | None = None
    properties: PropertyList = ()


@dataclass(frozen=True, slots=True)
class Table:
    """A merged table declaration and its ordered columns and measures."""

    name: ObjectName
    description: str | None = None
    is_hidden: bool = False
    columns: tuple[Column, ...] = ()
    measures: tuple[Measure, ...] = ()
    source: SourceRef | None = None
    document_id: DocumentId | None = None
    properties: PropertyList = ()

    def measure(self, name: ObjectName) -> Measure | None:
        """Return the measure matching ``name`` case-insensitively."""
        return next((measure for measure in self.measures if measure.name == name), None)

    def column(self, name: ObjectName) -> Column | None:
        """Return the column matching ``name`` case-insensitively."""
        return next((column for column in self.columns if column.name == name), None)


@dataclass(frozen=True, slots=True)
class Relationship:
    """A relationship addressed by its from/to column endpoints."""

    identifier: ObjectName
    from_column: QualifiedName
    to_column: QualifiedName
    is_active: bool = True
    cross_filtering_behavior: str | None = None
    from_cardinality: str | None = None
    to_cardinality: str | None = None
    description: str | None = None
    source: SourceRef | None = None
    document_id: DocumentId | None = None
    properties: PropertyList = ()


class ReadOnlyKind(StrEnum):
    """The typed read-only object kinds pdikit exposes in v1."""

    TABLE = "table"
    HIERARCHY = "hierarchy"
    LEVEL = "level"
    PARTITION = "partition"
    CULTURE = "culture"
    ROLE = "role"
    PERSPECTIVE = "perspective"


@dataclass(frozen=True, slots=True)
class ReadOnlyObject:
    """A typed read-only object such as a hierarchy, partition, culture, or role."""

    kind: ReadOnlyKind
    name: ObjectName | None
    document_id: DocumentId
    parent_kind: ReadOnlyKind | None = None
    parent_name: ObjectName | None = None
    source: SourceRef | None = None
    properties: PropertyList = ()


@dataclass(frozen=True, slots=True)
class SemanticModel:
    """The model-level declaration facts."""

    name: ObjectName | None = None
    culture: str | None = None
    description: str | None = None
    source: SourceRef | None = None
    document_id: DocumentId | None = None
    properties: PropertyList = ()


@dataclass(frozen=True, slots=True)
class Snapshot:
    """An immutable, fully merged semantic view of all TMDL documents."""

    model: SemanticModel = SemanticModel()
    tables: tuple[Table, ...] = ()
    relationships: tuple[Relationship, ...] = ()
    read_only_objects: tuple[ReadOnlyObject, ...] = ()
    document_ids: tuple[DocumentId, ...] = ()
    documents: tuple[TmdlDocument, ...] = ()

    def __post_init__(self) -> None:
        if not self.documents:
            return
        derived = tuple(document.document_id for document in self.documents)
        if self.document_ids and self.document_ids != derived:
            msg = "snapshot document_ids must match documents order"
            raise ValueError(msg)
        object.__setattr__(self, "document_ids", derived)

    def table(self, name: ObjectName) -> Table | None:
        """Return the table matching ``name`` case-insensitively."""
        return next((table for table in self.tables if table.name == name), None)
