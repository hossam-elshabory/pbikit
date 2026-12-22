"""Command-line interface for pdikit."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import click

from pdikit import __version__
from pdikit.cli.base import PdikitCommand, PdikitGroup
from pdikit.logging import configure_logging

if TYPE_CHECKING:
    from click.core import Context

__all__ = ["cli", "main"]

_LOG_LEVELS = ["debug", "info", "warning", "error", "critical"]


def _not_implemented(**_params: object) -> None:
    ctx = click.get_current_context()
    click.echo(f"pdikit: '{ctx.command_path}' is not implemented yet.", err=True)
    ctx.exit(1)


def _model_command(name: str, help_text: str, *, mutation: bool = False) -> click.Command:
    @click.command(name=name, help=help_text, cls=PdikitCommand)
    @click.option(
        "--model",
        "model_path",
        type=click.Path(path_type=Path),
        help="Path to a semantic model folder, definition folder, or model.tmdl file.",
    )
    @click.option("--json", "json_output", is_flag=True, help="Emit a JSON envelope on stdout.")
    @click.option(
        "--dry-run",
        is_flag=True,
        hidden=not mutation,
        help="Return the change plan without modifying any files.",
    )
    def command(**_params: object) -> None:
        _not_implemented(**_params)

    return command


def _skills_command(name: str, help_text: str, *, mutation: bool = False) -> click.Command:
    @click.command(name=name, help=help_text, cls=PdikitCommand)
    @click.option("--json", "json_output", is_flag=True, help="Emit a JSON envelope on stdout.")
    @click.option(
        "--dry-run",
        is_flag=True,
        hidden=not mutation,
        help="Return the change plan without modifying any files.",
    )
    def command(**_params: object) -> None:
        _not_implemented(**_params)

    return command


def _placeholder_group(name: str, help_text: str) -> click.Group:
    @click.group(
        name=name,
        help=help_text,
        cls=PdikitGroup,
        invoke_without_command=True,
        no_args_is_help=False,
    )
    @click.option("--json", "json_output", is_flag=True, hidden=True)
    @click.pass_context
    def group(ctx: Context, **_params: object) -> None:
        if ctx.invoked_subcommand is None:
            click.echo(ctx.get_help())
            ctx.exit(2)

    return group


@click.group(
    name="pdikit",
    cls=PdikitGroup,
    invoke_without_command=True,
    no_args_is_help=False,
)
@click.option(
    "--log-level",
    type=click.Choice(_LOG_LEVELS, case_sensitive=False),
    default="warning",
    show_default=True,
    envvar="PDIKIT_LOG_LEVEL",
    help="Minimum log level for stderr logs.",
)
@click.option(
    "--log-json",
    is_flag=True,
    default=False,
    envvar="PDIKIT_LOG_JSON",
    help="Emit one JSON object per line on stderr.",
)
@click.option("--json", "json_output", is_flag=True, hidden=True)
@click.version_option(version=__version__, prog_name="pdikit", message="%(prog)s %(version)s")
@click.pass_context
def cli(ctx: Context, *, log_level: str, log_json: bool, json_output: bool) -> None:
    """Run the pdikit command-line interface."""
    del json_output
    configure_logging(log_level, json_output=log_json)
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())
        ctx.exit(2)


model_group = _placeholder_group("model", "Inspect and validate a semantic model.")
model_group.add_command(
    _model_command("inspect", "Show a model summary or full object details."),
)
model_group.add_command(
    _model_command("validate", "Validate TMDL structure and DAX measure expressions."),
)

measure_group = _placeholder_group("measure", "Add, update, delete, or list measures.")
measure_group.add_command(
    _model_command("add", "Add a measure to an existing table.", mutation=True),
)
measure_group.add_command(
    _model_command("update", "Update an existing measure.", mutation=True),
)
measure_group.add_command(
    _model_command("delete", "Delete an existing measure.", mutation=True),
)
measure_group.add_command(
    _model_command("list", "List measures in the model or a single table."),
)

table_group = _placeholder_group("table", "Add, update, or delete tables.")
table_group.add_command(_model_command("add", "Add a table.", mutation=True))
table_group.add_command(_model_command("update", "Update an existing table.", mutation=True))
table_group.add_command(_model_command("delete", "Delete an existing table.", mutation=True))

column_group = _placeholder_group("column", "Add, update, or delete columns.")
column_group.add_command(_model_command("add", "Add a column to a table.", mutation=True))
column_group.add_command(_model_command("update", "Update an existing column.", mutation=True))
column_group.add_command(_model_command("delete", "Delete an existing column.", mutation=True))

relationship_group = _placeholder_group("relationship", "Add, update, or delete relationships.")
relationship_group.add_command(
    _model_command("add", "Add a relationship between two columns.", mutation=True),
)
relationship_group.add_command(
    _model_command("update", "Update an existing relationship.", mutation=True),
)
relationship_group.add_command(
    _model_command("delete", "Delete an existing relationship.", mutation=True),
)

skills_group = _placeholder_group("skills", "List, install, or validate bundled Agent Skills.")
skills_group.add_command(_skills_command("list", "List bundled Agent Skills."))
skills_group.add_command(
    _skills_command("install", "Install bundled Agent Skills into a project.", mutation=True),
)
skills_group.add_command(
    _skills_command("validate", "Validate bundled or external Agent Skills."),
)

cli.add_command(model_group)
cli.add_command(measure_group)
cli.add_command(table_group)
cli.add_command(column_group)
cli.add_command(relationship_group)
cli.add_command(skills_group)


def main() -> None:
    """Run the pdikit console script."""
    cli(prog_name="pdikit")
