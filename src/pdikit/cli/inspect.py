"""``pdikit model inspect`` command, JSON payload, and Rich human renderer."""

from __future__ import annotations

from io import StringIO
from pathlib import Path
from typing import TYPE_CHECKING

import click
from rich.console import Console
from rich.table import Table as RichTable

from pdikit.adapters.tmdl.discovery import discover_model
from pdikit.adapters.tmdl.store import LocalModelStore
from pdikit.cli.base import PdikitCommand
from pdikit.cli.convert import to_contract_diagnostic, to_contract_diagnostics
from pdikit.cli.render import (
    envelope_success,
    format_envelope_json,
    format_human_diagnostic,
)
from pdikit.domain.values import Severity
from pdikit.errors import PdikitError

if TYPE_CHECKING:
    from pydantic import JsonValue

    from pdikit.domain.snapshot import Column, Measure, ReadOnlyObject, Relationship, Table
    from pdikit.ports.model_store import LoadedModel

__all__ = ["build_inspect_payload", "inspect_command", "render_inspect_human"]

_INSPECT_COMMAND = "model inspect"


def _name(value: object) -> str | None:
    if value is None:
        return None
    return str(value)


def _properties(values: tuple[tuple[str, str], ...]) -> dict[str, JsonValue]:
    return {key: value for key, value in values}  # noqa: C416 - widens values to JsonValue


def _document(document_id: object | None) -> str | None:
    if document_id is None:
        return None
    return str(document_id)


def _column_payload(column: Column) -> dict[str, JsonValue]:
    payload: dict[str, JsonValue] = {
        "name": column.name.value,
        "data_type": column.data_type,
        "source_column": _name(column.source_column),
        "is_calculated": column.is_calculated,
        "expression": column.expression.value if column.expression is not None else None,
        "format_string": column.format_string,
        "display_folder": column.display_folder,
        "summarize_by": column.summarize_by,
        "sort_by_column": _name(column.sort_by_column),
        "is_hidden": column.is_hidden,
        "description": column.description,
        "document": _document(column.document_id),
        "properties": _properties(column.properties),
    }
    return payload


def _measure_payload(measure: Measure) -> dict[str, JsonValue]:
    payload: dict[str, JsonValue] = {
        "name": measure.name.value,
        "expression": measure.expression.value if measure.expression is not None else None,
        "format_string": measure.format_string,
        "display_folder": measure.display_folder,
        "is_hidden": measure.is_hidden,
        "description": measure.description,
        "document": _document(measure.document_id),
        "properties": _properties(measure.properties),
    }
    return payload


def _table_payload(table: Table, *, details: bool) -> dict[str, JsonValue]:
    payload: dict[str, JsonValue] = {
        "name": table.name.value,
        "description": table.description,
        "is_hidden": table.is_hidden,
        "document": _document(table.document_id),
        "column_count": len(table.columns),
        "measure_count": len(table.measures),
    }
    if details:
        payload["columns"] = [_column_payload(column) for column in table.columns]
        payload["measures"] = [_measure_payload(measure) for measure in table.measures]
        payload["properties"] = _properties(table.properties)
    return payload


def _relationship_payload(relationship: Relationship) -> dict[str, JsonValue]:
    payload: dict[str, JsonValue] = {
        "identifier": relationship.identifier.value,
        "from_table": relationship.from_column.table.value,
        "from_column": relationship.from_column.name.value,
        "to_table": relationship.to_column.table.value,
        "to_column": relationship.to_column.name.value,
        "is_active": relationship.is_active,
        "cross_filtering_behavior": relationship.cross_filtering_behavior,
        "from_cardinality": relationship.from_cardinality,
        "to_cardinality": relationship.to_cardinality,
        "description": relationship.description,
        "document": _document(relationship.document_id),
        "properties": _properties(relationship.properties),
    }
    return payload


def _read_only_payload(item: ReadOnlyObject) -> dict[str, JsonValue]:
    return {
        "kind": item.kind,
        "name": _name(item.name),
        "parent_kind": item.parent_kind,
        "parent_name": _name(item.parent_name),
        "document": str(item.document_id),
        "properties": _properties(item.properties),
    }


def build_inspect_payload(
    loaded: LoadedModel,
    *,
    details: bool = False,
) -> dict[str, JsonValue]:
    """Build the deterministic JSON ``data`` payload for ``model inspect``."""
    snapshot = loaded.snapshot
    model = snapshot.model
    column_count = sum(len(table.columns) for table in snapshot.tables)
    measure_count = sum(len(table.measures) for table in snapshot.tables)
    model_payload: dict[str, JsonValue] = {
        "name": _name(model.name),
        "culture": model.culture,
        "description": model.description,
        "documents": [str(document_id) for document_id in snapshot.document_ids],
        "document_count": len(snapshot.document_ids),
    }
    if details:
        model_payload["properties"] = _properties(model.properties)
    return {
        "model": model_payload,
        "counts": {
            "tables": len(snapshot.tables),
            "columns": column_count,
            "measures": measure_count,
            "relationships": len(snapshot.relationships),
            "read_only_objects": len(snapshot.read_only_objects),
            "documents": len(snapshot.document_ids),
        },
        "tables": [_table_payload(table, details=details) for table in snapshot.tables],
        "relationships": [
            _relationship_payload(relationship) for relationship in snapshot.relationships
        ],
        "read_only_objects": [_read_only_payload(item) for item in snapshot.read_only_objects],
        "diagnostics": [
            to_contract_diagnostic(diagnostic).model_dump(mode="json")
            for diagnostic in loaded.diagnostics
        ],
    }


def _render_console(renderables: list[RichTable | str]) -> str:
    buffer = StringIO()
    console = Console(
        file=buffer,
        force_terminal=False,
        color_system=None,
        no_color=True,
        width=200,
        soft_wrap=False,
    )
    for renderable in renderables:
        console.print(renderable)
    return buffer.getvalue()


def _tables_table(loaded: LoadedModel) -> RichTable:
    table = RichTable(title="Tables")
    for heading in ("Name", "Columns", "Measures", "Hidden", "Document"):
        table.add_column(heading)
    for item in loaded.snapshot.tables:
        table.add_row(
            item.name.value,
            str(len(item.columns)),
            str(len(item.measures)),
            "yes" if item.is_hidden else "no",
            _document(item.document_id) or "",
        )
    return table


def _columns_table(loaded: LoadedModel) -> RichTable:
    table = RichTable(title="Columns")
    for heading in (
        "Table",
        "Name",
        "Form",
        "Data type",
        "Source column",
        "Format string",
        "Hidden",
        "Document",
    ):
        table.add_column(heading)
    for model_table in loaded.snapshot.tables:
        for column in model_table.columns:
            table.add_row(
                model_table.name.value,
                column.name.value,
                "calculated" if column.is_calculated else "data",
                column.data_type or "",
                _name(column.source_column) or "",
                column.format_string or "",
                "yes" if column.is_hidden else "no",
                _document(column.document_id) or "",
            )
    return table


def _measures_table(loaded: LoadedModel) -> RichTable:
    table = RichTable(title="Measures")
    for heading in ("Table", "Name", "Expression", "Format string", "Hidden", "Document"):
        table.add_column(heading)
    for model_table in loaded.snapshot.tables:
        for measure in model_table.measures:
            expression = measure.expression.value if measure.expression is not None else ""
            table.add_row(
                model_table.name.value,
                measure.name.value,
                expression,
                measure.format_string or "",
                "yes" if measure.is_hidden else "no",
                _document(measure.document_id) or "",
            )
    return table


def _relationships_table(loaded: LoadedModel) -> RichTable:
    table = RichTable(title="Relationships")
    for heading in (
        "From",
        "To",
        "Active",
        "Cross filter",
        "Cardinality",
        "Document",
    ):
        table.add_column(heading)
    for relationship in loaded.snapshot.relationships:
        table.add_row(
            str(relationship.from_column),
            str(relationship.to_column),
            "yes" if relationship.is_active else "no",
            relationship.cross_filtering_behavior or "",
            f"{relationship.from_cardinality or ''}->{relationship.to_cardinality or ''}",
            _document(relationship.document_id) or "",
        )
    return table


def _read_only_table(loaded: LoadedModel) -> RichTable:
    table = RichTable(title="Read-only objects")
    for heading in ("Kind", "Name", "Parent", "Document"):
        table.add_column(heading)
    for item in loaded.snapshot.read_only_objects:
        parent = ""
        if item.parent_kind is not None and item.parent_name is not None:
            parent = f"{item.parent_kind}:{item.parent_name.value}"
        table.add_row(
            item.kind,
            _name(item.name) or "",
            parent,
            str(item.document_id),
        )
    return table


def render_inspect_human(loaded: LoadedModel, *, details: bool = False) -> str:
    """Render summary or full detail tables for human output."""
    snapshot = loaded.snapshot
    header_lines = [
        f"Model: {_name(snapshot.model.name) or '(unnamed)'}",
        f"Culture: {snapshot.model.culture or '(none)'}",
        f"Documents: {len(snapshot.document_ids)}",
        (
            "Counts: "
            f"{len(snapshot.tables)} tables, "
            f"{sum(len(table.columns) for table in snapshot.tables)} columns, "
            f"{sum(len(table.measures) for table in snapshot.tables)} measures, "
            f"{len(snapshot.relationships)} relationships, "
            f"{len(snapshot.read_only_objects)} read-only objects"
        ),
    ]
    renderables: list[RichTable | str] = ["\n".join(header_lines), _tables_table(loaded)]
    if details:
        renderables.extend([_columns_table(loaded), _measures_table(loaded)])
    renderables.extend([_relationships_table(loaded), _read_only_table(loaded)])
    return _render_console(renderables)


def _inspect(model_path: Path | None, *, details: bool, json_output: bool) -> None:
    location = discover_model(model_path, cwd=Path.cwd())
    loaded = LocalModelStore().load(location)
    errors = [
        diagnostic for diagnostic in loaded.diagnostics if diagnostic.severity is Severity.ERROR
    ]
    warnings = [
        diagnostic for diagnostic in loaded.diagnostics if diagnostic.severity is Severity.WARNING
    ]
    if errors:
        raise PdikitError(
            code="validation.failed",
            message=f"Model has {len(errors)} error(s).",
            hint="Fix the errors and run 'pdikit model inspect' again.",
            diagnostics=to_contract_diagnostics(errors),
            warnings=to_contract_diagnostics(warnings),
        )
    if json_output:
        payload = build_inspect_payload(loaded, details=details)
        envelope = envelope_success(
            _INSPECT_COMMAND,
            payload,
            warnings=to_contract_diagnostics(warnings),
        )
        click.echo(format_envelope_json(envelope))
        return
    for warning in warnings:
        click.echo(format_human_diagnostic(to_contract_diagnostic(warning)), err=True)
    click.echo(render_inspect_human(loaded, details=details).rstrip("\n"))


@click.command(
    name="inspect",
    cls=PdikitCommand,
    help="Show a model summary, or full object details with --details.",
)
@click.option(
    "--details",
    "--full",
    "details",
    is_flag=True,
    help="Include full columns, measures, and properties.",
)
@click.option(
    "--model",
    "model_path",
    type=click.Path(path_type=Path),
    help="Path to a semantic model folder, definition folder, or model.tmdl file.",
)
@click.option("--json", "json_output", is_flag=True, help="Emit a JSON envelope on stdout.")
def inspect_command(
    *,
    details: bool,
    model_path: Path | None,
    json_output: bool,
) -> None:
    """Run ``pdikit model inspect``."""
    _inspect(model_path, details=details, json_output=json_output)
