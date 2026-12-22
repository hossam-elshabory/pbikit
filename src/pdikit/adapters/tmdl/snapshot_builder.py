"""Best-effort merge of parsed TMDL documents into an immutable snapshot."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from pdikit.domain.document import NodeKind
from pdikit.domain.snapshot import (
    Column,
    Measure,
    ReadOnlyKind,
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
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from pdikit.domain.document import TmdlDocument, TmdlNode
    from pdikit.domain.values import SourceRef

__all__ = ["build_snapshot", "parse_qualified_name"]

_QUALIFIED_SEGMENTS = 2
_READ_ONLY_NESTED_KINDS = frozenset(
    {ReadOnlyKind.HIERARCHY, ReadOnlyKind.LEVEL, ReadOnlyKind.PARTITION}
)

_TYPED_READ_ONLY_TOP_LEVEL: dict[str, ReadOnlyKind] = {
    "culture": ReadOnlyKind.CULTURE,
    "cultureinfo": ReadOnlyKind.CULTURE,
    "role": ReadOnlyKind.ROLE,
    "perspective": ReadOnlyKind.PERSPECTIVE,
    "hierarchy": ReadOnlyKind.HIERARCHY,
    "partition": ReadOnlyKind.PARTITION,
    "level": ReadOnlyKind.LEVEL,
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


def _collect_node_properties(
    node: TmdlNode,
    *,
    existing_keys: set[str] | None = None,
) -> tuple[list[tuple[str, str]], set[str]]:
    seen = set(existing_keys or ())
    properties: list[tuple[str, str]] = []
    for child in node.children:
        if child.kind not in {NodeKind.PROPERTY, NodeKind.FLAG}:
            continue
        key = child.property_key or ""
        key_folded = key.casefold()
        if key_folded in seen:
            continue
        seen.add(key_folded)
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
) -> Column | None:
    if node.name is None:
        return None
    properties, _ = _collect_node_properties(node)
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
) -> Measure | None:
    if node.name is None:
        return None
    properties, _ = _collect_node_properties(node)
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
    __slots__ = ("_document_id", "_output")

    def __init__(self, document_id: DocumentId, output: list[ReadOnlyObject]) -> None:
        self._document_id = document_id
        self._output = output

    def collect(
        self,
        node: TmdlNode,
        *,
        parent_kind: ReadOnlyKind | None,
        parent_name: ObjectName | None,
    ) -> None:
        frames: list[tuple[TmdlNode, ReadOnlyKind | None, ObjectName | None, int]] = [
            (node, parent_kind, parent_name, 0)
        ]
        while frames:
            current, current_parent_kind, current_parent_name, index = frames[-1]
            if index >= len(current.children):
                frames.pop()
                continue
            child = current.children[index]
            frames[-1] = (current, current_parent_kind, current_parent_name, index + 1)
            if child.kind is not NodeKind.DECLARATION:
                continue
            keyword = (child.keyword or "").casefold()
            matched = next(
                (kind for kind in _READ_ONLY_NESTED_KINDS if kind.value == keyword),
                None,
            )
            if matched is not None:
                properties, _ = _collect_node_properties(child)
                self._output.append(
                    ReadOnlyObject(
                        kind=matched,
                        name=child.name,
                        document_id=self._document_id,
                        parent_kind=current_parent_kind,
                        parent_name=current_parent_name,
                        source=child.span,
                        properties=tuple(properties),
                    )
                )
                frames.append((child, matched, child.name, 0))
            else:
                frames.append((child, current_parent_kind, current_parent_name, 0))


class _SnapshotBuilder:
    __slots__ = (
        "_model",
        "_model_source",
        "_read_only",
        "_relationships",
        "_table_accumulators",
        "_table_order",
    )

    def __init__(self) -> None:
        self._model = SemanticModel()
        self._model_source: SourceRef | None = None
        self._table_accumulators: dict[str, _TableAccumulator] = {}
        self._table_order: list[str] = []
        self._relationships: list[Relationship] = []
        self._read_only: list[ReadOnlyObject] = []

    def build(self, documents: Iterable[TmdlDocument]) -> Snapshot:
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
        return Snapshot(
            model=self._model,
            tables=tables,
            relationships=tuple(self._relationships),
            read_only_objects=tuple(self._read_only),
            document_ids=tuple(document.document_id for document in document_tuple),
        )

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
            _ReadOnlyCollector(document_id, self._read_only).collect(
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
        properties, _ = _collect_node_properties(node)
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
            return
        properties, _ = _collect_node_properties(node)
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
        if node.name is None:
            return
        from_text = _property_text(node, "fromColumn")
        to_text = _property_text(node, "toColumn")
        from_column = parse_qualified_name(from_text) if from_text is not None else None
        to_column = parse_qualified_name(to_text) if to_text is not None else None
        if from_column is None or to_column is None:
            return
        properties, _ = _collect_node_properties(node)
        active = _bool_value(node, "isActive")
        self._relationships.append(
            Relationship(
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
        else:
            if accumulator.description is None:
                accumulator.description = _description(node)
            if _bool_value(node, "isHidden") is True:
                accumulator.is_hidden = True
        properties, seen = _collect_node_properties(
            node,
            existing_keys=accumulator.property_keys,
        )
        accumulator.property_keys = seen
        accumulator.properties.extend(properties)
        for child in node.children:
            if child.kind is NodeKind.DECLARATION:
                self._apply_table_child(accumulator, child, document_id)
        _ReadOnlyCollector(document_id, self._read_only).collect(
            node,
            parent_kind=ReadOnlyKind.TABLE,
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
        if child.name is None or child.name.key in accumulator.column_keys:
            return
        column = _build_column(child, accumulator.name, document_id)
        if column is not None:
            accumulator.column_keys.add(child.name.key)
            accumulator.columns.append(column)

    def _add_measure(
        self,
        accumulator: _TableAccumulator,
        child: TmdlNode,
        document_id: DocumentId,
    ) -> None:
        if child.name is None or child.name.key in accumulator.measure_keys:
            return
        measure = _build_measure(child, accumulator.name, document_id)
        if measure is not None:
            accumulator.measure_keys.add(child.name.key)
            accumulator.measures.append(measure)


def build_snapshot(documents: Iterable[TmdlDocument]) -> Snapshot:
    """Merge parsed documents in deterministic order into a best-effort snapshot."""
    return _SnapshotBuilder().build(documents)
