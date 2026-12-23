"""Column use cases: plan calculated/data adds, partial updates, and guarded deletion."""

from __future__ import annotations

from dataclasses import dataclass, replace
from hashlib import sha256
from typing import TYPE_CHECKING

from pdikit.application.field_edits import DeclarationEdits, field_mode
from pdikit.application.field_edits import normalize_clear_fields as _normalize_clear_fields
from pdikit.application.measure_targets import (
    TableSite,
    declaration_ambiguity_errors,
    expression_empty_diagnostic,
    indent_unit,
    line_for_offset,
    primary_table_site,
    table_sites,
)
from pdikit.application.mutation import PlanRefusedError
from pdikit.application.tmdl_edit import apply_line_edits
from pdikit.application.tmdl_nodes import (
    expression_end_line_index,
    header_line_index,
    insert_child_lines,
    remove_declaration_text,
)
from pdikit.domain.change_plan import ChangePlan, FileChange, PlannedChange, PlanTarget
from pdikit.domain.dax import is_effectively_empty_dax
from pdikit.domain.document import NodeKind
from pdikit.domain.tmdl_render import (
    normalize_expression_text,
    normalize_newlines,
    render_column_lines,
    render_reference_name,
)
from pdikit.domain.tmdl_values import ENUM_VALUES, canonical_enum_value
from pdikit.domain.values import ObjectName, QualifiedName, parse_qualified_name
from pdikit.errors import PdikitError

if TYPE_CHECKING:
    from pdikit.domain.diagnostics import Diagnostic
    from pdikit.domain.document import TmdlNode
    from pdikit.domain.snapshot import Column, Table
    from pdikit.ports.model_store import LoadedModel

__all__ = [
    "CLEARABLE_COLUMN_FIELDS",
    "ColumnAddRequest",
    "ColumnDeleteRequest",
    "ColumnUpdateRequest",
    "add_column_plan",
    "delete_column_plan",
    "normalize_clear_fields",
    "normalize_column_add_request",
    "normalize_column_update_request",
    "update_column_plan",
    "validate_column_names",
    "validate_column_update_request",
]

CLEARABLE_COLUMN_FIELDS = (
    "expression",
    "data-type",
    "source-column",
    "format-string",
    "display-folder",
    "description",
    "summarize-by",
    "sort-by-column",
    "is-hidden",
)

_PROPERTY_ORDER = (
    "dataType",
    "sourceColumn",
    "formatString",
    "displayFolder",
    "summarizeBy",
    "sortByColumn",
    "isHidden",
)


@dataclass(frozen=True, slots=True)
class ColumnAddRequest:
    """Typed values for one ``column add`` invocation."""

    table: str
    name: str
    expression: str | None = None
    data_type: str | None = None
    source_column: str | None = None
    format_string: str | None = None
    display_folder: str | None = None
    summarize_by: str | None = None
    sort_by_column: str | None = None
    description: str | None = None
    is_hidden: bool = False


@dataclass(frozen=True, slots=True)
class ColumnUpdateRequest:
    """Typed values for one ``column update`` invocation."""

    table: str
    name: str
    expression: str | None = None
    data_type: str | None = None
    source_column: str | None = None
    format_string: str | None = None
    display_folder: str | None = None
    summarize_by: str | None = None
    sort_by_column: str | None = None
    description: str | None = None
    is_hidden: bool | None = None
    clear: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ColumnDeleteRequest:
    """Typed values for one ``column delete`` invocation."""

    table: str
    name: str


def validate_column_names(table_name: str, column_name: str) -> None:
    """Reject empty table or column names as a usage error."""
    if table_name == "" or column_name == "":
        raise PdikitError(
            code="cli.usage.invalid-value",
            message="Table and column names must not be empty.",
            hint="Provide non-empty values for --table and --name.",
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


def _validate_reference(value: str | None, flag: str) -> None:
    if value is None:
        return
    if render_reference_name(value) is None:
        raise PdikitError(
            code="cli.usage.invalid-value",
            message=f"Invalid reference '{value}' for --{flag}.",
            hint="Use a column name or Table.Column with valid segments.",
        )


def normalize_column_add_request(request: ColumnAddRequest) -> ColumnAddRequest:
    """Validate and canonicalize a ``column add`` request at the usage boundary."""
    validate_column_names(request.table, request.name)
    if request.expression is not None:
        if request.data_type is not None or request.source_column is not None:
            raise PdikitError(
                code="cli.usage.conflicting-options",
                message="Calculated columns cannot set --data-type or --source-column.",
                hint="Provide either calculated expression options or data column options.",
            )
    elif request.data_type is None:
        raise PdikitError(
            code="cli.usage.missing-option",
            message="Missing required data column option '--data-type'.",
            hint="Provide --data-type for a data column or --expression for a calculated column.",
        )
    _validate_reference(request.source_column, "source-column")
    _validate_reference(request.sort_by_column, "sort-by-column")
    return replace(
        request,
        data_type=_canonical_enum("datatype", request.data_type, "data-type"),
        summarize_by=_canonical_enum("summarizeby", request.summarize_by, "summarize-by"),
    )


def normalize_clear_fields(clear_fields: tuple[str, ...]) -> tuple[str, ...]:
    """Validate and deduplicate repeatable column ``--clear`` field names."""
    return _normalize_clear_fields(clear_fields, CLEARABLE_COLUMN_FIELDS)


def normalize_column_update_request(request: ColumnUpdateRequest) -> ColumnUpdateRequest:
    """Validate and canonicalize a ``column update`` request."""
    validate_column_names(request.table, request.name)
    clear_fields = normalize_clear_fields(request.clear)
    conflicts = _clear_conflicts(request, clear_fields)
    if conflicts:
        joined = ", ".join(conflicts)
        raise PdikitError(
            code="cli.usage.conflicting-options",
            message=f"Cannot clear and set the same field: {joined}.",
            hint="Use either the setting flag or --clear for each field, not both.",
        )
    _validate_reference(request.source_column, "source-column")
    _validate_reference(request.sort_by_column, "sort-by-column")
    return replace(
        request,
        data_type=_canonical_enum("datatype", request.data_type, "data-type"),
        summarize_by=_canonical_enum("summarizeby", request.summarize_by, "summarize-by"),
        clear=clear_fields,
    )


def _clear_conflicts(request: ColumnUpdateRequest, clear_fields: tuple[str, ...]) -> list[str]:
    clear = frozenset(clear_fields)
    checks = (
        ("expression", request.expression),
        ("data-type", request.data_type),
        ("source-column", request.source_column),
        ("format-string", request.format_string),
        ("display-folder", request.display_folder),
        ("description", request.description),
        ("summarize-by", request.summarize_by),
        ("sort-by-column", request.sort_by_column),
        ("is-hidden", request.is_hidden),
    )
    return [field for field, value in checks if field in clear and value is not None]


def validate_column_update_request(request: ColumnUpdateRequest) -> tuple[str, ...]:
    """Validate an update request and return its deduplicated clear fields."""
    return normalize_column_update_request(request).clear


def _column_count(node: TmdlNode) -> int:
    return sum(
        1
        for child in node.children
        if child.kind is NodeKind.DECLARATION and (child.keyword or "").casefold() == "column"
    )


def _optional_equal_ci(left: str | None, right: str | None) -> bool:
    if left is None or right is None:
        return left is right
    return left.casefold() == right.casefold()


def _parse_reference(
    raw: str | None,
    table_name: ObjectName,
) -> QualifiedName | None:
    if raw is None:
        return None
    return parse_qualified_name(raw, default_table=table_name)


def _same_column(
    existing: Column,
    *,
    request: ColumnAddRequest,
    expression: str | None,
    description: str | None,
    table_name: ObjectName,
) -> bool:
    existing_expression = existing.expression.value if existing.expression is not None else None
    requested_data_type = request.data_type if expression is None else None
    requested_source = (
        _parse_reference(request.source_column, table_name) if expression is None else None
    )
    requested_sort = _parse_reference(request.sort_by_column, table_name)
    return (
        existing_expression == expression
        and _optional_equal_ci(existing.data_type, requested_data_type)
        and existing.source_column == requested_source
        and existing.format_string == request.format_string
        and existing.display_folder == request.display_folder
        and _optional_equal_ci(existing.summarize_by, request.summarize_by)
        and existing.sort_by_column == requested_sort
        and existing.is_hidden == request.is_hidden
        and existing.description == description
    )


def _normalized_expression(expression: str | None) -> str | None:
    if expression is None:
        return None
    normalized = normalize_expression_text(expression)
    if is_effectively_empty_dax(normalized):
        raise PlanRefusedError(
            code="validation.failed",
            message="Validation failed with 1 error.",
            hint="Provide a non-empty DAX expression.",
            diagnostics=(expression_empty_diagnostic(),),
        )
    return normalized


def add_column_plan(
    loaded: LoadedModel,
    baseline_errors: tuple[Diagnostic, ...],
    request: ColumnAddRequest,
) -> ChangePlan:
    """Build a validated in-memory plan for adding one column to its primary site."""
    normalized = normalize_column_add_request(request)
    table = loaded.snapshot.table(ObjectName(normalized.table))
    if table is None:
        raise PlanRefusedError(
            code="table.not-found",
            message=f"Table '{normalized.table}' was not found.",
            hint="Pass --table with an existing table name.",
        )
    table_name = table.name
    expression = _normalized_expression(normalized.expression)
    description = (
        normalize_newlines(normalized.description) if normalized.description is not None else None
    )
    site = primary_table_site(loaded, table_name, baseline_errors)
    existing = table.column(ObjectName(normalized.name))
    if existing is not None and _same_column(
        existing,
        request=normalized,
        expression=expression,
        description=description,
        table_name=table_name,
    ):
        return ChangePlan()
    document = site.document
    _, header_line = line_for_offset(document, site.node.span.end)
    declaration_indent = header_line.indent + indent_unit(document)
    block_lines = render_column_lines(
        name=normalized.name,
        expression=expression,
        data_type=normalized.data_type,
        source_column=normalized.source_column,
        format_string=normalized.format_string,
        display_folder=normalized.display_folder,
        summarize_by=normalized.summarize_by,
        sort_by_column=normalized.sort_by_column,
        description=description,
        is_hidden=normalized.is_hidden,
        declaration_indent=declaration_indent,
        indent_unit=indent_unit(document),
    )
    new_text = insert_child_lines(document, site.node, block_lines)
    before_count = _column_count(site.node)
    after_count = before_count + 1
    before_noun = "column" if before_count == 1 else "columns"
    after_noun = "column" if after_count == 1 else "columns"
    document_path = document.document_id.value
    file_change = FileChange(
        document_id=document.document_id,
        path=loaded.location.definition_dir / document_path,
        original_hash=sha256(document.to_bytes()).hexdigest(),
        new_text=new_text,
        summary=f"Insert column '{normalized.name}'",
        has_bom=document.has_bom,
    )
    planned = PlannedChange(
        operation=f"add column '{normalized.name}' to table '{table_name.value}'",
        target=PlanTarget(kind="column", name=ObjectName(normalized.name), table=table_name),
        files=(file_change,),
        before=f"{before_count} {before_noun} in {document_path}",
        after=f"{after_count} {after_noun} in {document_path}",
    )
    return ChangePlan(changes=(planned,))


def _column_sites(sites: tuple[TableSite, ...], column_name: ObjectName) -> tuple[TableSite, ...]:
    return tuple(
        TableSite(document=site.document, node=child)
        for site in sites
        for child in site.node.children
        if child.kind is NodeKind.DECLARATION
        and (child.keyword or "").casefold() == "column"
        and child.name is not None
        and child.name == column_name
    )


def _require_column_site(
    table_name: ObjectName,
    column_name: ObjectName,
    sites: tuple[TableSite, ...],
) -> TableSite:
    matches = _column_sites(sites, column_name)
    if not matches:
        raise PlanRefusedError(
            code="column.not-found",
            message=f"Column '{column_name.value}' was not found in table '{table_name.value}'.",
            hint="Pass --name with an existing column name in the target table.",
        )
    if len(matches) > 1:
        raise PlanRefusedError(
            code="validation.failed",
            message=(
                f"Column '{column_name.value}' has {len(matches)} declarations and cannot be "
                "resolved to one span."
            ),
            hint="Remove the duplicate column declaration and retry the mutation.",
        )
    return matches[0]


def _resolve_column_target(
    loaded: LoadedModel,
    baseline_errors: tuple[Diagnostic, ...],
    *,
    table_name: str,
    column_name: str,
) -> tuple[Table, ObjectName, Column, TableSite]:
    table = loaded.snapshot.table(ObjectName(table_name))
    if table is None:
        raise PlanRefusedError(
            code="table.not-found",
            message=f"Table '{table_name}' was not found.",
            hint="Pass --table with an existing table name.",
        )
    requested_column = ObjectName(column_name)
    sites = table_sites(loaded, table.name)
    if not sites:
        raise PlanRefusedError(
            code="table.not-found",
            message=f"Table '{table_name}' was not found.",
            hint="Pass --table with an existing table name.",
        )
    ambiguity = declaration_ambiguity_errors(
        _column_sites(sites, requested_column),
        baseline_errors,
    )
    if ambiguity:
        raise PlanRefusedError(
            code="validation.failed",
            message=f"Validation failed with {len(ambiguity)} error(s).",
            hint="Fix the ambiguous declaration or property and retry the mutation.",
            diagnostics=ambiguity,
        )
    site = _require_column_site(table.name, requested_column, sites)
    resolved_name = site.node.name or requested_column
    column = table.column(resolved_name)
    if column is None:
        raise PlanRefusedError(
            code="column.not-found",
            message=f"Column '{resolved_name.value}' was not found in table '{table.name.value}'.",
            hint="Pass --name with an existing column name in the target table.",
        )
    return table, resolved_name, column, site


def _validate_resulting_form(
    column: Column,
    node: TmdlNode,
    request: ColumnUpdateRequest,
    clear: frozenset[str],
    expression: str | None,
) -> None:
    if "expression" in clear:
        resulting_expression = None
    elif expression is not None:
        resulting_expression = expression
    else:
        resulting_expression = node.expression.value if node.expression is not None else None
    if "data-type" in clear:
        resulting_data_type = None
    elif request.data_type is not None:
        resulting_data_type = request.data_type
    else:
        resulting_data_type = column.data_type
    if "source-column" in clear:
        resulting_source = None
    elif request.source_column is not None:
        resulting_source = request.source_column
    else:
        resulting_source = column.source_column
    if resulting_expression is not None:
        if resulting_data_type is not None or resulting_source is not None:
            raise PlanRefusedError(
                code="column.invalid-form",
                message="A calculated column cannot keep dataType or sourceColumn.",
                hint="Clear --data-type and --source-column when setting an expression.",
            )
        return
    if resulting_data_type is None or resulting_data_type.strip() == "":
        raise PlanRefusedError(
            code="column.invalid-form",
            message="A data column requires dataType.",
            hint="Set --data-type when clearing a calculated expression.",
        )


def update_column_plan(
    loaded: LoadedModel,
    baseline_errors: tuple[Diagnostic, ...],
    request: ColumnUpdateRequest,
) -> ChangePlan:
    """Build a validated in-memory plan for partially updating one column."""
    normalized = normalize_column_update_request(request)
    clear = frozenset(normalized.clear)
    table, column_name, column, site = _resolve_column_target(
        loaded,
        baseline_errors,
        table_name=normalized.table,
        column_name=normalized.name,
    )
    document = site.document
    node = site.node
    normalized_expression = _normalized_expression(normalized.expression)
    _validate_resulting_form(column, node, normalized, clear, normalized_expression)
    header_index = header_line_index(document, node)
    header_line = document.lines[header_index]
    expression_end_index = expression_end_line_index(document, node, header_index)
    unit = indent_unit(document)
    edits = DeclarationEdits(
        document=document,
        node=node,
        header_index=header_index,
        expression_end_index=expression_end_index,
        declaration_indent=header_line.indent,
        property_indent=header_line.indent + unit,
        unit=unit,
        property_order=_PROPERTY_ORDER,
    )
    edits.update_expression(
        normalized_expression,
        field_mode(clear, "expression", normalized_expression),
    )
    normalized_description = (
        normalize_newlines(normalized.description) if normalized.description is not None else None
    )
    edits.update_description(
        normalized_description,
        field_mode(clear, "description", normalized_description),
    )
    edits.update_enum_property(
        "dataType",
        normalized.data_type,
        field_mode(clear, "data-type", normalized.data_type),
    )
    edits.update_reference_property(
        "sourceColumn",
        normalized.source_column,
        table.name,
        field_mode(clear, "source-column", normalized.source_column),
    )
    edits.update_text_property(
        "formatString",
        normalized.format_string,
        field_mode(clear, "format-string", normalized.format_string),
    )
    edits.update_text_property(
        "displayFolder",
        normalized.display_folder,
        field_mode(clear, "display-folder", normalized.display_folder),
    )
    edits.update_enum_property(
        "summarizeBy",
        normalized.summarize_by,
        field_mode(clear, "summarize-by", normalized.summarize_by),
    )
    edits.update_reference_property(
        "sortByColumn",
        normalized.sort_by_column,
        table.name,
        field_mode(clear, "sort-by-column", normalized.sort_by_column),
    )
    edits.update_hidden(
        desired=normalized.is_hidden,
        mode=field_mode(clear, "is-hidden", normalized.is_hidden),
    )
    edits.finish()
    if not edits.replacements and not edits.insertions:
        return ChangePlan()
    new_text = apply_line_edits(
        document,
        replacements=tuple(edits.replacements),
        insertions=tuple(edits.insertions),
    )
    if new_text == document.text:
        return ChangePlan()
    document_path = document.document_id.value
    file_change = FileChange(
        document_id=document.document_id,
        path=loaded.location.definition_dir / document_path,
        original_hash=sha256(document.to_bytes()).hexdigest(),
        new_text=new_text,
        summary=f"Update column '{column_name.value}'",
        has_bom=document.has_bom,
    )
    count = len(table.columns)
    noun = "column" if count == 1 else "columns"
    planned = PlannedChange(
        operation=f"update column '{column_name.value}' in table '{table.name.value}'",
        target=PlanTarget(kind="column", name=column_name, table=table.name),
        files=(file_change,),
        before=f"{count} {noun} in {document_path}",
        after=f"{count} {noun} in {document_path}",
    )
    return ChangePlan(changes=(planned,))


def _column_dependent_reasons(
    loaded: LoadedModel,
    table_name: ObjectName,
    column_name: ObjectName,
) -> tuple[str, ...]:
    reasons: list[str] = []
    for relationship in loaded.snapshot.relationships:
        endpoints = (relationship.from_column, relationship.to_column)
        if any(
            endpoint.table == table_name and endpoint.name == column_name for endpoint in endpoints
        ):
            reasons.append(f"relationship '{relationship.identifier.value}'")
    for table in loaded.snapshot.tables:
        for column in table.columns:
            target = column.sort_by_column
            if target is not None and target.table == table_name and target.name == column_name:
                reasons.append(f"sortByColumn on '{table.name.value}.{column.name.value}'")
    return tuple(reasons)


def delete_column_plan(
    loaded: LoadedModel,
    baseline_errors: tuple[Diagnostic, ...],
    request: ColumnDeleteRequest,
) -> ChangePlan:
    """Build a validated in-memory plan for deleting one column declaration."""
    validate_column_names(request.table, request.name)
    table, column_name, _column, site = _resolve_column_target(
        loaded,
        baseline_errors,
        table_name=request.table,
        column_name=request.name,
    )
    dependents = _column_dependent_reasons(loaded, table.name, column_name)
    if dependents:
        joined = ", ".join(dependents)
        raise PlanRefusedError(
            code="column.in-use",
            message=f"Column '{table.name.value}.{column_name.value}' is in use by {joined}.",
            hint="Remove or update the dependent relationship or sortByColumn before deleting it.",
        )
    document = site.document
    node = site.node
    new_text = remove_declaration_text(document, node)
    if new_text == document.text:
        return ChangePlan()
    document_path = document.document_id.value
    file_change = FileChange(
        document_id=document.document_id,
        path=loaded.location.definition_dir / document_path,
        original_hash=sha256(document.to_bytes()).hexdigest(),
        new_text=new_text,
        summary=f"Delete column '{column_name.value}'",
        has_bom=document.has_bom,
    )
    before_count = len(table.columns)
    after_count = max(before_count - 1, 0)
    before_noun = "column" if before_count == 1 else "columns"
    after_noun = "column" if after_count == 1 else "columns"
    planned = PlannedChange(
        operation=f"delete column '{column_name.value}' from table '{table.name.value}'",
        target=PlanTarget(kind="column", name=column_name, table=table.name),
        files=(file_change,),
        before=f"{before_count} {before_noun} in {document_path}",
        after=f"{after_count} {after_noun} in {document_path}",
    )
    return ChangePlan(changes=(planned,))
