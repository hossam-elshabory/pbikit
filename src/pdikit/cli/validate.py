"""``pdikit model validate`` command and validation JSON payload."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import click

from pdikit.adapters.dax import LocalDaxAnalyzer
from pdikit.adapters.tmdl.discovery import discover_model
from pdikit.adapters.tmdl.store import LocalModelStore
from pdikit.application.validate import validate_model
from pdikit.cli.base import PdikitCommand
from pdikit.cli.convert import to_contract_diagnostics
from pdikit.cli.render import (
    envelope_success,
    format_envelope_json,
    format_human_diagnostic,
)
from pdikit.errors import PdikitError

if TYPE_CHECKING:
    from pydantic import JsonValue

__all__ = ["build_validate_payload", "validate_command"]

_VALIDATE_COMMAND = "model validate"


def _plural(count: int, singular: str, plural: str) -> str:
    return singular if count == 1 else plural


def _failure_summary(error_count: int) -> str:
    noun = _plural(error_count, "error", "errors")
    return f"Validation failed with {error_count} {noun}."


def build_validate_payload(warning_count: int) -> dict[str, JsonValue]:
    """Build the deterministic JSON ``data`` payload for ``model validate``."""
    return {
        "valid": True,
        "error_count": 0,
        "warning_count": warning_count,
    }


def _success_summary(warning_count: int) -> str:
    noun = _plural(warning_count, "warning", "warnings")
    return f"Validation passed: 0 errors, {warning_count} {noun}."


def _validate(model_path: Path | None, *, json_output: bool) -> None:
    validation = validate_model(
        model_path,
        cwd=Path.cwd(),
        store=LocalModelStore(),
        locate_model=discover_model,
        analyzer=LocalDaxAnalyzer(),
    )
    warning_models = to_contract_diagnostics(validation.warnings)
    if validation.errors:
        raise PdikitError(
            code="validation.failed",
            message=_failure_summary(len(validation.errors)),
            hint="Fix the errors and run 'pdikit model validate' again.",
            diagnostics=to_contract_diagnostics(validation.errors),
            warnings=warning_models,
        )
    if json_output:
        payload = build_validate_payload(len(validation.warnings))
        envelope = envelope_success(_VALIDATE_COMMAND, payload, warnings=warning_models)
        click.echo(format_envelope_json(envelope))
        return
    for warning in warning_models:
        click.echo(format_human_diagnostic(warning), err=True)
    click.echo(_success_summary(len(validation.warnings)))


@click.command(
    name="validate",
    cls=PdikitCommand,
    help="Validate TMDL structure and DAX measure expressions.",
)
@click.option(
    "--model",
    "model_path",
    type=click.Path(path_type=Path),
    help="Path to a semantic model folder, definition folder, or model.tmdl file.",
)
@click.option("--json", "json_output", is_flag=True, help="Emit a JSON envelope on stdout.")
def validate_command(
    *,
    model_path: Path | None,
    json_output: bool,
) -> None:
    """Run ``pdikit model validate``."""
    _validate(model_path, json_output=json_output)
