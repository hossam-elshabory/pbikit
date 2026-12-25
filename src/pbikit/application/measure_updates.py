"""Measure use cases: plan partial updates and deletion with exact-bytes edits."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from typing import TYPE_CHECKING

from pbikit.application.field_edits import DeclarationEdits, field_mode
from pbikit.application.field_edits import normalize_clear_fields as _normalize_clear_fields
from pbikit.application.measure_targets import (
    declaration_ambiguity_errors,
    expression_empty_diagnostic,
    find_measure_sites,
    indent_unit,
    require_measure_site,
    table_sites,
)
from pbikit.application.mutation import PlanRefusedError
from pbikit.application.tmdl_edit import apply_line_edits
from pbikit.application.tmdl_nodes import (
    expression_end_line_index,
    header_line_index,
    remove_declaration_text,
)
from pbikit.domain.change_plan import ChangePlan, FileChange, PlannedChange, PlanTarget
from pbikit.domain.dax import (
    DaxReferenceKind,
    build_model_index,
    build_source_map,
    is_effectively_empty_dax,
    iter_measure_analysis_targets,
)
from pbikit.domain.tmdl_render import normalize_expression_text, normalize_newlines
from pbikit.domain.values import ObjectName
from pbikit.errors import PbikitError
from pbikit.ports.dax_analyzer import DaxRequest

if TYPE_CHECKING:
    from pbikit.application.measure_targets import TableSite
    from pbikit.domain.dax import DaxReference
    from pbikit.domain.diagnostics import Diagnostic
    from pbikit.domain.snapshot import Snapshot, Table
    from pbikit.ports.dax_analyzer import DaxAnalyzer
    from pbikit.ports.model_store import LoadedModel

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
    force: bool = False


def normalize_clear_fields(clear_fields: tuple[str, ...]) -> tuple[str, ...]:
    """Validate and deduplicate repeatable ``--clear`` field names."""
    return _normalize_clear_fields(clear_fields, CLEARABLE_MEASURE_FIELDS)


def validate_measure_update_request(request: MeasureUpdateRequest) -> tuple[str, ...]:
    """Validate update names, clear fields, and clear/set conflicts as usage errors."""
    if request.table == "" or request.name == "":
        raise PbikitError(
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
        raise PbikitError(
            code="cli.usage.conflicting-options",
            message=f"Cannot clear and set the same field: {joined}.",
            hint="Use either the setting flag or --clear for each field, not both.",
        )
    return clear_fields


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
    ambiguity = declaration_ambiguity_errors(find_measure_sites(sites, name), baseline_errors)
    if ambiguity:
        raise PlanRefusedError(
            code="validation.failed",
            message=f"Validation failed with {len(ambiguity)} error(s).",
            hint="Fix the ambiguous declaration or property and retry the mutation.",
            diagnostics=ambiguity,
        )
    site = require_measure_site(table.name, name, sites)
    return _ResolvedTarget(table=table, measure_name=name, site=site)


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
    header_index = header_line_index(document, node)
    header_line = document.lines[header_index]
    unit = indent_unit(document)
    expression_end_index = expression_end_line_index(document, node, header_index)
    edits = DeclarationEdits(
        document=document,
        node=node,
        header_index=header_index,
        expression_end_index=expression_end_index,
        declaration_indent=header_line.indent,
        property_indent=header_line.indent + unit,
        unit=unit,
        property_order=("formatString", "displayFolder", "isHidden"),
    )
    edits.update_expression(
        normalized_expression,
        field_mode(clear, "expression", normalized_expression),
    )
    normalized_description = (
        normalize_newlines(request.description) if request.description is not None else None
    )
    edits.update_description(
        normalized_description,
        field_mode(clear, "description", normalized_description),
    )
    edits.update_text_property(
        "formatString",
        request.format_string,
        field_mode(clear, "format-string", request.format_string),
    )
    edits.update_text_property(
        "displayFolder",
        request.display_folder,
        field_mode(clear, "display-folder", request.display_folder),
    )
    edits.update_hidden(
        desired=request.is_hidden,
        mode=field_mode(clear, "is-hidden", request.is_hidden),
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


def _reference_targets_measure(
    snapshot: Snapshot,
    reference: DaxReference,
    target_measure: ObjectName,
    *,
    current_table: ObjectName,
) -> bool:
    member = reference.name
    if member is None or member != target_measure:
        return False
    if reference.kind is DaxReferenceKind.UNQUALIFIED_MEMBER:
        table = snapshot.table(current_table)
        return table is None or table.column(member) is None
    if reference.kind is DaxReferenceKind.QUALIFIED_MEMBER:
        if reference.table is None:
            return False
        table = snapshot.table(reference.table)
        return table is None or table.column(member) is None
    return False


def _measure_dependent_reasons(
    loaded: LoadedModel,
    analyzer: DaxAnalyzer,
    target_table: Table,
    target_measure: ObjectName,
) -> tuple[str, ...]:
    target = target_table.measure(target_measure)
    target_expression_id = id(target.expression) if target is not None else None
    index = build_model_index(loaded.snapshot)
    measure_names = {
        id(measure.expression): measure.name
        for table in loaded.snapshot.tables
        for measure in table.measures
        if measure.expression is not None
    }
    reasons: list[str] = []
    for analysis_target in iter_measure_analysis_targets(loaded.snapshot):
        if id(analysis_target.expression) == target_expression_id:
            continue
        analysis = analyzer.analyze(
            DaxRequest(
                expression=analysis_target.expression.value,
                index=index,
                current_table=analysis_target.current_table,
                source_map=build_source_map(
                    analysis_target.document,
                    analysis_target.expression,
                ),
            )
        )
        if any(
            _reference_targets_measure(
                loaded.snapshot,
                reference,
                target_measure,
                current_table=analysis_target.current_table,
            )
            for reference in analysis.references
        ):
            dependent = measure_names.get(id(analysis_target.expression))
            dependent_name = (
                dependent.value if dependent is not None else analysis_target.current_table.value
            )
            reasons.append(
                f"measure '{dependent_name}' in table '{analysis_target.current_table.value}'"
            )
    return tuple(reasons)


def delete_measure_plan(
    loaded: LoadedModel,
    baseline_errors: tuple[Diagnostic, ...],
    request: MeasureDeleteRequest,
    analyzer: DaxAnalyzer,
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
    dependents = _measure_dependent_reasons(
        loaded,
        analyzer,
        target.table,
        target.measure_name,
    )
    if dependents and not request.force:
        joined = ", ".join(dependents)
        raise PlanRefusedError(
            code="measure.in-use",
            message=f"Measure '{target.measure_name.value}' is in use by {joined}.",
            hint=(
                "Remove or update the dependent measures before deleting it, "
                "or re-run with --force after review."
            ),
        )
    document = target.site.document
    node = target.site.node
    new_text = remove_declaration_text(document, node)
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
