"""Best-effort merge of parsed TMDL documents into an immutable snapshot."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from pdikit.domain.diagnostics import Diagnostic
from pdikit.domain.document import NodeKind, TmdlDocument, TmdlNode
from pdikit.domain.snapshot import (
    Column,
    Measure,
    ReadOnlyObject,
    Relationship,
    SemanticModel,
    Snapshot,
    Table,
)
from pdikit.domain.values import (
    DocumentId,
    Expression,
    ObjectName,
    QualifiedName,
    Severity,
    SourceRef,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

__all__ = ["build_snapshot", "parse_qualified_name"]

_DUPLICATE_PROPERTY = "tmdl.duplicate-property"
_DUPLICATE_DECLARATION = "model.duplicate-declaration"
_DUPLICATE_CHILD = "model.duplicate-child"
_MISSING_ENDPOINT = "relationship.missing-endpoint"
_QUALIFIED_SEGMENTS = 2
_READ_ONLY_NESTED_KINDS = frozenset({"hierarchy", "level", "partition"})

_TYPED_READ_ONLY_TOP_LEVEL = {
    "culture": "culture",
    "cultureinfo": "culture",
    "role": "role",
    "perspective": "perspective",
    "hierarchy": "hierarchy",
    "partition": "partition",
    "level": "level",
}


@dataclass(slots=True)
class _TableAccumulator:
    name: ObjectName
    description: str | None = None
    is_hidden: bool = False
    source: SourceRef | None = None
    document_id: DocumentId | None = None
    properties: list[tuple[str, str]] = field(default_factory=list)
    property_keys: set[str] = field(default_factory=set)
    columns: list[Column] = field(default_factory=list)
    column_keys: set[str] = field(default_factory=set)
    measures: list[Measure] = field(default_factory=list)
    measure_keys: set[str] = field(default_factory=set)


def parse_qualified_name(
    text: str,
    *,
    default_table: ObjectName | None = None,
) -> QualifiedName | None:
    """Parse a possibly quoted ``Table.Column`` reference."""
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
    cleaned = [segment.strip() for segment in segments]
    if any(segment == "" for segment in cleaned):
        return None
    if len(cleaned) == _QUALIFIED_SEGMENTS:
        return QualifiedName(table=ObjectName(cleaned[0]), name=ObjectName(cleaned[1]))
    if len(cleaned) == 1 and default_table is not None:
        return QualifiedName(table=default_table, name=ObjectName(cleaned[0]))
    return None


def _description(node: TmdlNode) -> str | None:
    return node.description.text if node.description is not None else None


def _property_text(node: TmdlNode, key: str) -> str | None:
    prop = node.find_property(key)
    if prop is None:
        return None
    if prop.value is not None:
        return prop.value
    if prop.expression is not None:
        return prop.expression.value
    return None


def _expression(node: TmdlNode) -> Expression | None:
    return node.expression


def _bool_value(node: TmdlNode, key: str) -> bool | None:
    prop = node.find_property(key)
    if prop is not None:
        raw = (prop.value or "").strip().casefold()
        if raw in {"true", "1", "yes"}:
            return True
        return raw not in {"false", "0", "no"}
    if node.has_flag(key):
        return True
    return None


def _duplicate_property_diagnostic(
    key: str,
    child: TmdlNode,
    first_source: SourceRef | None,
) -> Diagnostic:
    related = (first_source,) if first_source is not None else ()
    return Diagnostic(
        id=_DUPLICATE_PROPERTY,
        severity=Severity.ERROR,
        message=f"Property '{key}' is declared more than once.",
        hint="Remove the duplicate property declaration.",
        source=child.span,
        related_sources=related,
    )


def _collect_node_properties(
    node: TmdlNode,
    diagnostics: list[Diagnostic],
    *,
    existing_keys: set[str] | None = None,
) -> tuple[list[tuple[str, str]], set[str]]:
    seen = set(existing_keys or ())
    first_sources: dict[str, SourceRef] = {}
    properties: list[tuple[str, str]] = []
    for child in node.children:
        if child.kind not in {NodeKind.PROPERTY, NodeKind.FLAG}:
            continue
        key = child.property_key or ""
        key_folded = key.casefold()
        if key_folded in seen:
            diagnostics.append(
                _duplicate_property_diagnostic(key, child, first_sources.get(key_folded))
            )
            continue
        seen.add(key_folded)
        first_sources[key_folded] = child.span
        if child.kind is NodeKind.FLAG:
            properties.append((key, "true"))
        elif child.expression is not None:
            properties.append((key, child.expression.value))
        else:
            properties.append((key, child.value or ""))
    return properties, seen


def _build_column(
    node: TmdlNode,
    table: ObjectName,
    document_id: DocumentId,
    diagnostics: list[Diagnostic],
) -> Column | None:
    if node.name is None:
        return None
    properties, _ = _collect_node_properties(node, diagnostics)
    sort_by_text = _property_text(node, "sortByColumn")
    sort_by = (
        parse_qualified_name(sort_by_text, default_table=table)
        if sort_by_text is not None
        else None
    )
    source_column_text = _property_text(node, "sourceColumn")
    source_column = (
        parse_qualified_name(source_column_text, default_table=table)
        if source_column_text is not None
        else None
    )
    return Column(
        table=table,
        name=node.name,
        data_type=_property_text(node, "dataType"),
        source_column=source_column,
        expression=_expression(node),
        format_string=_property_text(node, "formatString"),
        display_folder=_property_text(node, "displayFolder"),
        summarize_by=_property_text(node, "summarizeBy"),
        sort_by_column=sort_by,
        is_hidden=bool(_bool_value(node, "isHidden")),
        description=_description(node),
        source=node.span,
        document_id=document_id,
        properties=tuple(properties),
    )


def _build_measure(
    node: TmdlNode,
    table: ObjectName,
    document_id: DocumentId,
    diagnostics: list[Diagnostic],
) -> Measure | None:
    if node.name is None:
        return None
    properties, _ = _collect_node_properties(node, diagnostics)
    return Measure(
        table=table,
        name=node.name,
        expression=_expression(node),
        format_string=_property_text(node, "formatString"),
        display_folder=_property_text(node, "displayFolder"),
        is_hidden=bool(_bool_value(node, "isHidden")),
        description=_description(node),
        source=node.span,
        document_id=document_id,
        properties=tuple(properties),
    )


class _ReadOnlyCollector:
    __slots__ = ("_diagnostics", "_document_id", "_output")

    def __init__(
        self,
        document_id: DocumentId,
        diagnostics: list[Diagnostic],
        output: list[ReadOnlyObject],
    ) -> None:
        self._document_id = document_id
        self._diagnostics = diagnostics
        self._output = output

    def collect(
        self,
        node: TmdlNode,
        *,
        parent_kind: str | None,
        parent_name: ObjectName | None,
    ) -> None:
        for child in node.children:
            if child.kind is not NodeKind.DECLARATION:
                continue
            keyword = (child.keyword or "").casefold()
            if keyword in _READ_ONLY_NESTED_KINDS:
                properties, _ = _collect_node_properties(child, self._diagnostics)
                self._output.append(
                    ReadOnlyObject(
                        kind=keyword,
                        name=child.name,
                        document_id=self._document_id,
                        parent_kind=parent_kind,
                        parent_name=parent_name,
                        source=child.span,
                        properties=tuple(properties),
                    )
                )
                self.collect(child, parent_kind=keyword, parent_name=child.name)
            else:
                self.collect(child, parent_kind=parent_kind, parent_name=parent_name)


class _SnapshotBuilder:
    __slots__ = (
        "_diagnostics",
        "_model",
        "_model_source",
        "_read_only",
        "_relationship_keys",
        "_relationships",
        "_table_accumulators",
        "_table_order",
    )

    def __init__(self) -> None:
        self._diagnostics: list[Diagnostic] = []
        self._model = SemanticModel()
        self._model_source: SourceRef | None = None
        self._table_accumulators: dict[str, _TableAccumulator] = {}
        self._table_order: list[str] = []
        self._relationships: list[Relationship] = []
        self._relationship_keys: dict[str, SourceRef | None] = {}
        self._read_only: list[ReadOnlyObject] = []

    def build(self, documents: Iterable[TmdlDocument]) -> tuple[Snapshot, tuple[Diagnostic, ...]]:
        document_tuple = tuple(documents)
        for document in document_tuple:
            for node in document.nodes:
                if node.kind is NodeKind.DECLARATION:
                    self._apply_root(node, document.document_id)
        tables = tuple(
            Table(
                name=accumulator.name,
                description=accumulator.description,
                is_hidden=accumulator.is_hidden,
                columns=tuple(accumulator.columns),
                measures=tuple(accumulator.measures),
                source=accumulator.source,
                document_id=accumulator.document_id,
                properties=tuple(accumulator.properties),
            )
            for accumulator in (self._table_accumulators[key] for key in self._table_order)
        )
        snapshot = Snapshot(
            model=self._model,
            tables=tables,
            relationships=tuple(self._relationships),
            read_only_objects=tuple(self._read_only),
            document_ids=tuple(document.document_id for document in document_tuple),
        )
        return snapshot, tuple(self._diagnostics)

    def _apply_root(self, node: TmdlNode, document_id: DocumentId) -> None:
        keyword = (node.keyword or "").casefold()
        if keyword == "table":
            self._apply_table(node, document_id)
        elif keyword == "relationship":
            self._apply_relationship(node, document_id)
        elif keyword == "model":
            self._apply_model(node, document_id)
        elif keyword in _TYPED_READ_ONLY_TOP_LEVEL:
            self._append_read_only(node, document_id, keyword)
        else:
            _ReadOnlyCollector(document_id, self._diagnostics, self._read_only).collect(
                node,
                parent_kind=None,
                parent_name=None,
            )

    def _append_read_only(
        self,
        node: TmdlNode,
        document_id: DocumentId,
        keyword: str,
    ) -> None:
        properties, _ = _collect_node_properties(node, self._diagnostics)
        self._read_only.append(
            ReadOnlyObject(
                kind=_TYPED_READ_ONLY_TOP_LEVEL[keyword],
                name=node.name,
                document_id=document_id,
                source=node.span,
                properties=tuple(properties),
            )
        )

    def _apply_model(self, node: TmdlNode, document_id: DocumentId) -> None:
        if self._model.document_id is not None:
            related = (self._model_source,) if self._model_source is not None else ()
            self._diagnostics.append(
                Diagnostic(
                    id=_DUPLICATE_DECLARATION,
                    severity=Severity.ERROR,
                    message="The model declaration is declared more than once.",
                    hint="Declare 'model' only once.",
                    source=node.span,
                    related_sources=related,
                )
            )
            return
        properties, _ = _collect_node_properties(node, self._diagnostics)
        self._model = SemanticModel(
            name=node.name,
            culture=_property_text(node, "culture") or _property_text(node, "cultureInfo"),
            description=_description(node),
            source=node.span,
            document_id=document_id,
            properties=tuple(properties),
        )
        self._model_source = node.span

    def _apply_relationship(self, node: TmdlNode, document_id: DocumentId) -> None:
        relationship = self._build_relationship(node, document_id)
        if relationship is None:
            return
        key = relationship.identifier.key
        if key in self._relationship_keys:
            first = self._relationship_keys[key]
            self._diagnostics.append(
                Diagnostic(
                    id=_DUPLICATE_DECLARATION,
                    severity=Severity.ERROR,
                    message=(
                        f"Relationship '{relationship.identifier.value}' is declared "
                        "more than once."
                    ),
                    hint="Relationship identifiers must be unique.",
                    source=node.span,
                    related_sources=(first,) if first is not None else (),
                )
            )
            return
        self._relationship_keys[key] = node.span
        self._relationships.append(relationship)

    def _build_relationship(
        self,
        node: TmdlNode,
        document_id: DocumentId,
    ) -> Relationship | None:
        if node.name is None:
            return None
        from_text = _property_text(node, "fromColumn")
        to_text = _property_text(node, "toColumn")
        from_column = parse_qualified_name(from_text) if from_text is not None else None
        to_column = parse_qualified_name(to_text) if to_text is not None else None
        if from_column is None or to_column is None:
            self._diagnostics.append(
                Diagnostic(
                    id=_MISSING_ENDPOINT,
                    severity=Severity.ERROR,
                    message=(
                        f"Relationship '{node.name.value}' is missing a valid fromColumn or "
                        "toColumn."
                    ),
                    hint="Set fromColumn and toColumn to qualified Table.Column references.",
                    source=node.span,
                )
            )
            return None
        properties, _ = _collect_node_properties(node, self._diagnostics)
        active = _bool_value(node, "isActive")
        return Relationship(
            identifier=node.name,
            from_column=from_column,
            to_column=to_column,
            is_active=True if active is None else active,
            cross_filtering_behavior=_property_text(node, "crossFilteringBehavior"),
            from_cardinality=_property_text(node, "fromCardinality"),
            to_cardinality=_property_text(node, "toCardinality"),
            description=_description(node),
            source=node.span,
            document_id=document_id,
            properties=tuple(properties),
        )

    def _apply_table(self, node: TmdlNode, document_id: DocumentId) -> None:
        if node.name is None:
            return
        key = node.name.key
        accumulator = self._table_accumulators.get(key)
        if accumulator is None:
            accumulator = _TableAccumulator(
                name=node.name,
                description=_description(node),
                is_hidden=bool(_bool_value(node, "isHidden")),
                source=node.span,
                document_id=document_id,
            )
            self._table_accumulators[key] = accumulator
            self._table_order.append(key)
        properties, seen = _collect_node_properties(
            node,
            self._diagnostics,
            existing_keys=accumulator.property_keys,
        )
        accumulator.property_keys = seen
        accumulator.properties.extend(properties)
        for child in node.children:
            if child.kind is NodeKind.DECLARATION:
                self._apply_table_child(accumulator, child, document_id)
        _ReadOnlyCollector(document_id, self._diagnostics, self._read_only).collect(
            node,
            parent_kind="table",
            parent_name=node.name,
        )

    def _apply_table_child(
        self,
        accumulator: _TableAccumulator,
        child: TmdlNode,
        document_id: DocumentId,
    ) -> None:
        keyword = (child.keyword or "").casefold()
        if keyword == "column" and child.name is not None:
            self._add_column(accumulator, child, document_id)
        elif keyword == "measure" and child.name is not None:
            self._add_measure(accumulator, child, document_id)

    def _add_column(
        self,
        accumulator: _TableAccumulator,
        child: TmdlNode,
        document_id: DocumentId,
    ) -> None:
        if child.name is None:
            return
        if child.name.key in accumulator.column_keys:
            self._diagnostics.append(
                Diagnostic(
                    id=_DUPLICATE_CHILD,
                    severity=Severity.ERROR,
                    message=(
                        f"Duplicate column '{child.name.value}' in table "
                        f"'{accumulator.name.value}'."
                    ),
                    hint="Remove one of the duplicate column declarations.",
                    source=child.span,
                )
            )
            return
        column = _build_column(child, accumulator.name, document_id, self._diagnostics)
        if column is not None:
            accumulator.column_keys.add(child.name.key)
            accumulator.columns.append(column)

    def _add_measure(
        self,
        accumulator: _TableAccumulator,
        child: TmdlNode,
        document_id: DocumentId,
    ) -> None:
        if child.name is None:
            return
        if child.name.key in accumulator.measure_keys:
            self._diagnostics.append(
                Diagnostic(
                    id=_DUPLICATE_CHILD,
                    severity=Severity.ERROR,
                    message=(
                        f"Duplicate measure '{child.name.value}' in table "
                        f"'{accumulator.name.value}'."
                    ),
                    hint="Remove one of the duplicate measure declarations.",
                    source=child.span,
                )
            )
            return
        measure = _build_measure(child, accumulator.name, document_id, self._diagnostics)
        if measure is not None:
            accumulator.measure_keys.add(child.name.key)
            accumulator.measures.append(measure)


def build_snapshot(
    documents: Iterable[TmdlDocument],
) -> tuple[Snapshot, tuple[Diagnostic, ...]]:
    """Merge parsed documents in deterministic order into a best-effort snapshot."""
    return _SnapshotBuilder().build(documents)
