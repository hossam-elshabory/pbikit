"""Column use cases: plan calculated/data adds, partial updates, and guarded deletion."""

from __future__ import annotations

from dataclasses import dataclass, replace
from hashlib import sha256
from typing import TYPE_CHECKING

from pdikit.application.measure_targets import (
    TableSite,
    expression_empty_diagnostic,
    indent_unit,
    line_for_offset,
    primary_table_site,
    table_sites,
)
from pdikit.application.mutation import PlanRefusedError
from pdikit.application.tmdl_edit import (
    LineInsertion,
    LineReplacement,
    apply_line_edits,
)
from pdikit.application.tmdl_nodes import (
    bool_property_value,
    child_line_range,
    description_lines_range,
    equals_offset,
    expression_end_line_index,
    find_flag,
    header_line_index,
    insert_child_lines,
    properties_insertion_anchor,
    remove_declaration_text,
    unresolved_span_error,
)
from pdikit.domain.change_plan import ChangePlan, FileChange, PlannedChange, PlanTarget
from pdikit.domain.dax import is_effectively_empty_dax
from pdikit.domain.document import NodeKind
from pdikit.domain.tmdl_render import (
    expression_form_and_lines,
    normalize_expression_text,
    normalize_newlines,
    quote_text,
    render_column_lines,
    render_description,
    render_reference_name,
)
from pdikit.domain.tmdl_values import ENUM_VALUES, canonical_enum_value
from pdikit.domain.values import ExpressionForm, ObjectName, QualifiedName, parse_qualified_name
from pdikit.errors import PdikitError

if TYPE_CHECKING:
    from pdikit.domain.diagnostics import Diagnostic
    from pdikit.domain.document import TmdlDocument, TmdlNode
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

_AMBIGUITY_ERROR_IDS = frozenset(
    {
        "model.duplicate-declaration",
        "model.duplicate-child",
        "tmdl.duplicate-property",
    }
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
    if request.table == "" or request.name == "":
        raise PdikitError(
            code="cli.usage.invalid-value",
            message="Table and column names must not be empty.",
            hint="Provide non-empty values for --table and --name.",
        )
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
    normalized: list[str] = []
    for raw in clear_fields:
        if raw not in CLEARABLE_COLUMN_FIELDS:
            allowed = ", ".join(CLEARABLE_COLUMN_FIELDS)
            raise PdikitError(
                code="cli.usage.invalid-value",
                message=f"Unknown --clear field '{raw}'.",
                hint=f"Use one of: {allowed}.",
            )
        if raw not in normalized:
            normalized.append(raw)
    return tuple(normalized)


def normalize_column_update_request(
    request: ColumnUpdateRequest,
) -> tuple[ColumnUpdateRequest, tuple[str, ...]]:
    """Validate and canonicalize a ``column update`` request and clear list."""
    if request.table == "" or request.name == "":
        raise PdikitError(
            code="cli.usage.invalid-value",
            message="Table and column names must not be empty.",
            hint="Provide non-empty values for --table and --name.",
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
    _validate_reference(request.source_column, "source-column")
    _validate_reference(request.sort_by_column, "sort-by-column")
    normalized = replace(
        request,
        data_type=_canonical_enum("datatype", request.data_type, "data-type"),
        summarize_by=_canonical_enum("summarizeby", request.summarize_by, "summarize-by"),
    )
    return normalized, clear_fields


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
    _, clear_fields = normalize_column_update_request(request)
    return clear_fields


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


def _column_ambiguity_errors(
    table_name: ObjectName,
    column_name: ObjectName,
    baseline_errors: tuple[Diagnostic, ...],
) -> tuple[Diagnostic, ...]:
    column_label = f"column '{column_name.key}'"
    table_label = f"table '{table_name.key}'"
    related: list[Diagnostic] = []
    for diagnostic in baseline_errors:
        if diagnostic.id not in _AMBIGUITY_ERROR_IDS:
            continue
        message = diagnostic.message.casefold()
        mentions_column = column_label in message
        mentions_table = diagnostic.id == "model.duplicate-declaration" and table_label in message
        if mentions_column or mentions_table:
            related.append(diagnostic)
    return tuple(related)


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
    ambiguity = _column_ambiguity_errors(table.name, requested_column, baseline_errors)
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


def _resulting_form(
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


def _rewrite_property_line(
    document: TmdlDocument,
    prop: TmdlNode,
    value_text: str,
) -> tuple[int, int, str]:
    start, end = child_line_range(document, prop)
    line = document.lines[start]
    token_start = line.start + len(line.indent)
    key_raw = prop.property_key_raw or prop.property_key or ""
    position = token_start + len(key_raw)
    while position < line.content_end and document.text[position] in " \t":
        position += 1
    if position < line.content_end and document.text[position] in ":=":
        prefix = document.text[line.start : position + 1]
    else:
        prefix = f"{line.indent}{key_raw}{prop.delimiter or ':'}"
    return start, end, f"{prefix} {value_text}"


class _ColumnUpdateEdits:
    """Accumulate line edits for one column declaration in original source coordinates."""

    __slots__ = (
        "declaration_indent",
        "document",
        "expression_end_index",
        "header_index",
        "insertions",
        "new_properties",
        "node",
        "property_indent",
        "replacements",
        "table_name",
        "unit",
    )

    def __init__(  # noqa: PLR0913, PLR0917 - explicit edit state
        self,
        document: TmdlDocument,
        node: TmdlNode,
        table_name: ObjectName,
        header_index: int,
        expression_end_index: int,
        declaration_indent: str,
        unit: str,
    ) -> None:
        self.document = document
        self.node = node
        self.table_name = table_name
        self.header_index = header_index
        self.expression_end_index = expression_end_index
        self.declaration_indent = declaration_indent
        self.property_indent = declaration_indent + unit
        self.unit = unit
        self.replacements: list[LineReplacement] = []
        self.insertions: list[LineInsertion] = []
        self.new_properties: dict[str, str] = {}

    def add_expression(self, desired_value: str | None, *, clear: bool) -> None:
        line = self.document.lines[self.header_index]
        equals_pos = equals_offset(self.document, self.node, self.header_index)
        if clear:
            if self.node.expression is None and equals_pos is None:
                return
            if equals_pos is None:
                raise unresolved_span_error()
            prefix = self.document.text[line.start : equals_pos].rstrip(" \t")
            self.replacements.append(
                LineReplacement(self.header_index, self.expression_end_index, (prefix,))
            )
            return
        if desired_value is None:
            return
        current = self.node.expression.value if self.node.expression is not None else None
        if current == desired_value:
            return
        if equals_pos is None:
            header_prefix = self.document.text[line.start : line.content_end].rstrip(" \t")
            prefix = f"{header_prefix} ="
        else:
            prefix = self.document.text[line.start : equals_pos + 1]
        form, body = expression_form_and_lines(
            desired_value,
            declaration_indent=line.indent,
            indent_unit=self.unit,
        )
        if form is ExpressionForm.INLINE:
            new_lines: tuple[str, ...] = (f"{prefix} {body[0]}",)
        elif form is ExpressionForm.INDENTED:
            new_lines = (prefix, *body)
        else:
            closing = f"{line.indent}{self.unit}```"
            new_lines = (f"{prefix} ```", *body, closing)
        self.replacements.append(
            LineReplacement(self.header_index, self.expression_end_index, new_lines)
        )

    def add_description(self, desired: str | None, *, clear: bool) -> None:
        existing = self.node.description.text if self.node.description is not None else None
        if desired is not None:
            if desired == existing:
                return
            rendered = render_description(desired, self.declaration_indent)
            if self.node.description is not None:
                start, end = description_lines_range(self.document, self.node)
                self.replacements.append(LineReplacement(start, end, rendered))
            else:
                self.insertions.append(LineInsertion(self.header_index, rendered))
            return
        if clear and self.node.description is not None:
            start, end = description_lines_range(self.document, self.node)
            self.replacements.append(LineReplacement(start, end, ()))

    def _remove_property(self, prop: TmdlNode) -> None:
        start, end = child_line_range(self.document, prop)
        self.replacements.append(LineReplacement(start, end, ()))

    def add_text_property(self, canonical_key: str, desired: str | None, *, clear: bool) -> None:
        prop = self.node.find_property(canonical_key)
        if desired is not None:
            quoted = quote_text(desired)
            if prop is None:
                self.new_properties[canonical_key] = (
                    f"{self.property_indent}{canonical_key}: {quoted}"
                )
            elif prop.value != desired:
                start, end, line = _rewrite_property_line(self.document, prop, quoted)
                self.replacements.append(LineReplacement(start, end, (line,)))
            return
        if clear and prop is not None:
            self._remove_property(prop)

    def add_enum_property(self, canonical_key: str, desired: str | None, *, clear: bool) -> None:
        prop = self.node.find_property(canonical_key)
        if desired is not None:
            if prop is None:
                self.new_properties[canonical_key] = (
                    f"{self.property_indent}{canonical_key}: {desired}"
                )
            elif prop.value != desired:
                start, end, line = _rewrite_property_line(self.document, prop, desired)
                self.replacements.append(LineReplacement(start, end, (line,)))
            return
        if clear and prop is not None:
            self._remove_property(prop)

    def add_reference_property(
        self,
        canonical_key: str,
        desired_raw: str | None,
        *,
        clear: bool,
    ) -> None:
        prop = self.node.find_property(canonical_key)
        if desired_raw is not None:
            rendered = render_reference_name(desired_raw)
            if rendered is None:
                raise unresolved_span_error()
            desired_parsed = parse_qualified_name(desired_raw, default_table=self.table_name)
            if prop is None:
                self.new_properties[canonical_key] = (
                    f"{self.property_indent}{canonical_key}: {rendered}"
                )
            else:
                existing_parsed = parse_qualified_name(
                    prop.value or "",
                    default_table=self.table_name,
                )
                if existing_parsed != desired_parsed:
                    start, end, line = _rewrite_property_line(self.document, prop, rendered)
                    self.replacements.append(LineReplacement(start, end, (line,)))
            return
        if clear and prop is not None:
            self._remove_property(prop)

    def add_hidden(self, *, desired: bool | None, clear: bool) -> None:
        prop = self.node.find_property("isHidden")
        flag = find_flag(self.node, "isHidden")
        if desired is None:
            if clear:
                self._remove_hidden(prop, flag)
            return
        current = bool_property_value(prop) if prop is not None else flag is not None
        if desired == current:
            return
        if desired:
            if prop is not None:
                start, end = child_line_range(self.document, prop)
                line = self.document.lines[start]
                key_raw = prop.property_key_raw or "isHidden"
                self.replacements.append(LineReplacement(start, end, (f"{line.indent}{key_raw}",)))
            else:
                self.new_properties["isHidden"] = f"{self.property_indent}isHidden"
            return
        self._remove_hidden(prop, flag)

    def _remove_hidden(self, prop: TmdlNode | None, flag: TmdlNode | None) -> None:
        for child in (prop, flag):
            if child is not None:
                self._remove_property(child)

    def finish(self) -> None:
        if not self.new_properties:
            return
        ordered = tuple(
            self.new_properties[key] for key in _PROPERTY_ORDER if key in self.new_properties
        )
        anchor = properties_insertion_anchor(
            self.document,
            self.node,
            self.expression_end_index,
        )
        self.insertions.append(LineInsertion(anchor + 1, ordered))


def update_column_plan(
    loaded: LoadedModel,
    baseline_errors: tuple[Diagnostic, ...],
    request: ColumnUpdateRequest,
) -> ChangePlan:
    """Build a validated in-memory plan for partially updating one column."""
    normalized, clear_fields = normalize_column_update_request(request)
    clear = frozenset(clear_fields)
    table, column_name, column, site = _resolve_column_target(
        loaded,
        baseline_errors,
        table_name=normalized.table,
        column_name=normalized.name,
    )
    document = site.document
    node = site.node
    normalized_expression = _normalized_expression(normalized.expression)
    _resulting_form(column, node, normalized, clear, normalized_expression)
    header_index = header_line_index(document, node)
    header_line = document.lines[header_index]
    expression_end_index = expression_end_line_index(document, node, header_index)
    edits = _ColumnUpdateEdits(
        document,
        node,
        table.name,
        header_index,
        expression_end_index,
        header_line.indent,
        indent_unit(document),
    )
    edits.add_expression(normalized_expression, clear="expression" in clear)
    normalized_description = (
        normalize_newlines(normalized.description) if normalized.description is not None else None
    )
    edits.add_description(normalized_description, clear="description" in clear)
    edits.add_enum_property("dataType", normalized.data_type, clear="data-type" in clear)
    edits.add_reference_property(
        "sourceColumn",
        normalized.source_column,
        clear="source-column" in clear,
    )
    edits.add_text_property(
        "formatString", normalized.format_string, clear="format-string" in clear
    )
    edits.add_text_property(
        "displayFolder", normalized.display_folder, clear="display-folder" in clear
    )
    edits.add_enum_property("summarizeBy", normalized.summarize_by, clear="summarize-by" in clear)
    edits.add_reference_property(
        "sortByColumn",
        normalized.sort_by_column,
        clear="sort-by-column" in clear,
    )
    edits.add_hidden(desired=normalized.is_hidden, clear="is-hidden" in clear)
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
    if request.table == "" or request.name == "":
        raise PlanRefusedError(
            code="cli.usage.invalid-value",
            message="Table and column names must not be empty.",
            hint="Provide non-empty values for --table and --name.",
        )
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
