"""Measure use cases: plan partial updates and deletion with exact-bytes edits."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from typing import TYPE_CHECKING

from pdikit.application.measure_targets import (
    expression_empty_diagnostic,
    indent_unit,
    require_measure_site,
    table_sites,
)
from pdikit.application.mutation import PlanRefusedError
from pdikit.application.tmdl_edit import (
    LineInsertion,
    LineReplacement,
    apply_line_edits,
    line_index_for_offset,
)
from pdikit.domain.change_plan import ChangePlan, FileChange, PlannedChange, PlanTarget
from pdikit.domain.dax import is_effectively_empty_dax
from pdikit.domain.document import NodeKind
from pdikit.domain.tmdl_render import (
    expression_form_and_lines,
    normalize_expression_text,
    normalize_newlines,
    quote_text,
    render_description,
)
from pdikit.domain.values import ExpressionForm, ObjectName
from pdikit.errors import PdikitError

if TYPE_CHECKING:
    from pdikit.application.measure_targets import TableSite
    from pdikit.domain.diagnostics import Diagnostic
    from pdikit.domain.document import TmdlDocument, TmdlNode
    from pdikit.domain.snapshot import Table
    from pdikit.ports.model_store import LoadedModel

__all__ = [
    "CLEARABLE_MEASURE_FIELDS",
    "MeasureDeleteRequest",
    "MeasureUpdateRequest",
    "delete_measure_plan",
    "normalize_clear_fields",
    "update_measure_plan",
    "validate_measure_update_request",
]

CLEARABLE_MEASURE_FIELDS = (
    "expression",
    "format-string",
    "display-folder",
    "description",
    "is-hidden",
)

_AMBIGUITY_ERROR_IDS = frozenset(
    {
        "model.duplicate-declaration",
        "model.duplicate-child",
        "tmdl.duplicate-property",
    }
)


@dataclass(frozen=True, slots=True)
class MeasureUpdateRequest:
    """Typed values for one ``measure update`` invocation."""

    table: str
    name: str
    expression: str | None = None
    format_string: str | None = None
    display_folder: str | None = None
    description: str | None = None
    is_hidden: bool | None = None
    clear: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class MeasureDeleteRequest:
    """Typed values for one ``measure delete`` invocation."""

    table: str
    name: str


def normalize_clear_fields(clear_fields: tuple[str, ...]) -> tuple[str, ...]:
    """Validate and deduplicate repeatable ``--clear`` field names."""
    normalized: list[str] = []
    for raw in clear_fields:
        if raw not in CLEARABLE_MEASURE_FIELDS:
            allowed = ", ".join(CLEARABLE_MEASURE_FIELDS)
            raise PdikitError(
                code="cli.usage.invalid-value",
                message=f"Unknown --clear field '{raw}'.",
                hint=f"Use one of: {allowed}.",
            )
        if raw not in normalized:
            normalized.append(raw)
    return tuple(normalized)


def validate_measure_update_request(request: MeasureUpdateRequest) -> tuple[str, ...]:
    """Validate update names, clear fields, and clear/set conflicts as usage errors."""
    if request.table == "" or request.name == "":
        raise PdikitError(
            code="cli.usage.invalid-value",
            message="Table and measure names must not be empty.",
            hint="Provide non-empty values for --table and --name.",
        )
    clear_fields = normalize_clear_fields(request.clear)
    conflicts: list[str] = []
    if "expression" in clear_fields and request.expression is not None:
        conflicts.append("expression")
    if "format-string" in clear_fields and request.format_string is not None:
        conflicts.append("format-string")
    if "display-folder" in clear_fields and request.display_folder is not None:
        conflicts.append("display-folder")
    if "description" in clear_fields and request.description is not None:
        conflicts.append("description")
    if "is-hidden" in clear_fields and request.is_hidden is not None:
        conflicts.append("is-hidden")
    if conflicts:
        joined = ", ".join(conflicts)
        raise PdikitError(
            code="cli.usage.conflicting-options",
            message=f"Cannot clear and set the same field: {joined}.",
            hint="Use either the setting flag or --clear for each field, not both.",
        )
    return clear_fields


def _header_line_index(document: TmdlDocument, node: TmdlNode) -> int:
    if node.description is not None:
        description_end = line_index_for_offset(document, node.description.span.end)
        header_index = description_end + 1
        if header_index >= len(document.lines):
            raise _unresolved_span_error()
    else:
        header_index = line_index_for_offset(document, node.span.start)
    line = document.lines[header_index]
    raw_text = document.text[line.start + len(line.indent) : line.content_end]
    expected = node.raw_text or ""
    if raw_text != expected:
        raise _unresolved_span_error()
    return header_index


def _unresolved_span_error() -> PlanRefusedError:
    return PlanRefusedError(
        code="validation.failed",
        message="The target declaration span could not be resolved to one source line.",
        hint="Repair the target declaration and retry the mutation.",
    )


def _expression_end_line_index(
    document: TmdlDocument,
    node: TmdlNode,
    header_index: int,
) -> int:
    if node.expression is None:
        return header_index
    if node.expression.form is ExpressionForm.INLINE:
        return header_index
    return line_index_for_offset(document, node.expression.raw_span.end)


def _equals_offset(document: TmdlDocument, node: TmdlNode, header_index: int) -> int | None:
    line = document.lines[header_index]
    token_start = line.start + len(line.indent)
    header_text = document.text[token_start : line.content_end]
    position = len(node.keyword_raw or "measure")
    while position < len(header_text) and header_text[position] in " \t":
        position += 1
    name_raw = node.name_raw or (node.name.value if node.name is not None else "")
    position += len(name_raw)
    while position < len(header_text) and header_text[position] in " \t":
        position += 1
    if position < len(header_text) and header_text[position] == "=":
        return token_start + position
    return None


def _description_lines_range(document: TmdlDocument, node: TmdlNode) -> tuple[int, int]:
    description = node.description
    if description is None:
        raise _unresolved_span_error()
    return (
        line_index_for_offset(document, description.span.start),
        line_index_for_offset(document, description.span.end),
    )


def _child_line_range(document: TmdlDocument, child: TmdlNode) -> tuple[int, int]:
    start = line_index_for_offset(document, child.span.start)
    end = line_index_for_offset(document, child.full_span.end)
    if end < start:
        raise _unresolved_span_error()
    return start, end


def _find_flag(node: TmdlNode, key: str) -> TmdlNode | None:
    wanted = key.casefold()
    return next(
        (
            child
            for child in node.children
            if child.kind is NodeKind.FLAG
            and child.property_key is not None
            and child.property_key.casefold() == wanted
        ),
        None,
    )


def _bool_property_value(prop: TmdlNode) -> bool:
    raw = (prop.value or "").strip().casefold()
    if raw in {"true", "1", "yes"}:
        return True
    return raw not in {"false", "0", "no"}


def _property_update_line(
    document: TmdlDocument, prop: TmdlNode, value: str
) -> tuple[int, int, str]:
    start, end = _child_line_range(document, prop)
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
    return start, end, f"{prefix} {quote_text(value)}"


def _properties_insertion_anchor(
    document: TmdlDocument,
    node: TmdlNode,
    expression_end_index: int,
) -> int:
    anchor_child = next(
        (
            child
            for child in reversed(node.children)
            if child.kind in {NodeKind.PROPERTY, NodeKind.FLAG}
        ),
        None,
    )
    if anchor_child is None:
        return expression_end_index
    return line_index_for_offset(document, anchor_child.full_span.end)


@dataclass(slots=True)
class _UpdateEdits:
    document: TmdlDocument
    node: TmdlNode
    header_index: int
    expression_end_index: int
    declaration_indent: str
    property_indent: str
    unit: str
    replacements: list[LineReplacement]
    insertions: list[LineInsertion]
    new_properties: list[str]

    def add_expression(self, desired_value: str | None, *, clear: bool) -> None:
        line = self.document.lines[self.header_index]
        equals_offset = _equals_offset(self.document, self.node, self.header_index)
        if clear:
            if self.node.expression is None and equals_offset is None:
                return
            if equals_offset is None:
                raise _unresolved_span_error()
            prefix = self.document.text[line.start : equals_offset].rstrip(" \t")
            self.replacements.append(
                LineReplacement(self.header_index, self.expression_end_index, (prefix,))
            )
            return
        if desired_value is None:
            return
        current = self.node.expression.value if self.node.expression is not None else None
        if current == desired_value:
            return
        if equals_offset is None:
            header_prefix = self.document.text[line.start : line.content_end].rstrip(" \t")
            prefix = f"{header_prefix} ="
        else:
            prefix = self.document.text[line.start : equals_offset + 1]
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
                start, end = _description_lines_range(self.document, self.node)
                self.replacements.append(LineReplacement(start, end, rendered))
            else:
                self.insertions.append(LineInsertion(self.header_index, rendered))
            return
        if clear and self.node.description is not None:
            start, end = _description_lines_range(self.document, self.node)
            self.replacements.append(LineReplacement(start, end, ()))

    def add_text_property(
        self,
        canonical_key: str,
        desired: str | None,
        *,
        clear: bool,
    ) -> None:
        prop = self.node.find_property(canonical_key)
        if desired is not None:
            if prop is not None:
                if prop.value != desired:
                    start, end, new_line = _property_update_line(self.document, prop, desired)
                    self.replacements.append(LineReplacement(start, end, (new_line,)))
                return
            quoted = quote_text(desired)
            self.new_properties.append(f"{self.property_indent}{canonical_key}: {quoted}")
            return
        if clear and prop is not None:
            start, end = _child_line_range(self.document, prop)
            self.replacements.append(LineReplacement(start, end, ()))

    def add_hidden(self, *, desired: bool | None, clear: bool) -> None:
        prop = self.node.find_property("isHidden")
        flag = _find_flag(self.node, "isHidden")
        if desired is None:
            if clear:
                self._remove_hidden(prop, flag)
            return
        current = _bool_property_value(prop) if prop is not None else flag is not None
        if desired == current:
            return
        if desired:
            if prop is not None:
                start, end = _child_line_range(self.document, prop)
                line = self.document.lines[start]
                key_raw = prop.property_key_raw or "isHidden"
                self.replacements.append(LineReplacement(start, end, (f"{line.indent}{key_raw}",)))
            else:
                self.new_properties.append(f"{self.property_indent}isHidden")
            return
        self._remove_hidden(prop, flag)

    def _remove_hidden(self, prop: TmdlNode | None, flag: TmdlNode | None) -> None:
        for child in (prop, flag):
            if child is not None:
                start, end = _child_line_range(self.document, child)
                self.replacements.append(LineReplacement(start, end, ()))

    def finish(self) -> None:
        if not self.new_properties:
            return
        anchor = _properties_insertion_anchor(
            self.document,
            self.node,
            self.expression_end_index,
        )
        self.insertions.append(LineInsertion(anchor + 1, tuple(self.new_properties)))


@dataclass(frozen=True, slots=True)
class _ResolvedTarget:
    table: Table
    measure_name: ObjectName
    site: TableSite


def _resolve_measure_target(
    loaded: LoadedModel,
    baseline_errors: tuple[Diagnostic, ...],
    *,
    table_name: str,
    measure_name: str,
) -> _ResolvedTarget:
    table = loaded.snapshot.table(ObjectName(table_name))
    if table is None:
        raise PlanRefusedError(
            code="table.not-found",
            message=f"Table '{table_name}' was not found.",
            hint="Pass --table with an existing table name.",
        )
    name = ObjectName(measure_name)
    sites = table_sites(loaded, table.name)
    if not sites:
        raise PlanRefusedError(
            code="table.not-found",
            message=f"Table '{table_name}' was not found.",
            hint="Pass --table with an existing table name.",
        )
    ambiguity = _target_ambiguity_errors(table.name, name, baseline_errors)
    if ambiguity:
        raise PlanRefusedError(
            code="validation.failed",
            message=f"Validation failed with {len(ambiguity)} error(s).",
            hint="Fix the ambiguous declaration or property and retry the mutation.",
            diagnostics=ambiguity,
        )
    site = require_measure_site(table.name, name, sites)
    return _ResolvedTarget(table=table, measure_name=name, site=site)


def _target_ambiguity_errors(
    table_name: ObjectName,
    measure_name: ObjectName,
    baseline_errors: tuple[Diagnostic, ...],
) -> tuple[Diagnostic, ...]:
    measure_label = f"measure '{measure_name.key}'"
    table_label = f"table '{table_name.key}'"
    related: list[Diagnostic] = []
    for diagnostic in baseline_errors:
        if diagnostic.id not in _AMBIGUITY_ERROR_IDS:
            continue
        message = diagnostic.message.casefold()
        mentions_measure = measure_label in message
        mentions_table = diagnostic.id == "model.duplicate-declaration" and table_label in message
        if mentions_measure or mentions_table:
            related.append(diagnostic)
    return tuple(related)


def _normalize_update_expression(expression: str | None) -> str | None:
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


def update_measure_plan(
    loaded: LoadedModel,
    baseline_errors: tuple[Diagnostic, ...],
    request: MeasureUpdateRequest,
) -> ChangePlan:
    """Build a validated in-memory plan for partially updating one measure."""
    clear = frozenset(validate_measure_update_request(request))
    target = _resolve_measure_target(
        loaded,
        baseline_errors,
        table_name=request.table,
        measure_name=request.name,
    )
    document = target.site.document
    node = target.site.node
    normalized_expression = _normalize_update_expression(request.expression)
    header_index = _header_line_index(document, node)
    header_line = document.lines[header_index]
    unit = indent_unit(document)
    expression_end_index = _expression_end_line_index(document, node, header_index)
    edits = _UpdateEdits(
        document=document,
        node=node,
        header_index=header_index,
        expression_end_index=expression_end_index,
        declaration_indent=header_line.indent,
        property_indent=header_line.indent + unit,
        unit=unit,
        replacements=[],
        insertions=[],
        new_properties=[],
    )
    edits.add_expression(normalized_expression, clear="expression" in clear)
    normalized_description = (
        normalize_newlines(request.description) if request.description is not None else None
    )
    edits.add_description(normalized_description, clear="description" in clear)
    edits.add_text_property(
        "formatString",
        request.format_string,
        clear="format-string" in clear,
    )
    edits.add_text_property(
        "displayFolder",
        request.display_folder,
        clear="display-folder" in clear,
    )
    edits.add_hidden(desired=request.is_hidden, clear="is-hidden" in clear)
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
        summary=f"Update measure '{target.measure_name.value}'",
        has_bom=document.has_bom,
    )
    count = len(target.table.measures)
    noun = "measure" if count == 1 else "measures"
    planned = PlannedChange(
        operation=(
            f"update measure '{target.measure_name.value}' in table '{target.table.name.value}'"
        ),
        target=PlanTarget(
            kind="measure",
            name=target.measure_name,
            table=target.table.name,
        ),
        files=(file_change,),
        before=f"{count} {noun} in {document_path}",
        after=f"{count} {noun} in {document_path}",
    )
    return ChangePlan(changes=(planned,))


def delete_measure_plan(
    loaded: LoadedModel,
    baseline_errors: tuple[Diagnostic, ...],
    request: MeasureDeleteRequest,
) -> ChangePlan:
    """Build a validated in-memory plan for deleting one measure declaration."""
    if request.table == "" or request.name == "":
        raise PlanRefusedError(
            code="cli.usage.invalid-value",
            message="Table and measure names must not be empty.",
            hint="Provide non-empty values for --table and --name.",
        )
    target = _resolve_measure_target(
        loaded,
        baseline_errors,
        table_name=request.table,
        measure_name=request.name,
    )
    document = target.site.document
    node = target.site.node
    start_line = line_index_for_offset(document, node.span.start)
    end_line = line_index_for_offset(document, node.full_span.end)
    if end_line < start_line:
        raise _unresolved_span_error()
    previous_index = start_line - 1
    next_index = end_line + 1
    if (
        previous_index >= 0
        and next_index < len(document.lines)
        and document.lines[previous_index].is_blank
        and document.lines[next_index].is_blank
    ):
        end_line = next_index
    new_text = apply_line_edits(
        document,
        replacements=(LineReplacement(start_line, end_line, ()),),
    )
    if new_text == document.text:
        return ChangePlan()
    document_path = document.document_id.value
    file_change = FileChange(
        document_id=document.document_id,
        path=loaded.location.definition_dir / document_path,
        original_hash=sha256(document.to_bytes()).hexdigest(),
        new_text=new_text,
        summary=f"Delete measure '{target.measure_name.value}'",
        has_bom=document.has_bom,
    )
    before_count = len(target.table.measures)
    after_count = max(before_count - 1, 0)
    before_noun = "measure" if before_count == 1 else "measures"
    after_noun = "measure" if after_count == 1 else "measures"
    planned = PlannedChange(
        operation=(
            f"delete measure '{target.measure_name.value}' from table '{target.table.name.value}'"
        ),
        target=PlanTarget(
            kind="measure",
            name=target.measure_name,
            table=target.table.name,
        ),
        files=(file_change,),
        before=f"{before_count} {before_noun} in {document_path}",
        after=f"{after_count} {after_noun} in {document_path}",
    )
    return ChangePlan(changes=(planned,))
