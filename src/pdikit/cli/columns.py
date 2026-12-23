"""``pdikit column add|update|delete`` commands."""

from __future__ import annotations

from pathlib import Path

import click

from pdikit.adapters.dax import LocalDaxAnalyzer
from pdikit.adapters.tmdl.discovery import discover_model
from pdikit.adapters.tmdl.store import LocalModelStore, rebuild_loaded_model
from pdikit.application.columns import (
    ColumnAddRequest,
    ColumnDeleteRequest,
    ColumnUpdateRequest,
    add_column_plan,
    delete_column_plan,
    normalize_column_add_request,
    normalize_column_update_request,
    update_column_plan,
)
from pdikit.application.mutation import execute_mutation
from pdikit.cli.base import PdikitCommand
from pdikit.cli.expressions import resolve_optional_expression
from pdikit.cli.mutation_output import emit_mutation_success, raise_mutation_failure
from pdikit.errors import PdikitError

__all__ = [
    "column_add_command",
    "column_delete_command",
    "column_update_command",
]


def _require_names(table_name: str, column_name: str) -> None:
    if table_name == "" or column_name == "":
        raise PdikitError(
            code="cli.usage.invalid-value",
            message="Table and column names must not be empty.",
            hint="Provide non-empty values for --table and --name.",
        )


def _column_add(  # noqa: PLR0913 - CLI options are passed through explicitly
    *,
    model_path: Path | None,
    table_name: str,
    column_name: str,
    expression: str | None,
    expression_file: Path | None,
    data_type: str | None,
    source_column: str | None,
    format_string: str | None,
    display_folder: str | None,
    description: str | None,
    summarize_by: str | None,
    sort_by_column: str | None,
    is_hidden: bool,
    dry_run: bool,
    json_output: bool,
) -> None:
    _require_names(table_name, column_name)
    resolved_expression = resolve_optional_expression(expression, expression_file)
    request = normalize_column_add_request(
        ColumnAddRequest(
            table=table_name,
            name=column_name,
            expression=resolved_expression,
            data_type=data_type,
            source_column=source_column,
            format_string=format_string,
            display_folder=display_folder,
            summarize_by=summarize_by,
            sort_by_column=sort_by_column,
            description=description,
            is_hidden=is_hidden,
        )
    )
    result = execute_mutation(
        model_path,
        cwd=Path.cwd(),
        store=LocalModelStore(),
        locate_model=discover_model,
        analyzer=LocalDaxAnalyzer(),
        rebuild_model=rebuild_loaded_model,
        build_plan=lambda loaded, baseline: add_column_plan(loaded, baseline, request),
        dry_run=dry_run,
    )
    raise_mutation_failure(result)
    emit_mutation_success("column add", result, json_output=json_output)


def _column_update(  # noqa: PLR0913 - CLI options are passed through explicitly
    *,
    model_path: Path | None,
    table_name: str,
    column_name: str,
    expression: str | None,
    expression_file: Path | None,
    data_type: str | None,
    source_column: str | None,
    format_string: str | None,
    display_folder: str | None,
    description: str | None,
    summarize_by: str | None,
    sort_by_column: str | None,
    is_hidden: bool | None,
    clear_fields: tuple[str, ...],
    dry_run: bool,
    json_output: bool,
) -> None:
    resolved_expression = resolve_optional_expression(expression, expression_file)
    request, _clear = normalize_column_update_request(
        ColumnUpdateRequest(
            table=table_name,
            name=column_name,
            expression=resolved_expression,
            data_type=data_type,
            source_column=source_column,
            format_string=format_string,
            display_folder=display_folder,
            summarize_by=summarize_by,
            sort_by_column=sort_by_column,
            description=description,
            is_hidden=is_hidden,
            clear=clear_fields,
        )
    )
    result = execute_mutation(
        model_path,
        cwd=Path.cwd(),
        store=LocalModelStore(),
        locate_model=discover_model,
        analyzer=LocalDaxAnalyzer(),
        rebuild_model=rebuild_loaded_model,
        build_plan=lambda loaded, baseline: update_column_plan(loaded, baseline, request),
        dry_run=dry_run,
    )
    raise_mutation_failure(result)
    emit_mutation_success("column update", result, json_output=json_output)


def _column_delete(
    *,
    model_path: Path | None,
    table_name: str,
    column_name: str,
    dry_run: bool,
    json_output: bool,
) -> None:
    _require_names(table_name, column_name)
    request = ColumnDeleteRequest(table=table_name, name=column_name)
    result = execute_mutation(
        model_path,
        cwd=Path.cwd(),
        store=LocalModelStore(),
        locate_model=discover_model,
        analyzer=LocalDaxAnalyzer(),
        rebuild_model=rebuild_loaded_model,
        build_plan=lambda loaded, baseline: delete_column_plan(loaded, baseline, request),
        dry_run=dry_run,
    )
    raise_mutation_failure(result)
    emit_mutation_success("column delete", result, json_output=json_output)


@click.command(name="add", cls=PdikitCommand, help="Add a calculated or data column to a table.")
@click.option("--table", "table_name", required=True, help="Target table name.")
@click.option("--name", "column_name", required=True, help="New column name.")
@click.option("--expression", "expression", default=None, help="Calculated column DAX expression.")
@click.option(
    "--expression-file",
    "expression_file",
    type=click.Path(path_type=Path),
    default=None,
    help="Read the calculated expression from a file, or - for stdin.",
)
@click.option("--data-type", default=None, help="Data column type (for example int64 or string).")
@click.option("--source-column", default=None, help="Optional data column source column reference.")
@click.option("--format-string", default=None, help="Canonical formatString property.")
@click.option("--display-folder", default=None, help="Canonical displayFolder property.")
@click.option("--description", default=None, help="Description block text.")
@click.option("--summarize-by", default=None, help="Canonical summarizeBy value.")
@click.option("--sort-by-column", default=None, help="Canonical sortByColumn reference.")
@click.option("--is-hidden/--no-is-hidden", default=None, help="Set the isHidden flag.")
@click.option("--dry-run", is_flag=True, help="Return the change plan without modifying files.")
@click.option(
    "--model",
    "model_path",
    type=click.Path(path_type=Path),
    help="Path to a semantic model folder, definition folder, or model.tmdl file.",
)
@click.option("--json", "json_output", is_flag=True, help="Emit a JSON envelope on stdout.")
def column_add_command(  # noqa: PLR0913 - Click command signature matches CLI options
    *,
    table_name: str,
    column_name: str,
    expression: str | None,
    expression_file: Path | None,
    data_type: str | None,
    source_column: str | None,
    format_string: str | None,
    display_folder: str | None,
    description: str | None,
    summarize_by: str | None,
    sort_by_column: str | None,
    is_hidden: bool | None,
    dry_run: bool,
    model_path: Path | None,
    json_output: bool,
) -> None:
    """Run ``pdikit column add``."""
    _column_add(
        model_path=model_path,
        table_name=table_name,
        column_name=column_name,
        expression=expression,
        expression_file=expression_file,
        data_type=data_type,
        source_column=source_column,
        format_string=format_string,
        display_folder=display_folder,
        description=description,
        summarize_by=summarize_by,
        sort_by_column=sort_by_column,
        is_hidden=bool(is_hidden),
        dry_run=dry_run,
        json_output=json_output,
    )


@click.command(name="update", cls=PdikitCommand, help="Partially update an existing column.")
@click.option("--table", "table_name", required=True, help="Target table name.")
@click.option("--name", "column_name", required=True, help="Target column name.")
@click.option("--expression", "expression", default=None, help="Replacement calculated expression.")
@click.option(
    "--expression-file",
    "expression_file",
    type=click.Path(path_type=Path),
    default=None,
    help="Read the replacement expression from a file, or - for stdin.",
)
@click.option("--data-type", default=None, help="Replacement data column type.")
@click.option("--source-column", default=None, help="Replacement source column reference.")
@click.option("--format-string", default=None, help="Canonical formatString property.")
@click.option("--display-folder", default=None, help="Canonical displayFolder property.")
@click.option("--description", default=None, help="Description block text.")
@click.option("--summarize-by", default=None, help="Canonical summarizeBy value.")
@click.option("--sort-by-column", default=None, help="Canonical sortByColumn reference.")
@click.option("--is-hidden/--no-is-hidden", default=None, help="Set or unset the isHidden flag.")
@click.option(
    "--clear",
    "clear_fields",
    multiple=True,
    help=(
        "Clear one field (repeatable): expression, data-type, source-column, format-string, "
        "display-folder, description, summarize-by, sort-by-column, is-hidden."
    ),
)
@click.option("--dry-run", is_flag=True, help="Return the change plan without modifying files.")
@click.option(
    "--model",
    "model_path",
    type=click.Path(path_type=Path),
    help="Path to a semantic model folder, definition folder, or model.tmdl file.",
)
@click.option("--json", "json_output", is_flag=True, help="Emit a JSON envelope on stdout.")
def column_update_command(  # noqa: PLR0913 - Click command signature matches CLI options
    *,
    table_name: str,
    column_name: str,
    expression: str | None,
    expression_file: Path | None,
    data_type: str | None,
    source_column: str | None,
    format_string: str | None,
    display_folder: str | None,
    description: str | None,
    summarize_by: str | None,
    sort_by_column: str | None,
    is_hidden: bool | None,
    clear_fields: tuple[str, ...],
    dry_run: bool,
    model_path: Path | None,
    json_output: bool,
) -> None:
    """Run ``pdikit column update``."""
    _column_update(
        model_path=model_path,
        table_name=table_name,
        column_name=column_name,
        expression=expression,
        expression_file=expression_file,
        data_type=data_type,
        source_column=source_column,
        format_string=format_string,
        display_folder=display_folder,
        description=description,
        summarize_by=summarize_by,
        sort_by_column=sort_by_column,
        is_hidden=is_hidden,
        clear_fields=clear_fields,
        dry_run=dry_run,
        json_output=json_output,
    )


@click.command(name="delete", cls=PdikitCommand, help="Delete an existing column.")
@click.option("--table", "table_name", required=True, help="Target table name.")
@click.option("--name", "column_name", required=True, help="Target column name.")
@click.option("--dry-run", is_flag=True, help="Return the change plan without modifying files.")
@click.option(
    "--model",
    "model_path",
    type=click.Path(path_type=Path),
    help="Path to a semantic model folder, definition folder, or model.tmdl file.",
)
@click.option("--json", "json_output", is_flag=True, help="Emit a JSON envelope on stdout.")
def column_delete_command(
    *,
    table_name: str,
    column_name: str,
    dry_run: bool,
    model_path: Path | None,
    json_output: bool,
) -> None:
    """Run ``pdikit column delete``."""
    _column_delete(
        model_path=model_path,
        table_name=table_name,
        column_name=column_name,
        dry_run=dry_run,
        json_output=json_output,
    )
