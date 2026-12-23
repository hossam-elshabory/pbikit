"""Relationship use cases: plan add, update, and guarded deletion by endpoints."""

from __future__ import annotations

from dataclasses import dataclass, replace
from hashlib import sha256
from typing import TYPE_CHECKING
from uuid import uuid4

from pdikit.application.field_edits import normalize_clear_fields as _normalize_clear_fields
from pdikit.application.field_edits import rewrite_property_line
from pdikit.application.measure_targets import indent_unit
from pdikit.application.mutation import PlanRefusedError
from pdikit.application.tmdl_edit import LineInsertion, LineReplacement, apply_line_edits
from pdikit.application.tmdl_nodes import (
    bool_property_value,
    child_line_range,
    find_flag,
    header_line_index,
    properties_insertion_anchor,
    remove_declaration_text,
)
from pdikit.domain.change_plan import ChangePlan, FileChange, PlannedChange, PlanTarget
from pdikit.domain.diagnostics import Diagnostic
from pdikit.domain.document import NodeKind
from pdikit.domain.tmdl_render import render_relationship_lines
from pdikit.domain.tmdl_values import ENUM_VALUES, canonical_enum_value
from pdikit.domain.values import (
    DocumentId,
    ObjectName,
    QualifiedName,
    Severity,
    SourceRef,
    parse_qualified_name,
)
from pdikit.errors import PdikitError

if TYPE_CHECKING:
    from pdikit.domain.document import TmdlDocument, TmdlNode
    from pdikit.domain.snapshot import Table
    from pdikit.ports.model_store import LoadedModel

__all__ = [
    "CLEARABLE_RELATIONSHIP_FIELDS",
    "RelationshipAddRequest",
    "RelationshipDeleteRequest",
    "RelationshipUpdateRequest",
    "add_relationship_plan",
    "delete_relationship_plan",
    "normalize_clear_fields",
    "normalize_relationship_add_request",
    "normalize_relationship_update_request",
    "update_relationship_plan",
    "validate_relationship_endpoints",
    "validate_relationship_update_request",
]

CLEARABLE_RELATIONSHIP_FIELDS = (
    "from-cardinality",
    "to-cardinality",
    "cross-filtering-behavior",
    "is-active",
)

_RELATIONSHIP_PROPERTY_ORDER = (
    "isActive",
    "crossFilteringBehavior",
    "fromCardinality",
    "toCardinality",
)
_AMBIGUITY_ERROR_IDS = frozenset(
    {
        "model.duplicate-declaration",
        "model.duplicate-child",
        "tmdl.duplicate-property",
    }
)


@dataclass(frozen=True, slots=True)
class RelationshipAddRequest:
    """Typed values for one ``relationship add`` invocation."""

    from_table: str
    from_column: str
    to_table: str
    to_column: str
    from_cardinality: str | None = None
    to_cardinality: str | None = None
    cross_filtering_behavior: str | None = None
    is_active: bool | None = None
    identifier: str | None = None


@dataclass(frozen=True, slots=True)
class RelationshipUpdateRequest:
    """Typed values for one ``relationship update`` invocation."""

    from_table: str
    from_column: str
    to_table: str
    to_column: str
    from_cardinality: str | None = None
    to_cardinality: str | None = None
    cross_filtering_behavior: str | None = None
    is_active: bool | None = None
    clear: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RelationshipDeleteRequest:
    """Typed values for one ``relationship delete`` invocation."""

    from_table: str
    from_column: str
    to_table: str
    to_column: str


@dataclass(frozen=True, slots=True)
class _RelationshipSite:
    document: TmdlDocument
    node: TmdlNode


def validate_relationship_endpoints(
    from_table: str,
    from_column: str,
    to_table: str,
    to_column: str,
) -> None:
    """Reject empty endpoint segments as a usage error."""
    values = (from_table, from_column, to_table, to_column)
    if any(value == "" for value in values):
        raise PdikitError(
            code="cli.usage.invalid-value",
            message="Relationship endpoint names must not be empty.",
            hint=(
                "Provide non-empty values for --from-table, --from-column, "
                "--to-table, and --to-column."
            ),
        )


def _canonical_enum(property_key: str, value: str | None, flag: str) -> str | None:
    if value is None:
        return None
    canonical = canonical_enum_value(property_key, value)
    if canonical is not None:
        return canonical
    allowed = ", ".join(ENUM_VALUES.get(property_key, ()))
    raise PdikitError(
        code="cli.usage.invalid-value",
        message=f"Invalid value '{value}' for --{flag}.",
        hint=f"Use one of: {allowed}.",
    )


def normalize_relationship_add_request(request: RelationshipAddRequest) -> RelationshipAddRequest:
    """Validate and canonicalize a ``relationship add`` request at the usage boundary."""
    validate_relationship_endpoints(
        request.from_table,
        request.from_column,
        request.to_table,
        request.to_column,
    )
    if request.identifier is not None and request.identifier == "":
        raise PdikitError(
            code="cli.usage.invalid-value",
            message="Relationship identifier must not be empty.",
            hint="Omit the identifier so pdikit generates a UUID v4.",
        )
    return replace(
        request,
        from_cardinality=_canonical_enum(
            "fromcardinality",
            request.from_cardinality,
            "from-cardinality",
        ),
        to_cardinality=_canonical_enum(
            "tocardinality",
            request.to_cardinality,
            "to-cardinality",
        ),
        cross_filtering_behavior=_canonical_enum(
            "crossfilteringbehavior",
            request.cross_filtering_behavior,
            "cross-filtering-behavior",
        ),
    )


def normalize_clear_fields(clear_fields: tuple[str, ...]) -> tuple[str, ...]:
    """Validate and deduplicate repeatable relationship ``--clear`` field names."""
    return _normalize_clear_fields(clear_fields, CLEARABLE_RELATIONSHIP_FIELDS)


def _clear_conflicts(
    request: RelationshipUpdateRequest,
    clear_fields: tuple[str, ...],
) -> list[str]:
    clear = frozenset(clear_fields)
    checks = (
        ("from-cardinality", request.from_cardinality),
        ("to-cardinality", request.to_cardinality),
        ("cross-filtering-behavior", request.cross_filtering_behavior),
        ("is-active", request.is_active),
    )
    return [field for field, value in checks if field in clear and value is not None]


def normalize_relationship_update_request(
    request: RelationshipUpdateRequest,
) -> RelationshipUpdateRequest:
    """Validate and canonicalize a ``relationship update`` request."""
    validate_relationship_endpoints(
        request.from_table,
        request.from_column,
        request.to_table,
        request.to_column,
    )
    clear_fields = normalize_clear_fields(request.clear)
    conflicts = _clear_conflicts(request, clear_fields)
    if conflicts:
        joined = ", ".join(conflicts)
        raise PdikitError(
            code="cli.usage.conflicting-options",
            message=f"Cannot clear and set the same field: {joined}.",
            hint="Use either the setting flag or --clear for each field, not both.",
        )
    return replace(
        request,
        from_cardinality=_canonical_enum(
            "fromcardinality",
            request.from_cardinality,
            "from-cardinality",
        ),
        to_cardinality=_canonical_enum(
            "tocardinality",
            request.to_cardinality,
            "to-cardinality",
        ),
        cross_filtering_behavior=_canonical_enum(
            "crossfilteringbehavior",
            request.cross_filtering_behavior,
            "cross-filtering-behavior",
        ),
        clear=clear_fields,
    )


def validate_relationship_update_request(request: RelationshipUpdateRequest) -> tuple[str, ...]:
    """Validate an update request and return its deduplicated clear fields."""
    return normalize_relationship_update_request(request).clear


def _ambiguous_relationship_file_diagnostic(legacy: TmdlDocument) -> Diagnostic:
    source = (
        legacy.nodes[0].span
        if legacy.nodes
        else SourceRef(
            document=legacy.document_id,
            start=0,
            end=0,
            start_line=1,
            start_column=1,
            end_line=1,
            end_column=1,
        )
    )
    return Diagnostic(
        id="model.ambiguous-relationship-file",
        severity=Severity.ERROR,
        message="Both 'relationships.tmdl' and 'relationship.tmdl' exist.",
        hint="Keep a single relationship document and remove the duplicate file.",
        source=source,
    )


def _relationship_document(
    loaded: LoadedModel,
    baseline_errors: tuple[Diagnostic, ...],
) -> tuple[TmdlDocument | None, DocumentId]:
    canonical: TmdlDocument | None = None
    legacy: TmdlDocument | None = None
    for document in loaded.documents:
        folded = document.document_id.value.casefold()
        if folded == "relationships.tmdl":
            canonical = document
        elif folded == "relationship.tmdl":
            legacy = document
    if canonical is not None and legacy is not None:
        diagnostic = next(
            (item for item in baseline_errors if item.id == "model.ambiguous-relationship-file"),
            _ambiguous_relationship_file_diagnostic(legacy),
        )
        raise PlanRefusedError(
            code="validation.failed",
            message="Validation failed with 1 error.",
            hint="Keep a single relationship document and remove the duplicate file.",
            diagnostics=(diagnostic,),
        )
    if canonical is not None:
        return canonical, canonical.document_id
    if legacy is not None:
        return legacy, legacy.document_id
    return None, DocumentId("relationships.tmdl")


def _relationship_sites(loaded: LoadedModel) -> tuple[_RelationshipSite, ...]:
    return tuple(
        _RelationshipSite(document=document, node=node)
        for document in loaded.documents
        for node in document.nodes
        if node.kind is NodeKind.DECLARATION and (node.keyword or "").casefold() == "relationship"
    )


def _property_text(node: TmdlNode, key: str) -> str | None:
    prop = node.find_property(key)
    if prop is None:
        return None
    if prop.value is not None:
        return prop.value
    if prop.expression is not None:
        return prop.expression.value
    return None


def _node_endpoints(node: TmdlNode) -> tuple[QualifiedName, QualifiedName] | None:
    from_text = _property_text(node, "fromColumn")
    to_text = _property_text(node, "toColumn")
    if from_text is None or to_text is None:
        return None
    from_column = parse_qualified_name(from_text)
    to_column = parse_qualified_name(to_text)
    if from_column is None or to_column is None:
        return None
    return from_column, to_column


def _requested_endpoints(
    request: RelationshipAddRequest | RelationshipUpdateRequest | RelationshipDeleteRequest,
) -> tuple[QualifiedName, QualifiedName]:
    return (
        QualifiedName(
            table=ObjectName(request.from_table),
            name=ObjectName(request.from_column),
        ),
        QualifiedName(
            table=ObjectName(request.to_table),
            name=ObjectName(request.to_column),
        ),
    )


def _endpoint_label(from_column: QualifiedName, to_column: QualifiedName) -> str:
    return f"{from_column} -> {to_column}"


def _require_table(loaded: LoadedModel, table_name: str) -> Table:
    table = loaded.snapshot.table(ObjectName(table_name))
    if table is None:
        raise PlanRefusedError(
            code="table.not-found",
            message=f"Table '{table_name}' was not found.",
            hint="Pass --from-table and --to-table with existing table names.",
        )
    return table


def _resolve_add_endpoints(
    loaded: LoadedModel,
    request: RelationshipAddRequest,
) -> tuple[QualifiedName, QualifiedName]:
    from_table = _require_table(loaded, request.from_table)
    from_column = from_table.column(ObjectName(request.from_column))
    if from_column is None:
        raise PlanRefusedError(
            code="column.not-found",
            message=(
                f"Column '{request.from_column}' was not found in table '{from_table.name.value}'."
            ),
            hint="Pass --from-column with an existing column in the source table.",
        )
    to_table = _require_table(loaded, request.to_table)
    to_column = to_table.column(ObjectName(request.to_column))
    if to_column is None:
        raise PlanRefusedError(
            code="column.not-found",
            message=(
                f"Column '{request.to_column}' was not found in table '{to_table.name.value}'."
            ),
            hint="Pass --to-column with an existing column in the target table.",
        )
    return (
        QualifiedName(table=from_table.name, name=from_column.name),
        QualifiedName(table=to_table.name, name=to_column.name),
    )


def _matching_sites(
    sites: tuple[_RelationshipSite, ...],
    from_column: QualifiedName,
    to_column: QualifiedName,
) -> tuple[_RelationshipSite, ...]:
    matches: list[_RelationshipSite] = []
    for site in sites:
        endpoints = _node_endpoints(site.node)
        if endpoints is None:
            continue
        site_from, site_to = endpoints
        if site_from == from_column and site_to == to_column:
            matches.append(site)
    return tuple(matches)


def _require_relationship_site(
    sites: tuple[_RelationshipSite, ...],
    from_column: QualifiedName,
    to_column: QualifiedName,
    baseline_errors: tuple[Diagnostic, ...],
) -> _RelationshipSite:
    label = _endpoint_label(from_column, to_column)
    matches = _matching_sites(sites, from_column, to_column)
    if not matches:
        raise PlanRefusedError(
            code="relationship.not-found",
            message=f"Relationship '{label}' was not found.",
            hint=(
                "Pass the four endpoint flags matching an existing relationship, or add it first."
            ),
        )
    if len(matches) > 1:
        raise PlanRefusedError(
            code="relationship.ambiguous",
            message=(
                f"Relationship '{label}' matches {len(matches)} declarations and cannot be "
                "resolved to one span."
            ),
            hint="Remove the duplicate relationship declarations and retry the mutation.",
        )
    site = matches[0]
    ambiguity = _site_ambiguity_errors(site, baseline_errors)
    if ambiguity:
        raise PlanRefusedError(
            code="validation.failed",
            message=f"Validation failed with {len(ambiguity)} error(s).",
            hint="Fix the ambiguous declaration or property and retry the mutation.",
            diagnostics=ambiguity,
        )
    return site


def _site_ambiguity_errors(
    site: _RelationshipSite,
    baseline_errors: tuple[Diagnostic, ...],
) -> tuple[Diagnostic, ...]:
    start = site.node.full_span.start
    end = site.node.full_span.end
    document_id = site.document.document_id
    related: list[Diagnostic] = []
    for diagnostic in baseline_errors:
        if diagnostic.id not in _AMBIGUITY_ERROR_IDS:
            continue
        sources = (diagnostic.source, *diagnostic.related_sources)
        if any(
            source is not None and source.document == document_id and start <= source.start < end
            for source in sources
        ):
            related.append(diagnostic)
    return tuple(related)


def _relationship_count(document: TmdlDocument) -> int:
    return sum(
        1
        for node in document.nodes
        if node.kind is NodeKind.DECLARATION and (node.keyword or "").casefold() == "relationship"
    )


def _noun(count: int) -> str:
    return "relationship" if count == 1 else "relationships"


def _file_change(
    loaded: LoadedModel,
    document: TmdlDocument,
    *,
    new_text: str,
    summary: str,
) -> FileChange:
    document_path = document.document_id.value
    return FileChange(
        document_id=document.document_id,
        path=loaded.location.definition_dir / document_path,
        original_hash=sha256(document.to_bytes()).hexdigest(),
        new_text=new_text,
        summary=summary,
        has_bom=document.has_bom,
    )


def _append_root_block(document: TmdlDocument, block_lines: tuple[str, ...]) -> str:
    insert_lines = list(block_lines)
    if document.text != "":
        last_line = document.lines[-1] if document.lines else None
        if last_line is None or not last_line.is_blank:
            insert_lines.insert(0, "")
    return apply_line_edits(
        document,
        insertions=(LineInsertion(len(document.lines), tuple(insert_lines)),),
    )


def _duplicate_relationship_diagnostic(
    endpoints: tuple[QualifiedName, QualifiedName],
    existing: _RelationshipSite,
) -> Diagnostic:
    from_column, to_column = endpoints
    return Diagnostic(
        id="relationship.duplicate",
        severity=Severity.ERROR,
        message=f"Relationship duplicates the endpoint pair '{from_column}' -> '{to_column}'.",
        hint="Keep only one relationship for each ordered endpoint pair.",
        source=existing.node.span,
    )


def add_relationship_plan(
    loaded: LoadedModel,
    baseline_errors: tuple[Diagnostic, ...],
    request: RelationshipAddRequest,
) -> ChangePlan:
    """Build a validated in-memory plan for adding one relationship."""
    normalized = normalize_relationship_add_request(request)
    document, document_id = _relationship_document(loaded, baseline_errors)
    from_column, to_column = _resolve_add_endpoints(loaded, normalized)
    sites = _relationship_sites(loaded)
    duplicates = _matching_sites(sites, from_column, to_column)
    if duplicates:
        diagnostic = _duplicate_relationship_diagnostic(
            (from_column, to_column),
            duplicates[0],
        )
        raise PlanRefusedError(
            code="validation.failed",
            message="Validation failed with 1 error.",
            hint="Fix the errors and retry the mutation.",
            diagnostics=(diagnostic,),
        )
    identifier = normalized.identifier if normalized.identifier is not None else str(uuid4())
    unit = indent_unit(document) if document is not None else "\t"
    block_lines = render_relationship_lines(
        identifier=identifier,
        from_column=(from_column.table.value, from_column.name.value),
        to_column=(to_column.table.value, to_column.name.value),
        from_cardinality=normalized.from_cardinality,
        to_cardinality=normalized.to_cardinality,
        cross_filtering_behavior=normalized.cross_filtering_behavior,
        is_active=True if normalized.is_active is None else normalized.is_active,
        declaration_indent="",
        indent_unit=unit,
    )
    label = _endpoint_label(from_column, to_column)
    if document is None:
        new_text = "\n".join(block_lines) + "\n"
        before_count = 0
        file_change = FileChange(
            document_id=document_id,
            path=loaded.location.definition_dir / document_id.value,
            original_hash=None,
            new_text=new_text,
            summary=f"Create relationship '{identifier}'",
            has_bom=False,
        )
        document_path = document_id.value
    else:
        before_count = _relationship_count(document)
        new_text = _append_root_block(document, block_lines)
        file_change = _file_change(
            loaded,
            document,
            new_text=new_text,
            summary=f"Insert relationship '{identifier}'",
        )
        document_path = document.document_id.value
    after_count = before_count + 1
    planned = PlannedChange(
        operation=f"add relationship '{label}'",
        target=PlanTarget(kind="relationship", name=ObjectName(identifier)),
        files=(file_change,),
        before=f"{before_count} {_noun(before_count)} in {document_path}",
        after=f"{after_count} {_noun(after_count)} in {document_path}",
    )
    return ChangePlan(changes=(planned,))


def _replace_property_line(
    document: TmdlDocument,
    prop: TmdlNode,
    value_text: str,
    replacements: list[LineReplacement],
) -> None:
    start, end, line = rewrite_property_line(document, prop, value_text)
    replacements.append(LineReplacement(start, end, (line,)))


def _remove_child(
    document: TmdlDocument,
    child: TmdlNode | None,
    replacements: list[LineReplacement],
) -> None:
    if child is None:
        return
    start, end = child_line_range(document, child)
    replacements.append(LineReplacement(start, end, ()))


def _edit_enum_option(  # noqa: PLR0913 - explicit edit inputs
    document: TmdlDocument,
    node: TmdlNode,
    *,
    canonical_key: str,
    enum_key: str,
    desired: str | None,
    clear: bool,
    property_indent: str,
    replacements: list[LineReplacement],
    new_properties: dict[str, str],
) -> None:
    prop = node.find_property(canonical_key)
    if clear:
        _remove_child(document, prop, replacements)
        return
    if desired is None:
        return
    if prop is None:
        new_properties[canonical_key] = f"{property_indent}{canonical_key}: {desired}"
        return
    current_raw = prop.value
    current_canonical = (
        canonical_enum_value(enum_key, current_raw) if current_raw is not None else None
    )
    current_value = current_canonical if current_canonical is not None else current_raw
    if current_value is not None and current_value.casefold() == desired.casefold():
        return
    _replace_property_line(document, prop, desired, replacements)


def _edit_is_active(  # noqa: PLR0913 - explicit edit inputs
    document: TmdlDocument,
    node: TmdlNode,
    *,
    desired: bool | None,
    clear: bool,
    property_indent: str,
    replacements: list[LineReplacement],
    new_properties: dict[str, str],
) -> None:
    prop = node.find_property("isActive")
    flag = find_flag(node, "isActive")
    if clear:
        _remove_child(document, prop, replacements)
        _remove_child(document, flag, replacements)
        return
    if desired is None:
        return
    if prop is not None:
        current = bool_property_value(prop)
    elif flag is not None:
        current = True
    else:
        current = True
    if desired == current:
        return
    if desired:
        _remove_child(document, prop, replacements)
        _remove_child(document, flag, replacements)
        return
    if prop is not None:
        _replace_property_line(document, prop, "false", replacements)
        return
    if flag is not None:
        start, end = child_line_range(document, flag)
        line = document.lines[start]
        key_raw = flag.property_key_raw or "isActive"
        replacements.append(LineReplacement(start, end, (f"{line.indent}{key_raw}: false",)))
        return
    new_properties["isActive"] = f"{property_indent}isActive: false"


def update_relationship_plan(
    loaded: LoadedModel,
    baseline_errors: tuple[Diagnostic, ...],
    request: RelationshipUpdateRequest,
) -> ChangePlan:
    """Build a validated in-memory plan for partially updating one relationship."""
    normalized = normalize_relationship_update_request(request)
    _document, _document_id = _relationship_document(loaded, baseline_errors)
    from_column, to_column = _requested_endpoints(normalized)
    site = _require_relationship_site(
        _relationship_sites(loaded),
        from_column,
        to_column,
        baseline_errors,
    )
    document = site.document
    node = site.node
    clear = frozenset(normalized.clear)
    header_index = header_line_index(document, node)
    header_line = document.lines[header_index]
    unit = indent_unit(document)
    declaration_indent = header_line.indent
    property_indent = declaration_indent + unit
    replacements: list[LineReplacement] = []
    new_properties: dict[str, str] = {}
    _edit_enum_option(
        document,
        node,
        canonical_key="crossFilteringBehavior",
        enum_key="crossfilteringbehavior",
        desired=normalized.cross_filtering_behavior,
        clear="cross-filtering-behavior" in clear,
        property_indent=property_indent,
        replacements=replacements,
        new_properties=new_properties,
    )
    _edit_enum_option(
        document,
        node,
        canonical_key="fromCardinality",
        enum_key="fromcardinality",
        desired=normalized.from_cardinality,
        clear="from-cardinality" in clear,
        property_indent=property_indent,
        replacements=replacements,
        new_properties=new_properties,
    )
    _edit_enum_option(
        document,
        node,
        canonical_key="toCardinality",
        enum_key="tocardinality",
        desired=normalized.to_cardinality,
        clear="to-cardinality" in clear,
        property_indent=property_indent,
        replacements=replacements,
        new_properties=new_properties,
    )
    _edit_is_active(
        document,
        node,
        desired=normalized.is_active,
        clear="is-active" in clear,
        property_indent=property_indent,
        replacements=replacements,
        new_properties=new_properties,
    )
    insertions: list[LineInsertion] = []
    if new_properties:
        ordered = tuple(
            new_properties[key] for key in _RELATIONSHIP_PROPERTY_ORDER if key in new_properties
        )
        anchor = properties_insertion_anchor(document, node, header_index)
        insertions.append(LineInsertion(anchor + 1, ordered))
    if not replacements and not insertions:
        return ChangePlan()
    new_text = apply_line_edits(
        document,
        replacements=tuple(replacements),
        insertions=tuple(insertions),
    )
    if new_text == document.text:
        return ChangePlan()
    label = _endpoint_label(from_column, to_column)
    identifier = node.name or ObjectName(label)
    document_path = document.document_id.value
    file_change = _file_change(
        loaded,
        document,
        new_text=new_text,
        summary=f"Update relationship '{identifier.value}'",
    )
    count = _relationship_count(document)
    planned = PlannedChange(
        operation=f"update relationship '{label}'",
        target=PlanTarget(kind="relationship", name=identifier),
        files=(file_change,),
        before=f"{count} {_noun(count)} in {document_path}",
        after=f"{count} {_noun(count)} in {document_path}",
    )
    return ChangePlan(changes=(planned,))


def delete_relationship_plan(
    loaded: LoadedModel,
    baseline_errors: tuple[Diagnostic, ...],
    request: RelationshipDeleteRequest,
) -> ChangePlan:
    """Build a validated in-memory plan for deleting one relationship declaration."""
    validate_relationship_endpoints(
        request.from_table,
        request.from_column,
        request.to_table,
        request.to_column,
    )
    _document, _document_id = _relationship_document(loaded, baseline_errors)
    from_column, to_column = _requested_endpoints(request)
    site = _require_relationship_site(
        _relationship_sites(loaded),
        from_column,
        to_column,
        baseline_errors,
    )
    document = site.document
    node = site.node
    new_text = remove_declaration_text(document, node)
    if new_text == document.text:
        return ChangePlan()
    label = _endpoint_label(from_column, to_column)
    identifier = node.name or ObjectName(label)
    document_path = document.document_id.value
    file_change = _file_change(
        loaded,
        document,
        new_text=new_text,
        summary=f"Delete relationship '{identifier.value}'",
    )
    before_count = _relationship_count(document)
    after_count = max(before_count - 1, 0)
    planned = PlannedChange(
        operation=f"delete relationship '{label}'",
        target=PlanTarget(kind="relationship", name=identifier),
        files=(file_change,),
        before=f"{before_count} {_noun(before_count)} in {document_path}",
        after=f"{after_count} {_noun(after_count)} in {document_path}",
    )
    return ChangePlan(changes=(planned,))
