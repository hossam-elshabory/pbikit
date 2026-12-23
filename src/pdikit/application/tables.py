"""Table use cases: plan add, update, and guarded deletion with ref synchronization."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from typing import TYPE_CHECKING

from pdikit.application.measure_targets import (
    TableSite,
    indent_unit,
    primary_table_site,
    scope_ambiguity_errors,
    table_sites,
)
from pdikit.application.mutation import PlanRefusedError
from pdikit.application.ref_sync import apply_ref_add, apply_ref_remove, find_ref_nodes
from pdikit.application.tmdl_edit import (
    LineInsertion,
    LineReplacement,
    apply_line_edits,
    line_index_for_offset,
)
from pdikit.domain.change_plan import ChangePlan, FileChange, PlannedChange, PlanTarget
from pdikit.domain.dax import (
    DaxReferenceKind,
    build_model_index,
    build_source_map,
    iter_measure_analysis_targets,
)
from pdikit.domain.diagnostics import Diagnostic
from pdikit.domain.document import NodeKind
from pdikit.domain.documents import ROOT_FILE_NAMES
from pdikit.domain.filenames import is_safe_filename
from pdikit.domain.tmdl_render import normalize_newlines, render_description, render_table_lines
from pdikit.domain.values import DocumentId, ObjectName, Severity, SourceRef
from pdikit.errors import PdikitError
from pdikit.ports.dax_analyzer import DaxRequest

if TYPE_CHECKING:
    from pdikit.domain.dax import DaxReference
    from pdikit.domain.document import TmdlDocument, TmdlNode
    from pdikit.ports.dax_analyzer import DaxAnalyzer
    from pdikit.ports.model_store import LoadedModel

__all__ = [
    "CLEARABLE_TABLE_FIELDS",
    "TableAddRequest",
    "TableDeleteRequest",
    "TableUpdateRequest",
    "add_table_plan",
    "delete_table_plan",
    "normalize_clear_fields",
    "update_table_plan",
    "validate_table_update_request",
]

CLEARABLE_TABLE_FIELDS = ("description", "is-hidden")
_UNRESOLVED_HINT = "Repair the target declaration and retry the mutation."


@dataclass(frozen=True, slots=True)
class TableAddRequest:
    """Typed values for one ``table add`` invocation."""

    name: str
    description: str | None = None


@dataclass(frozen=True, slots=True)
class TableUpdateRequest:
    """Typed values for one ``table update`` invocation."""

    name: str
    description: str | None = None
    is_hidden: bool | None = None
    clear: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class TableDeleteRequest:
    """Typed values for one ``table delete`` invocation."""

    name: str


def _unresolved_span_error() -> PlanRefusedError:
    return PlanRefusedError(
        code="validation.failed",
        message="The target declaration span could not be resolved to one source line.",
        hint=_UNRESOLVED_HINT,
    )


def _diagnostic(
    diagnostic_id: str,
    message: str,
    hint: str,
    *,
    source: SourceRef | None = None,
    details: tuple[tuple[str, str], ...] = (),
) -> Diagnostic:
    return Diagnostic(
        id=diagnostic_id,
        severity=Severity.ERROR,
        message=message,
        hint=hint,
        source=source,
        details=details,
    )


def _validation_refusal(diagnostic: Diagnostic) -> PlanRefusedError:
    return PlanRefusedError(
        code="validation.failed",
        message="Validation failed with 1 error.",
        hint="Fix the error and retry the mutation.",
        diagnostics=(diagnostic,),
    )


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


def _child_line_range(document: TmdlDocument, child: TmdlNode) -> tuple[int, int]:
    start = line_index_for_offset(document, child.span.start)
    end = line_index_for_offset(document, child.full_span.end)
    if end < start:
        raise _unresolved_span_error()
    return start, end


def _description_lines_range(document: TmdlDocument, node: TmdlNode) -> tuple[int, int]:
    description = node.description
    if description is None:
        raise _unresolved_span_error()
    return (
        line_index_for_offset(document, description.span.start),
        line_index_for_offset(document, description.span.end),
    )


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


def _properties_insertion_anchor(
    document: TmdlDocument,
    node: TmdlNode,
    header_index: int,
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
        return header_index
    return line_index_for_offset(document, anchor_child.full_span.end)


def _model_document(loaded: LoadedModel) -> TmdlDocument:
    for document in loaded.documents:
        if document.document_id.value.casefold() == "model.tmdl":
            return document
    raise PlanRefusedError(
        code="model.missing-definition",
        message="The model definition is missing model.tmdl.",
        hint="Pass --model PATH with a model that contains model.tmdl.",
    )


def _file_change_for_document(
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


def _deletion_change(
    loaded: LoadedModel,
    document: TmdlDocument,
    *,
    summary: str,
) -> FileChange:
    document_path = document.document_id.value
    return FileChange(
        document_id=document.document_id,
        path=loaded.location.definition_dir / document_path,
        original_hash=sha256(document.to_bytes()).hexdigest(),
        new_text="",
        summary=summary,
        has_bom=document.has_bom,
        is_deletion=True,
    )


def add_table_plan(
    loaded: LoadedModel,
    baseline_errors: tuple[Diagnostic, ...],
    request: TableAddRequest,
) -> ChangePlan:
    """Build a validated in-memory plan for creating one file-backed table."""
    del baseline_errors
    if request.name == "":
        raise PlanRefusedError(
            code="cli.usage.invalid-value",
            message="Table name must not be empty.",
            hint="Provide a non-empty value for --name.",
        )
    if not is_safe_filename(request.name):
        raise _validation_refusal(
            _diagnostic(
                "model.unsafe-filename",
                f"Table name '{request.name}' is not safe as a cross-platform filename.",
                (
                    "Choose a table name without path separators, reserved characters, "
                    "trailing dots or spaces, or Windows device names."
                ),
            )
        )
    existing = loaded.snapshot.table(ObjectName(request.name))
    if existing is not None:
        raise _validation_refusal(
            _diagnostic(
                "model.duplicate-declaration",
                f"Table '{existing.name.value}' already exists.",
                "Choose a different table name or update the existing table.",
                source=existing.source,
            )
        )
    relative = f"tables/{request.name}.tmdl"
    try:
        table_document_id = DocumentId(relative)
    except ValueError as exc:
        raise _validation_refusal(
            _diagnostic(
                "model.unsafe-filename",
                f"Table name '{request.name}' is not safe as a cross-platform filename.",
                "Choose a table name that forms a safe model document path.",
            )
        ) from exc
    for document in loaded.documents:
        document_id = document.document_id.value
        if document_id.casefold() != relative.casefold():
            continue
        if document_id == relative:
            source = document.nodes[0].span if document.nodes else None
            raise _validation_refusal(
                _diagnostic(
                    "model.orphan-file",
                    f"Target document '{relative}' already exists.",
                    "Remove or rename the existing document before adding this table.",
                    source=source,
                    details=(("path", relative),),
                )
            )
        raise _validation_refusal(
            _diagnostic(
                "model.unsafe-filename",
                f"Target document '{relative}' collides case-insensitively with '{document_id}'.",
                (
                    "Choose a table name whose filename does not collide on case-insensitive "
                    "filesystems."
                ),
                source=document.nodes[0].span if document.nodes else None,
                details=(("collides_with", document_id),),
            )
        )
    description = (
        normalize_newlines(request.description) if request.description is not None else None
    )
    rendered_lines = render_table_lines(name=request.name, description=description)
    table_text = "\n".join(rendered_lines) + "\n"
    model_doc = _model_document(loaded)
    new_model_text = apply_ref_add(model_doc, kind="table", name=request.name)
    model_change = _file_change_for_document(
        loaded,
        model_doc,
        new_text=new_model_text,
        summary=f"Append ref table '{request.name}'",
    )
    table_change = FileChange(
        document_id=table_document_id,
        path=loaded.location.definition_dir / relative,
        original_hash=None,
        new_text=table_text,
        summary=f"Create table '{request.name}'",
        has_bom=False,
    )
    before_count = len(loaded.snapshot.tables)
    after_count = before_count + 1
    planned = PlannedChange(
        operation=f"add table '{request.name}'",
        target=PlanTarget(kind="table", name=ObjectName(request.name)),
        files=(model_change, table_change),
        before=f"{before_count} tables in {model_doc.document_id.value}",
        after=f"{after_count} tables in {model_doc.document_id.value}",
    )
    return ChangePlan(changes=(planned,))


def normalize_clear_fields(clear_fields: tuple[str, ...]) -> tuple[str, ...]:
    """Validate and deduplicate repeatable table ``--clear`` field names."""
    normalized: list[str] = []
    for raw in clear_fields:
        if raw not in CLEARABLE_TABLE_FIELDS:
            allowed = ", ".join(CLEARABLE_TABLE_FIELDS)
            raise PdikitError(
                code="cli.usage.invalid-value",
                message=f"Unknown --clear field '{raw}'.",
                hint=f"Use one of: {allowed}.",
            )
        if raw not in normalized:
            normalized.append(raw)
    return tuple(normalized)


def validate_table_update_request(request: TableUpdateRequest) -> tuple[str, ...]:
    """Validate table update names, clear fields, and clear/set conflicts."""
    if request.name == "":
        raise PdikitError(
            code="cli.usage.invalid-value",
            message="Table name must not be empty.",
            hint="Provide a non-empty value for --name.",
        )
    clear_fields = normalize_clear_fields(request.clear)
    conflicts: list[str] = []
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


def _resolve_table_target(
    loaded: LoadedModel,
    baseline_errors: tuple[Diagnostic, ...],
    *,
    table_name: str,
) -> tuple[ObjectName, TmdlDocument, TmdlNode]:
    table = loaded.snapshot.table(ObjectName(table_name))
    if table is None:
        raise PlanRefusedError(
            code="table.not-found",
            message=f"Table '{table_name}' was not found.",
            hint="Pass --name with an existing table name.",
        )
    site = primary_table_site(loaded, table.name, baseline_errors)
    return table.name, site.document, site.node


def _description_edits(  # noqa: PLR0913 - explicit edit inputs
    document: TmdlDocument,
    node: TmdlNode,
    header_index: int,
    declaration_indent: str,
    *,
    desired: str | None,
    clear: bool,
) -> tuple[list[LineReplacement], list[LineInsertion]]:
    replacements: list[LineReplacement] = []
    insertions: list[LineInsertion] = []
    existing = node.description.text if node.description is not None else None
    if desired is not None:
        if desired == existing:
            return replacements, insertions
        rendered = render_description(desired, declaration_indent)
        if node.description is not None:
            start, end = _description_lines_range(document, node)
            replacements.append(LineReplacement(start, end, rendered))
        else:
            insertions.append(LineInsertion(header_index, rendered))
        return replacements, insertions
    if clear and node.description is not None:
        start, end = _description_lines_range(document, node)
        replacements.append(LineReplacement(start, end, ()))
    return replacements, insertions


def _remove_child_lines(
    document: TmdlDocument,
    children: tuple[TmdlNode | None, ...],
) -> list[LineReplacement]:
    replacements: list[LineReplacement] = []
    for child in children:
        if child is None:
            continue
        start, end = _child_line_range(document, child)
        replacements.append(LineReplacement(start, end, ()))
    return replacements


def _hidden_edits(  # noqa: PLR0913 - explicit edit inputs
    document: TmdlDocument,
    node: TmdlNode,
    header_index: int,
    property_indent: str,
    *,
    desired: bool | None,
    clear: bool,
) -> tuple[list[LineReplacement], list[LineInsertion]]:
    prop = node.find_property("isHidden")
    flag = _find_flag(node, "isHidden")
    if desired is None:
        if clear:
            return _remove_child_lines(document, (prop, flag)), []
        return [], []
    current = _bool_property_value(prop) if prop is not None else flag is not None
    if desired == current:
        return [], []
    if not desired:
        return _remove_child_lines(document, (prop, flag)), []
    if prop is not None:
        start, end = _child_line_range(document, prop)
        line = document.lines[start]
        key_raw = prop.property_key_raw or "isHidden"
        return [LineReplacement(start, end, (f"{line.indent}{key_raw}",))], []
    anchor = _properties_insertion_anchor(document, node, header_index)
    return [], [LineInsertion(anchor + 1, (f"{property_indent}isHidden",))]


def update_table_plan(
    loaded: LoadedModel,
    baseline_errors: tuple[Diagnostic, ...],
    request: TableUpdateRequest,
) -> ChangePlan:
    """Build a validated in-memory plan for partially updating one table."""
    clear = frozenset(validate_table_update_request(request))
    table_name, document, node = _resolve_table_target(
        loaded,
        baseline_errors,
        table_name=request.name,
    )
    header_index = _header_line_index(document, node)
    header_line = document.lines[header_index]
    declaration_indent = header_line.indent
    property_indent = declaration_indent + indent_unit(document)
    desired_description = (
        normalize_newlines(request.description) if request.description is not None else None
    )
    description_replacements, description_insertions = _description_edits(
        document,
        node,
        header_index,
        declaration_indent,
        desired=desired_description,
        clear="description" in clear,
    )
    hidden_replacements, hidden_insertions = _hidden_edits(
        document,
        node,
        header_index,
        property_indent,
        desired=request.is_hidden,
        clear="is-hidden" in clear,
    )
    replacements = (*description_replacements, *hidden_replacements)
    insertions = (*description_insertions, *hidden_insertions)
    if not replacements and not insertions:
        return ChangePlan()
    new_text = apply_line_edits(
        document,
        replacements=replacements,
        insertions=insertions,
    )
    if new_text == document.text:
        return ChangePlan()
    document_path = document.document_id.value
    file_change = _file_change_for_document(
        loaded,
        document,
        new_text=new_text,
        summary=f"Update table '{table_name.value}'",
    )
    planned = PlannedChange(
        operation=f"update table '{table_name.value}'",
        target=PlanTarget(kind="table", name=table_name),
        files=(file_change,),
        before=f"1 table in {document_path}",
        after=f"1 table in {document_path}",
    )
    return ChangePlan(changes=(planned,))


def _reference_targets_table(reference: DaxReference, table_name: ObjectName) -> bool:
    if reference.table is not None and reference.table == table_name:
        return True
    return (
        reference.kind is DaxReferenceKind.TABLE
        and reference.name is not None
        and reference.name == table_name
    )


def _dax_dependencies(
    loaded: LoadedModel,
    analyzer: DaxAnalyzer,
    table_name: ObjectName,
) -> tuple[str, ...]:
    index = build_model_index(loaded.snapshot)
    reasons: list[str] = []
    for target in iter_measure_analysis_targets(loaded.snapshot):
        if target.current_table == table_name:
            continue
        analysis = analyzer.analyze(
            DaxRequest(
                expression=target.expression.value,
                index=index,
                current_table=target.current_table,
                source_map=build_source_map(target.document, target.expression),
            )
        )
        if any(_reference_targets_table(ref, table_name) for ref in analysis.references):
            reasons.append(
                f"measure in table '{target.current_table.value}' referencing '{table_name.value}'"
            )
    return tuple(reasons)


def _table_dependent_reasons(
    loaded: LoadedModel,
    analyzer: DaxAnalyzer,
    table_name: ObjectName,
) -> tuple[str, ...]:
    relationship_reasons = [
        f"relationship '{relationship.identifier.value}'"
        for relationship in loaded.snapshot.relationships
        if table_name in (relationship.from_column.table, relationship.to_column.table)
    ]
    sort_reasons = [
        f"sortByColumn on '{table.name.value}.{column.name.value}'"
        for table in loaded.snapshot.tables
        if table.name != table_name
        for column in table.columns
        if column.sort_by_column is not None and column.sort_by_column.table == table_name
    ]
    return (
        *relationship_reasons,
        *sort_reasons,
        *_dax_dependencies(loaded, analyzer, table_name),
    )


def _is_wholly_table_document(document: TmdlDocument, table_name: ObjectName) -> bool:
    if document.document_id.value.casefold() in ROOT_FILE_NAMES:
        return False
    declarations = document.top_level_declarations()
    if not declarations:
        return False
    return all(
        (node.keyword or "").casefold() == "table"
        and node.name is not None
        and node.name == table_name
        for node in declarations
    )


def _remove_table_declaration_text(document: TmdlDocument, node: TmdlNode) -> str:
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
    return apply_line_edits(
        document,
        replacements=(LineReplacement(start_line, end_line, ()),),
    )


def _resolve_delete_sites(
    loaded: LoadedModel,
    baseline_errors: tuple[Diagnostic, ...],
    request: TableDeleteRequest,
) -> tuple[ObjectName, tuple[TableSite, ...]]:
    if request.name == "":
        raise PlanRefusedError(
            code="cli.usage.invalid-value",
            message="Table name must not be empty.",
            hint="Provide a non-empty value for --name.",
        )
    table = loaded.snapshot.table(ObjectName(request.name))
    if table is None:
        raise PlanRefusedError(
            code="table.not-found",
            message=f"Table '{request.name}' was not found.",
            hint="Pass --name with an existing table name.",
        )
    sites = table_sites(loaded, table.name)
    if not sites:
        raise PlanRefusedError(
            code="table.not-found",
            message=f"Table '{request.name}' was not found.",
            hint="Pass --name with an existing table name.",
        )
    ambiguity = scope_ambiguity_errors(table.name, sites, baseline_errors)
    if ambiguity:
        raise PlanRefusedError(
            code="validation.failed",
            message=f"Validation failed with {len(ambiguity)} error(s).",
            hint="Fix the ambiguous declaration or property and retry the mutation.",
            diagnostics=ambiguity,
        )
    return table.name, sites


def _delete_file_changes(
    loaded: LoadedModel,
    table_name: ObjectName,
    sites: tuple[TableSite, ...],
    baseline_errors: tuple[Diagnostic, ...],
) -> tuple[list[FileChange], TmdlDocument]:
    model_doc = _model_document(loaded)
    ref_matches = find_ref_nodes(model_doc, kind="table", name=table_name.value)
    if len(ref_matches) > 1:
        duplicate_refs = tuple(
            diagnostic for diagnostic in baseline_errors if diagnostic.id == "model.duplicate-ref"
        )
        raise PlanRefusedError(
            code="validation.failed",
            message=f"Validation failed with {len(duplicate_refs)} error(s).",
            hint="Remove the duplicate ref line and retry the mutation.",
            diagnostics=duplicate_refs,
        )
    file_changes: list[FileChange] = []
    if len(ref_matches) == 1:
        new_model_text = apply_ref_remove(model_doc, ref_matches[0])
        if new_model_text != model_doc.text:
            file_changes.append(
                _file_change_for_document(
                    loaded,
                    model_doc,
                    new_text=new_model_text,
                    summary=f"Remove ref table '{table_name.value}'",
                )
            )
    seen_documents: set[str] = set()
    for site in sites:
        document_key = site.document.document_id.value.casefold()
        if document_key in seen_documents:
            continue
        seen_documents.add(document_key)
        if _is_wholly_table_document(site.document, table_name):
            file_changes.append(
                _deletion_change(
                    loaded,
                    site.document,
                    summary=f"Delete table '{table_name.value}'",
                )
            )
            continue
        new_text = _remove_table_declaration_text(site.document, site.node)
        if new_text == site.document.text:
            continue
        if (
            site.document.document_id.value.casefold() == model_doc.document_id.value.casefold()
            and (any(change.document_id == model_doc.document_id for change in file_changes))
        ):
            raise PlanRefusedError(
                code="validation.failed",
                message="The table declaration and its ref could not be combined safely.",
                hint="Move the table declaration to tables/<name>.tmdl and retry.",
            )
        file_changes.append(
            _file_change_for_document(
                loaded,
                site.document,
                new_text=new_text,
                summary=f"Remove table '{table_name.value}' declaration",
            )
        )
    return file_changes, model_doc


def delete_table_plan(
    loaded: LoadedModel,
    baseline_errors: tuple[Diagnostic, ...],
    request: TableDeleteRequest,
    analyzer: DaxAnalyzer,
) -> ChangePlan:
    """Build a validated in-memory plan for deleting one table and its ref."""
    table_name, sites = _resolve_delete_sites(loaded, baseline_errors, request)
    dependents = _table_dependent_reasons(loaded, analyzer, table_name)
    if dependents:
        joined = ", ".join(dependents)
        raise PlanRefusedError(
            code="table.in-use",
            message=f"Table '{table_name.value}' is in use by {joined}.",
            hint="Remove or update the dependent objects before deleting the table.",
        )
    file_changes, model_doc = _delete_file_changes(
        loaded,
        table_name,
        sites,
        baseline_errors,
    )
    if not file_changes:
        return ChangePlan()
    before_count = len(loaded.snapshot.tables)
    after_count = max(before_count - 1, 0)
    planned = PlannedChange(
        operation=f"delete table '{table_name.value}'",
        target=PlanTarget(kind="table", name=table_name),
        files=tuple(file_changes),
        before=f"{before_count} tables in {model_doc.document_id.value}",
        after=f"{after_count} tables in {model_doc.document_id.value}",
    )
    return ChangePlan(changes=(planned,))
