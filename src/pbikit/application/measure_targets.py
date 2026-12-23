"""Shared table and measure target resolution for measure mutations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from pbikit.application.mutation import PlanRefusedError
from pbikit.application.tmdl_edit import line_index_for_offset
from pbikit.domain.diagnostics import Diagnostic
from pbikit.domain.document import IndentStyle, NodeKind
from pbikit.domain.values import Severity

if TYPE_CHECKING:
    from pbikit.domain.document import TmdlDocument, TmdlLine, TmdlNode
    from pbikit.domain.values import ObjectName
    from pbikit.ports.model_store import LoadedModel

__all__ = [
    "TableSite",
    "declaration_ambiguity_errors",
    "expression_empty_diagnostic",
    "find_measure_sites",
    "indent_unit",
    "primary_table_site",
    "require_measure_site",
    "scope_ambiguity_errors",
    "table_sites",
]


@dataclass(frozen=True, slots=True)
class TableSite:
    """One table declaration node with its owning document."""

    document: TmdlDocument
    node: TmdlNode


_AMBIGUITY_ERROR_IDS = frozenset(
    {
        "model.duplicate-declaration",
        "model.duplicate-child",
        "tmdl.duplicate-property",
    }
)


def indent_unit(document: TmdlDocument) -> str:
    """Return the document's indentation unit for new content."""
    if document.indent_style is IndentStyle.SPACES:
        return " " * max(document.indent_width, 1)
    return "\t"


def line_for_offset(document: TmdlDocument, offset: int) -> tuple[int, TmdlLine]:
    """Return the line index and line containing one offset."""
    index = line_index_for_offset(document, offset)
    return index, document.lines[index]


def table_sites(loaded: LoadedModel, table_name: ObjectName) -> tuple[TableSite, ...]:
    """Return every table declaration matching ``table_name``."""
    return tuple(
        TableSite(document=document, node=node)
        for document in loaded.documents
        for node in document.nodes
        if node.kind is NodeKind.DECLARATION
        and (node.keyword or "").casefold() == "table"
        and node.name is not None
        and node.name == table_name
    )


def scope_ambiguity_errors(
    table_name: ObjectName,
    sites: tuple[TableSite, ...],
    baseline_errors: tuple[Diagnostic, ...],
) -> tuple[Diagnostic, ...]:
    """Return load/validation ambiguity diagnostics touching a table scope."""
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


def declaration_ambiguity_errors(
    sites: tuple[TableSite, ...],
    baseline_errors: tuple[Diagnostic, ...],
) -> tuple[Diagnostic, ...]:
    """Return ambiguity diagnostics touching a specific declaration scope."""
    spans = tuple(
        (site.document.document_id, site.node.full_span.start, site.node.full_span.end)
        for site in sites
    )
    related: list[Diagnostic] = []
    for diagnostic in baseline_errors:
        if diagnostic.id not in _AMBIGUITY_ERROR_IDS:
            continue
        sources = (diagnostic.source, *diagnostic.related_sources)
        if any(
            source is not None
            and any(
                source.document == document and start <= source.start < end
                for document, start, end in spans
            )
            for source in sources
        ):
            related.append(diagnostic)
    return tuple(related)


def primary_table_site(
    loaded: LoadedModel,
    table_name: ObjectName,
    baseline_errors: tuple[Diagnostic, ...],
) -> TableSite:
    """Resolve the primary site of one table or fail closed."""
    sites = table_sites(loaded, table_name)
    if not sites:
        raise PlanRefusedError(
            code="table.not-found",
            message=f"Table '{table_name.value}' was not found.",
            hint="Pass --table with an existing table name.",
        )
    ambiguity = scope_ambiguity_errors(table_name, sites, baseline_errors)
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


def find_measure_sites(
    sites: tuple[TableSite, ...],
    measure_name: ObjectName,
) -> tuple[TableSite, ...]:
    """Return every measure declaration matching ``measure_name`` in a table scope."""
    return tuple(
        TableSite(document=site.document, node=child)
        for site in sites
        for child in site.node.children
        if child.kind is NodeKind.DECLARATION
        and (child.keyword or "").casefold() == "measure"
        and child.name is not None
        and child.name == measure_name
    )


def require_measure_site(
    table_name: ObjectName,
    measure_name: ObjectName,
    sites: tuple[TableSite, ...],
) -> TableSite:
    """Resolve exactly one measure declaration site or fail closed."""
    matches = find_measure_sites(sites, measure_name)
    if not matches:
        raise PlanRefusedError(
            code="measure.not-found",
            message=f"Measure '{measure_name.value}' was not found in table '{table_name.value}'.",
            hint="Pass --name with an existing measure name in the target table.",
        )
    if len(matches) > 1:
        raise PlanRefusedError(
            code="validation.failed",
            message=(
                f"Measure '{measure_name.value}' has {len(matches)} declarations and cannot be "
                "resolved to one span."
            ),
            hint="Remove the duplicate measure declaration and retry the mutation.",
        )
    return matches[0]


def expression_empty_diagnostic() -> Diagnostic:
    """Return the hard diagnostic for a newly supplied empty expression."""
    return Diagnostic(
        id="dax.syntax.empty-expression",
        severity=Severity.ERROR,
        message="Expression is empty.",
        hint="Provide a non-empty DAX expression.",
    )
