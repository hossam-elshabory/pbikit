"""``pbikit relationship add|update|delete`` commands."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import click

from pbikit.adapters.dax import LocalDaxAnalyzer
from pbikit.adapters.tmdl.discovery import discover_model
from pbikit.adapters.tmdl.store import LocalModelStore, rebuild_loaded_model
from pbikit.application.mutation import execute_mutation
from pbikit.application.relationships import (
    RelationshipAddRequest,
    RelationshipDeleteRequest,
    RelationshipUpdateRequest,
    add_relationship_plan,
    delete_relationship_plan,
    normalize_relationship_add_request,
    update_relationship_plan,
    validate_relationship_endpoints,
    validate_relationship_update_request,
)
from pbikit.cli.base import PbikitCommand
from pbikit.cli.mutation_output import emit_mutation_success, raise_mutation_failure

if TYPE_CHECKING:
    from collections.abc import Callable

__all__ = [
    "relationship_add_command",
    "relationship_delete_command",
    "relationship_update_command",
]


def _relationship_add(  # noqa: PLR0913 - CLI options are passed through explicitly
    *,
    model_path: Path | None,
    from_table: str,
    from_column: str,
    to_table: str,
    to_column: str,
    from_cardinality: str | None,
    to_cardinality: str | None,
    cross_filtering_behavior: str | None,
    is_active: bool | None,
    dry_run: bool,
    json_output: bool,
) -> None:
    request = normalize_relationship_add_request(
        RelationshipAddRequest(
            from_table=from_table,
            from_column=from_column,
            to_table=to_table,
            to_column=to_column,
            from_cardinality=from_cardinality,
            to_cardinality=to_cardinality,
            cross_filtering_behavior=cross_filtering_behavior,
            is_active=is_active,
        )
    )
    result = execute_mutation(
        model_path,
        cwd=Path.cwd(),
        store=LocalModelStore(),
        locate_model=discover_model,
        analyzer=LocalDaxAnalyzer(),
        rebuild_model=rebuild_loaded_model,
        build_plan=lambda loaded, baseline: add_relationship_plan(loaded, baseline, request),
        dry_run=dry_run,
    )
    raise_mutation_failure(result)
    emit_mutation_success("relationship add", result, json_output=json_output)


def _relationship_update(  # noqa: PLR0913 - CLI options are passed through explicitly
    *,
    model_path: Path | None,
    from_table: str,
    from_column: str,
    to_table: str,
    to_column: str,
    from_cardinality: str | None,
    to_cardinality: str | None,
    cross_filtering_behavior: str | None,
    is_active: bool | None,
    clear_fields: tuple[str, ...],
    dry_run: bool,
    json_output: bool,
) -> None:
    request = RelationshipUpdateRequest(
        from_table=from_table,
        from_column=from_column,
        to_table=to_table,
        to_column=to_column,
        from_cardinality=from_cardinality,
        to_cardinality=to_cardinality,
        cross_filtering_behavior=cross_filtering_behavior,
        is_active=is_active,
        clear=clear_fields,
    )
    validate_relationship_update_request(request)
    result = execute_mutation(
        model_path,
        cwd=Path.cwd(),
        store=LocalModelStore(),
        locate_model=discover_model,
        analyzer=LocalDaxAnalyzer(),
        rebuild_model=rebuild_loaded_model,
        build_plan=lambda loaded, baseline: update_relationship_plan(loaded, baseline, request),
        dry_run=dry_run,
    )
    raise_mutation_failure(result)
    emit_mutation_success("relationship update", result, json_output=json_output)


def _relationship_delete(  # noqa: PLR0913 - CLI options are passed through explicitly
    *,
    model_path: Path | None,
    from_table: str,
    from_column: str,
    to_table: str,
    to_column: str,
    dry_run: bool,
    json_output: bool,
) -> None:
    validate_relationship_endpoints(from_table, from_column, to_table, to_column)
    request = RelationshipDeleteRequest(
        from_table=from_table,
        from_column=from_column,
        to_table=to_table,
        to_column=to_column,
    )
    result = execute_mutation(
        model_path,
        cwd=Path.cwd(),
        store=LocalModelStore(),
        locate_model=discover_model,
        analyzer=LocalDaxAnalyzer(),
        rebuild_model=rebuild_loaded_model,
        build_plan=lambda loaded, baseline: delete_relationship_plan(loaded, baseline, request),
        dry_run=dry_run,
    )
    raise_mutation_failure(result)
    emit_mutation_success("relationship delete", result, json_output=json_output)


def _endpoint_options[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    decorated = click.option("--from-table", required=True, help="Source table name.")(func)
    decorated = click.option("--from-column", required=True, help="Source column name.")(decorated)
    decorated = click.option("--to-table", required=True, help="Target table name.")(decorated)
    return click.option("--to-column", required=True, help="Target column name.")(decorated)


def _option_decorators[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    decorated = click.option(
        "--from-cardinality",
        default=None,
        help="Source-side cardinality (for example many or one).",
    )(func)
    decorated = click.option(
        "--to-cardinality",
        default=None,
        help="Target-side cardinality (for example one or many).",
    )(decorated)
    decorated = click.option(
        "--cross-filtering-behavior",
        default=None,
        help="Cross filtering behavior (oneDirection, bothDirections, automatic).",
    )(decorated)
    return click.option(
        "--is-active/--no-is-active",
        default=None,
        help="Set the isActive option.",
    )(decorated)


def _common_tail_options[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    decorated = click.option(
        "--dry-run",
        is_flag=True,
        help="Return the change plan without modifying files.",
    )(func)
    decorated = click.option(
        "--model",
        "model_path",
        type=click.Path(path_type=Path),
        help="Path to a semantic model folder, definition folder, or model.tmdl file.",
    )(decorated)
    return click.option(
        "--json",
        "json_output",
        is_flag=True,
        help="Emit a JSON envelope on stdout.",
    )(decorated)


@click.command(name="add", cls=PbikitCommand, help="Add a relationship between two columns.")
@_endpoint_options
@_option_decorators
@_common_tail_options
def relationship_add_command(  # noqa: PLR0913 - Click command signature matches CLI options
    *,
    from_table: str,
    from_column: str,
    to_table: str,
    to_column: str,
    from_cardinality: str | None,
    to_cardinality: str | None,
    cross_filtering_behavior: str | None,
    is_active: bool | None,
    dry_run: bool,
    model_path: Path | None,
    json_output: bool,
) -> None:
    """Run ``pbikit relationship add``."""
    _relationship_add(
        model_path=model_path,
        from_table=from_table,
        from_column=from_column,
        to_table=to_table,
        to_column=to_column,
        from_cardinality=from_cardinality,
        to_cardinality=to_cardinality,
        cross_filtering_behavior=cross_filtering_behavior,
        is_active=is_active,
        dry_run=dry_run,
        json_output=json_output,
    )


@click.command(name="update", cls=PbikitCommand, help="Partially update an existing relationship.")
@_endpoint_options
@_option_decorators
@click.option(
    "--clear",
    "clear_fields",
    multiple=True,
    help=(
        "Clear one option (repeatable): from-cardinality, to-cardinality, "
        "cross-filtering-behavior, is-active."
    ),
)
@_common_tail_options
def relationship_update_command(  # noqa: PLR0913 - Click command signature matches CLI options
    *,
    from_table: str,
    from_column: str,
    to_table: str,
    to_column: str,
    from_cardinality: str | None,
    to_cardinality: str | None,
    cross_filtering_behavior: str | None,
    is_active: bool | None,
    clear_fields: tuple[str, ...],
    dry_run: bool,
    model_path: Path | None,
    json_output: bool,
) -> None:
    """Run ``pbikit relationship update``."""
    _relationship_update(
        model_path=model_path,
        from_table=from_table,
        from_column=from_column,
        to_table=to_table,
        to_column=to_column,
        from_cardinality=from_cardinality,
        to_cardinality=to_cardinality,
        cross_filtering_behavior=cross_filtering_behavior,
        is_active=is_active,
        clear_fields=clear_fields,
        dry_run=dry_run,
        json_output=json_output,
    )


@click.command(name="delete", cls=PbikitCommand, help="Delete an existing relationship.")
@_endpoint_options
@_common_tail_options
def relationship_delete_command(  # noqa: PLR0913 - Click command signature matches CLI options
    *,
    from_table: str,
    from_column: str,
    to_table: str,
    to_column: str,
    dry_run: bool,
    model_path: Path | None,
    json_output: bool,
) -> None:
    """Run ``pbikit relationship delete``."""
    _relationship_delete(
        model_path=model_path,
        from_table=from_table,
        from_column=from_column,
        to_table=to_table,
        to_column=to_column,
        dry_run=dry_run,
        json_output=json_output,
    )
