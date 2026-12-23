"""Measure use cases: plan ``measure add`` and read ``measure list`` data."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from typing import TYPE_CHECKING

from pdikit.application.mutation import PlanRefusedError
from pdikit.domain.change_plan import ChangePlan, FileChange, PlannedChange, PlanTarget
from pdikit.domain.dax import is_effectively_empty_dax
from pdikit.domain.diagnostics import Diagnostic
from pdikit.domain.document import IndentStyle, NodeKind
from pdikit.domain.tmdl_render import (
    normalize_expression_text,
    normalize_newlines,
    render_measure_lines,
)
from pdikit.domain.values import ObjectName, Severity
from pdikit.errors import PdikitError

if TYPE_CHECKING:
    from pdikit.domain.document import TmdlDocument, TmdlLine, TmdlNode
    from pdikit.domain.snapshot import Measure
    from pdikit.ports.model_store import LoadedModel

__all__ = [
    "ListedMeasure",
    "MeasureAddRequest",
    "add_measure_plan",
    "list_measures",
]


@dataclass(frozen=True, slots=True)
class MeasureAddRequest:
    """Typed values for one ``measure add`` invocation."""

    table: str
    name: str
    expression: str
    format_string: str | None = None
    display_folder: str | None = None
    description: str | None = None
    is_hidden: bool = False


@dataclass(frozen=True, slots=True)
class ListedMeasure:
    """One measure row returned by ``measure list``."""

    table: ObjectName
    name: ObjectName
    expression: str | None


@dataclass(frozen=True, slots=True)
class _Site:
    document: TmdlDocument
    node: TmdlNode


def _line_for_offset(document: TmdlDocument, offset: int) -> tuple[int, TmdlLine]:
    for index, line in enumerate(document.lines):
        if line.start <= offset <= line.content_end:
            return index, line
    raise PlanRefusedError(
        code="validation.failed",
        message="The target declaration span could not be resolved to one source line.",
        hint="Repair the target declaration and retry the mutation.",
    )


def _indent_unit(document: TmdlDocument) -> str:
    if document.indent_style is IndentStyle.SPACES:
        return " " * max(document.indent_width, 1)
    return "\t"


def _table_sites(loaded: LoadedModel, table_name: ObjectName) -> tuple[_Site, ...]:
    return tuple(
        _Site(document=document, node=node)
        for document in loaded.documents
        for node in document.nodes
        if node.kind is NodeKind.DECLARATION
        and (node.keyword or "").casefold() == "table"
        and node.name is not None
        and node.name == table_name
    )


def _primary_site(
    loaded: LoadedModel,
    table_name: ObjectName,
    baseline_errors: tuple[Diagnostic, ...],
) -> _Site:
    sites = _table_sites(loaded, table_name)
    if not sites:
        raise PlanRefusedError(
            code="table.not-found",
            message=f"Table '{table_name.value}' was not found.",
            hint="Pass --table with an existing table name.",
        )
    ambiguity = _scope_ambiguity_errors(table_name, sites, baseline_errors)
    if ambiguity:
        raise PlanRefusedError(
            code="validation.failed",
            message=f"Validation failed with {len(ambiguity)} error(s).",
            hint="Fix the ambiguous declaration or property and retry the mutation.",
            diagnostics=ambiguity,
        )
    expected = f"tables/{table_name.value}.tmdl".casefold()
    dedicated = tuple(
        site for site in sites if site.document.document_id.value.casefold() == expected
    )
    pool = dedicated or sites
    if len(pool) > 1 and pool[0].document.document_id == pool[1].document.document_id:
        raise PlanRefusedError(
            code="validation.failed",
            message=f"Table '{table_name.value}' has more than one declaration in one document.",
            hint="Remove the duplicate declaration and retry the mutation.",
        )
    return pool[0]


_AMBIGUITY_ERROR_IDS = frozenset(
    {
        "model.duplicate-declaration",
        "model.duplicate-child",
        "tmdl.duplicate-property",
    }
)


def _scope_ambiguity_errors(
    table_name: ObjectName,
    sites: tuple[_Site, ...],
    baseline_errors: tuple[Diagnostic, ...],
) -> tuple[Diagnostic, ...]:
    spans = tuple(
        (site.document.document_id, site.node.full_span.start, site.node.full_span.end)
        for site in sites
    )
    folded_name = table_name.value.casefold()
    related: list[Diagnostic] = []
    for diagnostic in baseline_errors:
        if diagnostic.id not in _AMBIGUITY_ERROR_IDS:
            continue
        sources = (diagnostic.source, *diagnostic.related_sources)
        touches_scope = any(
            source is not None
            and any(
                source.document == document and start <= source.start < end
                for document, start, end in spans
            )
            for source in sources
        )
        mentions_table = (
            diagnostic.id == "model.duplicate-declaration"
            and f"table '{folded_name}'" in diagnostic.message.casefold()
        )
        if touches_scope or mentions_table:
            related.append(diagnostic)
    return tuple(related)


def _measure_count(node: TmdlNode) -> int:
    return sum(
        1
        for child in node.children
        if child.kind is NodeKind.DECLARATION and (child.keyword or "").casefold() == "measure"
    )


def _insert_child_lines(
    document: TmdlDocument,
    parent: TmdlNode,
    block_lines: tuple[str, ...],
) -> str:
    has_children = bool(parent.children)
    base_offset = parent.children[-1].full_span.end if has_children else parent.span.end
    _, base_line = _line_for_offset(document, base_offset)
    eol = document.eol_style
    block_text = eol.join(block_lines)
    if base_line.eol == "":
        offset = base_line.content_end
        prefix = eol + (eol if has_children else "")
        return document.text[:offset] + prefix + block_text + document.text[offset:]
    offset = base_line.end
    prefix = eol if has_children else ""
    suffix = eol
    return document.text[:offset] + prefix + block_text + suffix + document.text[offset:]


def _expression_empty_diagnostic() -> Diagnostic:
    return Diagnostic(
        id="dax.syntax.empty-expression",
        severity=Severity.ERROR,
        message="Expression is empty.",
        hint="Provide a non-empty DAX expression.",
    )


def _same_measure(
    existing: Measure,
    *,
    expression: str,
    request: MeasureAddRequest,
    description: str | None,
) -> bool:
    existing_expression = existing.expression.value if existing.expression is not None else None
    return (
        existing_expression == expression
        and existing.format_string == request.format_string
        and existing.display_folder == request.display_folder
        and existing.is_hidden == request.is_hidden
        and existing.description == description
    )


def add_measure_plan(
    loaded: LoadedModel,
    baseline_errors: tuple[Diagnostic, ...],
    request: MeasureAddRequest,
) -> ChangePlan:
    """Build a validated in-memory plan for adding one measure to its primary site."""
    if request.table == "" or request.name == "":
        raise PlanRefusedError(
            code="cli.usage.invalid-value",
            message="Table and measure names must not be empty.",
            hint="Provide non-empty values for --table and --name.",
        )
    requested_table = ObjectName(request.table)
    measure_name = ObjectName(request.name)
    table = loaded.snapshot.table(requested_table)
    if table is None:
        raise PlanRefusedError(
            code="table.not-found",
            message=f"Table '{request.table}' was not found.",
            hint="Pass --table with an existing table name.",
        )
    table_name = table.name
    expression = normalize_expression_text(request.expression)
    if is_effectively_empty_dax(expression):
        raise PlanRefusedError(
            code="validation.failed",
            message="Validation failed with 1 error.",
            hint="Provide a non-empty DAX expression.",
            diagnostics=(_expression_empty_diagnostic(),),
        )
    description = (
        normalize_newlines(request.description) if request.description is not None else None
    )
    site = _primary_site(loaded, table_name, baseline_errors)
    existing = table.measure(measure_name)
    if existing is not None and _same_measure(
        existing,
        expression=expression,
        request=request,
        description=description,
    ):
        return ChangePlan()
    document = site.document
    _, header_line = _line_for_offset(document, site.node.span.end)
    declaration_indent = header_line.indent + _indent_unit(document)
    block_lines = render_measure_lines(
        name=request.name,
        expression=expression,
        description=description,
        format_string=request.format_string,
        display_folder=request.display_folder,
        is_hidden=request.is_hidden,
        declaration_indent=declaration_indent,
        indent_unit=_indent_unit(document),
    )
    new_text = _insert_child_lines(document, site.node, block_lines)
    before_count = _measure_count(site.node)
    after_count = before_count + 1
    before_noun = "measure" if before_count == 1 else "measures"
    after_noun = "measure" if after_count == 1 else "measures"
    document_path = document.document_id.value
    file_change = FileChange(
        document_id=document.document_id,
        path=loaded.location.definition_dir / document_path,
        original_hash=sha256(document.to_bytes()).hexdigest(),
        new_text=new_text,
        summary=f"Insert measure '{request.name}'",
        has_bom=document.has_bom,
    )
    planned = PlannedChange(
        operation=f"add measure '{request.name}' to table '{table_name.value}'",
        target=PlanTarget(kind="measure", name=measure_name, table=table_name),
        files=(file_change,),
        before=f"{before_count} {before_noun} in {document_path}",
        after=f"{after_count} {after_noun} in {document_path}",
    )
    return ChangePlan(changes=(planned,))


def list_measures(
    loaded: LoadedModel,
    *,
    table_name: str | None = None,
) -> tuple[ListedMeasure, ...]:
    """Return all measures, optionally filtered to one table case-insensitively."""
    if table_name is None:
        tables = loaded.snapshot.tables
    else:
        if table_name == "":
            raise PlanRefusedError(
                code="cli.usage.invalid-value",
                message="The --table filter must not be empty.",
                hint="Omit --table to list all tables or provide a non-empty table name.",
            )
        table = loaded.snapshot.table(ObjectName(table_name))
        if table is None:
            raise PdikitError(
                code="table.not-found",
                message=f"Table '{table_name}' was not found.",
                hint="Pass --table with an existing table name.",
            )
        tables = (table,)
    return tuple(
        ListedMeasure(
            table=table.name,
            name=measure.name,
            expression=measure.expression.value if measure.expression is not None else None,
        )
        for table in tables
        for measure in table.measures
    )
