"""Command-line interface for pdikit."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import click

from pdikit import __version__
from pdikit.cli.base import PdikitGroup, json_requested
from pdikit.cli.columns import (
    column_add_command,
    column_delete_command,
    column_update_command,
)
from pdikit.cli.inspect import inspect_command
from pdikit.cli.measures import (
    measure_add_command,
    measure_delete_command,
    measure_list_command,
    measure_update_command,
)
from pdikit.cli.relationships import (
    relationship_add_command,
    relationship_delete_command,
    relationship_update_command,
)
from pdikit.cli.skills import (
    skills_install_command,
    skills_list_command,
    skills_validate_command,
)
from pdikit.cli.tables import (
    table_add_command,
    table_delete_command,
    table_update_command,
)
from pdikit.cli.validate import validate_command
from pdikit.errors import PdikitError
from pdikit.logging import (
    LOG_LEVEL_NAMES,
    LoggingConfigError,
    configure_logging,
    resolve_logging_options,
)

if TYPE_CHECKING:
    from click.core import Context

__all__ = ["cli", "main"]


def _exit_with_help_if_no_subcommand(ctx: Context) -> None:
    if ctx.invoked_subcommand is None:
        if json_requested(ctx):
            code = "cli.usage.no-command"
            raise PdikitError(
                code,
                "No command was provided.",
                hint="Run 'pdikit --help' to see available commands.",
            )
        click.echo(ctx.get_help())
        ctx.exit(2)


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
        _exit_with_help_if_no_subcommand(ctx)

    return group


@click.group(
    name="pdikit",
    cls=PdikitGroup,
    invoke_without_command=True,
    no_args_is_help=False,
)
@click.option(
    "--log-level",
    type=click.Choice(LOG_LEVEL_NAMES, case_sensitive=False),
    default=None,
    help="Minimum log level for stderr logs (env: PDIKIT_LOG_LEVEL; default: warning).",
)
@click.option(
    "--log-json",
    is_flag=True,
    default=None,
    help="Emit one JSON object per line on stderr (env: PDIKIT_LOG_JSON).",
)
@click.option("--json", "json_output", is_flag=True, hidden=True)
@click.version_option(version=__version__, prog_name="pdikit", message="%(prog)s %(version)s")
@click.pass_context
def cli(
    ctx: Context,
    *,
    log_level: str | None,
    log_json: bool | None,
    json_output: bool,
) -> None:
    """Run the pdikit command-line interface."""
    # Accepted at root only so `--help --json` still prints human help.
    del json_output
    try:
        logging_options = resolve_logging_options(
            log_level,
            cli_json=log_json,
            environ=os.environ,
        )
    except LoggingConfigError as exc:
        code = "config.invalid-value"
        raise PdikitError(code, str(exc), hint=exc.hint) from exc
    configure_logging(logging_options.level, json_output=logging_options.json_output)
    _exit_with_help_if_no_subcommand(ctx)


model_group = _placeholder_group("model", "Inspect and validate a semantic model.")
model_group.add_command(inspect_command)
model_group.add_command(validate_command)

measure_group = _placeholder_group("measure", "Add, update, delete, or list measures.")
measure_group.add_command(measure_add_command)
measure_group.add_command(measure_update_command)
measure_group.add_command(measure_delete_command)
measure_group.add_command(measure_list_command)

table_group = _placeholder_group("table", "Add, update, or delete tables.")
table_group.add_command(table_add_command)
table_group.add_command(table_update_command)
table_group.add_command(table_delete_command)

column_group = _placeholder_group("column", "Add, update, or delete columns.")
column_group.add_command(column_add_command)
column_group.add_command(column_update_command)
column_group.add_command(column_delete_command)

relationship_group = _placeholder_group("relationship", "Add, update, or delete relationships.")
relationship_group.add_command(relationship_add_command)
relationship_group.add_command(relationship_update_command)
relationship_group.add_command(relationship_delete_command)

skills_group = _placeholder_group("skills", "List, install, or validate bundled Agent Skills.")
skills_group.add_command(skills_list_command)
skills_group.add_command(skills_install_command)
skills_group.add_command(skills_validate_command)

cli.add_command(model_group)
cli.add_command(measure_group)
cli.add_command(table_group)
cli.add_command(column_group)
cli.add_command(relationship_group)
cli.add_command(skills_group)


def main() -> None:
    """Run the pdikit console script."""
    cli(prog_name="pdikit")
