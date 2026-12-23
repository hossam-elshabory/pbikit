"""``pbikit table add|update|delete`` commands."""

from __future__ import annotations

from pathlib import Path

import click

from pbikit.adapters.dax import LocalDaxAnalyzer
from pbikit.adapters.tmdl.discovery import discover_model
from pbikit.adapters.tmdl.store import LocalModelStore, rebuild_loaded_model
from pbikit.application.mutation import execute_mutation
from pbikit.application.tables import (
    TableAddRequest,
    TableDeleteRequest,
    TableUpdateRequest,
    add_table_plan,
    delete_table_plan,
    update_table_plan,
    validate_table_update_request,
)
from pbikit.cli.base import PbikitCommand
from pbikit.cli.mutation_output import emit_mutation_success, raise_mutation_failure
from pbikit.errors import PbikitError

__all__ = [
    "table_add_command",
    "table_delete_command",
    "table_update_command",
]


def _require_name(name: str) -> None:
    if name == "":
        raise PbikitError(
            code="cli.usage.invalid-value",
            message="Table name must not be empty.",
            hint="Provide a non-empty value for --name.",
        )


def _table_add(
    *,
    model_path: Path | None,
    table_name: str,
    description: str | None,
    dry_run: bool,
    json_output: bool,
) -> None:
    _require_name(table_name)
    request = TableAddRequest(name=table_name, description=description)
    result = execute_mutation(
        model_path,
        cwd=Path.cwd(),
        store=LocalModelStore(),
        locate_model=discover_model,
        analyzer=LocalDaxAnalyzer(),
        rebuild_model=rebuild_loaded_model,
        build_plan=lambda loaded, baseline: add_table_plan(loaded, baseline, request),
        dry_run=dry_run,
    )
    raise_mutation_failure(result)
    emit_mutation_success("table add", result, json_output=json_output)


def _table_update(  # noqa: PLR0913 - CLI options are passed through explicitly
    *,
    model_path: Path | None,
    table_name: str,
    description: str | None,
    is_hidden: bool | None,
    clear_fields: tuple[str, ...],
    dry_run: bool,
    json_output: bool,
) -> None:
    request = TableUpdateRequest(
        name=table_name,
        description=description,
        is_hidden=is_hidden,
        clear=clear_fields,
    )
    validate_table_update_request(request)
    result = execute_mutation(
        model_path,
        cwd=Path.cwd(),
        store=LocalModelStore(),
        locate_model=discover_model,
        analyzer=LocalDaxAnalyzer(),
        rebuild_model=rebuild_loaded_model,
        build_plan=lambda loaded, baseline: update_table_plan(loaded, baseline, request),
        dry_run=dry_run,
    )
    raise_mutation_failure(result)
    emit_mutation_success("table update", result, json_output=json_output)


def _table_delete(
    *,
    model_path: Path | None,
    table_name: str,
    dry_run: bool,
    json_output: bool,
) -> None:
    _require_name(table_name)
    request = TableDeleteRequest(name=table_name)
    analyzer = LocalDaxAnalyzer()
    result = execute_mutation(
        model_path,
        cwd=Path.cwd(),
        store=LocalModelStore(),
        locate_model=discover_model,
        analyzer=analyzer,
        rebuild_model=rebuild_loaded_model,
        build_plan=lambda loaded, baseline: delete_table_plan(
            loaded,
            baseline,
            request,
            analyzer,
        ),
        dry_run=dry_run,
    )
    raise_mutation_failure(result)
    emit_mutation_success("table delete", result, json_output=json_output)


@click.command(name="add", cls=PbikitCommand, help="Add a table document and its ref line.")
@click.option("--name", "table_name", required=True, help="New table name.")
@click.option("--description", default=None, help="Description block text.")
@click.option("--dry-run", is_flag=True, help="Return the change plan without modifying files.")
@click.option(
    "--model",
    "model_path",
    type=click.Path(path_type=Path),
    help="Path to a semantic model folder, definition folder, or model.tmdl file.",
)
@click.option("--json", "json_output", is_flag=True, help="Emit a JSON envelope on stdout.")
def table_add_command(
    *,
    table_name: str,
    description: str | None,
    dry_run: bool,
    model_path: Path | None,
    json_output: bool,
) -> None:
    """Run ``pbikit table add``."""
    _table_add(
        model_path=model_path,
        table_name=table_name,
        description=description,
        dry_run=dry_run,
        json_output=json_output,
    )


@click.command(name="update", cls=PbikitCommand, help="Partially update an existing table.")
@click.option("--name", "table_name", required=True, help="Target table name.")
@click.option("--description", default=None, help="Description block text.")
@click.option("--is-hidden/--no-is-hidden", default=None, help="Set or unset the isHidden flag.")
@click.option(
    "--clear",
    "clear_fields",
    multiple=True,
    help="Clear one field (repeatable): description, is-hidden.",
)
@click.option("--dry-run", is_flag=True, help="Return the change plan without modifying files.")
@click.option(
    "--model",
    "model_path",
    type=click.Path(path_type=Path),
    help="Path to a semantic model folder, definition folder, or model.tmdl file.",
)
@click.option("--json", "json_output", is_flag=True, help="Emit a JSON envelope on stdout.")
def table_update_command(  # noqa: PLR0913 - Click command signature matches CLI options
    *,
    table_name: str,
    description: str | None,
    is_hidden: bool | None,
    clear_fields: tuple[str, ...],
    dry_run: bool,
    model_path: Path | None,
    json_output: bool,
) -> None:
    """Run ``pbikit table update``."""
    _table_update(
        model_path=model_path,
        table_name=table_name,
        description=description,
        is_hidden=is_hidden,
        clear_fields=clear_fields,
        dry_run=dry_run,
        json_output=json_output,
    )


@click.command(name="delete", cls=PbikitCommand, help="Delete a table and its ref line.")
@click.option("--name", "table_name", required=True, help="Target table name.")
@click.option("--dry-run", is_flag=True, help="Return the change plan without modifying files.")
@click.option(
    "--model",
    "model_path",
    type=click.Path(path_type=Path),
    help="Path to a semantic model folder, definition folder, or model.tmdl file.",
)
@click.option("--json", "json_output", is_flag=True, help="Emit a JSON envelope on stdout.")
def table_delete_command(
    *,
    table_name: str,
    dry_run: bool,
    model_path: Path | None,
    json_output: bool,
) -> None:
    """Run ``pbikit table delete``."""
    _table_delete(
        model_path=model_path,
        table_name=table_name,
        dry_run=dry_run,
        json_output=json_output,
    )
