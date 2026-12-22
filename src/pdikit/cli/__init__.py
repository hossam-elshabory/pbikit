"""Command-line interface for pdikit."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

import click

from pdikit import __version__
from pdikit.cli.base import PdikitCommand, PdikitGroup, json_requested
from pdikit.errors import PdikitError
from pdikit.logging import (
    LOG_LEVEL_NAMES,
    LoggingConfigError,
    configure_logging,
    resolve_logging_options,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from click.core import Context

    CommandCallback = Callable[..., None]

__all__ = ["cli", "main"]


def _not_implemented(**_params: object) -> None:
    ctx = click.get_current_context()
    click.echo(f"pdikit: '{ctx.command_path}' is not implemented yet.", err=True)
    ctx.exit(1)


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


def _with_common_options(
    func: CommandCallback,
    *,
    model_using: bool,
    mutation: bool,
) -> CommandCallback:
    decorated = click.option(
        "--json",
        "json_output",
        is_flag=True,
        help="Emit a JSON envelope on stdout.",
    )(func)
    if model_using:
        decorated = click.option(
            "--model",
            "model_path",
            type=click.Path(path_type=Path),
            help="Path to a semantic model folder, definition folder, or model.tmdl file.",
        )(decorated)
    if mutation:
        decorated = click.option(
            "--dry-run",
            is_flag=True,
            help="Return the change plan without modifying any files.",
        )(decorated)
    return decorated


def _command(
    name: str,
    help_text: str,
    *,
    model_using: bool = True,
    mutation: bool = False,
) -> click.Command:
    def command(**_params: object) -> None:
        _not_implemented(**_params)

    decorated = _with_common_options(command, model_using=model_using, mutation=mutation)
    return click.command(name=name, help=help_text, cls=PdikitCommand)(decorated)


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
model_group.add_command(
    _command("inspect", "Show a model summary or full object details."),
)
model_group.add_command(
    _command("validate", "Validate TMDL structure and DAX measure expressions."),
)

measure_group = _placeholder_group("measure", "Add, update, delete, or list measures.")
measure_group.add_command(_command("add", "Add a measure to an existing table.", mutation=True))
measure_group.add_command(_command("update", "Update an existing measure.", mutation=True))
measure_group.add_command(_command("delete", "Delete an existing measure.", mutation=True))
measure_group.add_command(_command("list", "List measures in the model or a single table."))

table_group = _placeholder_group("table", "Add, update, or delete tables.")
table_group.add_command(_command("add", "Add a table.", mutation=True))
table_group.add_command(_command("update", "Update an existing table.", mutation=True))
table_group.add_command(_command("delete", "Delete an existing table.", mutation=True))

column_group = _placeholder_group("column", "Add, update, or delete columns.")
column_group.add_command(_command("add", "Add a column to a table.", mutation=True))
column_group.add_command(_command("update", "Update an existing column.", mutation=True))
column_group.add_command(_command("delete", "Delete an existing column.", mutation=True))

relationship_group = _placeholder_group("relationship", "Add, update, or delete relationships.")
relationship_group.add_command(
    _command("add", "Add a relationship between two columns.", mutation=True),
)
relationship_group.add_command(
    _command("update", "Update an existing relationship.", mutation=True),
)
relationship_group.add_command(
    _command("delete", "Delete an existing relationship.", mutation=True),
)

skills_group = _placeholder_group("skills", "List, install, or validate bundled Agent Skills.")
skills_group.add_command(
    _command("list", "List bundled Agent Skills.", model_using=False),
)
skills_group.add_command(
    _command(
        "install",
        "Install bundled Agent Skills into a project.",
        model_using=False,
        mutation=True,
    ),
)
skills_group.add_command(
    _command("validate", "Validate bundled or external Agent Skills.", model_using=False),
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
