"""``pdikit measure add`` and ``pdikit measure list`` commands."""

from __future__ import annotations

import sys
from io import StringIO
from pathlib import Path
from typing import TYPE_CHECKING

import click
from rich.console import Console
from rich.table import Table as RichTable

from pdikit.adapters.dax import LocalDaxAnalyzer
from pdikit.adapters.tmdl.discovery import discover_model
from pdikit.adapters.tmdl.store import LocalModelStore, rebuild_loaded_model
from pdikit.application.inspect import inspect_model
from pdikit.application.measure_updates import (
    MeasureDeleteRequest,
    MeasureUpdateRequest,
    delete_measure_plan,
    update_measure_plan,
    validate_measure_update_request,
)
from pdikit.application.measures import (
    MeasureAddRequest,
    add_measure_plan,
    list_measures,
)
from pdikit.application.mutation import execute_mutation
from pdikit.cli.base import PdikitCommand
from pdikit.cli.convert import to_contract_diagnostics
from pdikit.cli.render import (
    envelope_success,
    format_envelope_json,
    format_human_diagnostic,
)
from pdikit.contract import FileChangeSummary
from pdikit.contract import Plan as ContractPlan
from pdikit.contract import PlannedChange as ContractPlannedChange
from pdikit.contract import PlanTarget as ContractPlanTarget
from pdikit.errors import PdikitError

if TYPE_CHECKING:
    from pydantic import JsonValue

    from pdikit.application.measures import ListedMeasure
    from pdikit.application.mutation import MutationResult
    from pdikit.domain.change_plan import ChangePlan

__all__ = [
    "build_measure_list_payload",
    "measure_add_command",
    "measure_delete_command",
    "measure_list_command",
    "measure_update_command",
    "render_measure_list_human",
]

_SUMMARY_LIMIT = 60


def _plan_payload(plan: ChangePlan) -> ContractPlan:
    return ContractPlan(
        changes=[
            ContractPlannedChange(
                operation=change.operation,
                target=ContractPlanTarget(
                    kind=change.target.kind,
                    name=change.target.name.value,
                    table=change.target.table.value if change.target.table is not None else None,
                ),
                files=[
                    FileChangeSummary(path=str(file.document_id), summary=file.summary)
                    for file in change.files
                ],
                before=change.before,
                after=change.after,
            )
            for change in plan.changes
        ],
        diagnostics=to_contract_diagnostics(plan.diagnostics),
    )


def _raise_failure(result: MutationResult) -> None:
    if result.failure_code is None:
        return
    diagnostics = to_contract_diagnostics(result.new_errors)
    warnings = to_contract_diagnostics(result.warnings)
    raise PdikitError(
        code=result.failure_code,
        message=result.failure_message or "The mutation could not be applied.",
        hint=result.failure_hint,
        diagnostics=diagnostics or (),
        warnings=warnings,
    )


def _render_plan_human(result: MutationResult) -> str:
    plan = result.plan
    if not plan.changes:
        lines = ["Plan: no changes"]
    else:
        lines = []
        for change in plan.changes:
            lines.append(f"Plan: {change.operation}")
            for file in change.files:
                lines.append(f"  {file.document_id}: {file.summary}")
            if change.before is not None:
                lines.append(f"  before: {change.before}")
            if change.after is not None:
                lines.append(f"  after: {change.after}")
    if not result.applied:
        lines.append("Applied: no (dry run)")
    elif result.changed_files:
        lines.append("Applied: " + ", ".join(str(item) for item in result.changed_files))
    else:
        lines.append("Applied: no changes")
    return "\n".join(lines)


def _emit_mutation_success(command: str, result: MutationResult, *, json_output: bool) -> None:
    payload: dict[str, JsonValue] = {
        "plan": _plan_payload(result.plan).model_dump(mode="json"),
        "applied": result.applied,
        "changed_files": [str(item) for item in result.changed_files],
    }
    warning_models = to_contract_diagnostics(result.warnings)
    if json_output:
        envelope = envelope_success(command, payload, warnings=warning_models)
        click.echo(format_envelope_json(envelope))
        return
    for warning in warning_models:
        click.echo(format_human_diagnostic(warning), err=True)
    click.echo(_render_plan_human(result))


def _read_expression_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise PdikitError(
            code="io.read-failed",
            message="Failed to read the expression file.",
            hint="Check that the expression file exists and is valid UTF-8 text.",
            details={"document": path.name},
        ) from exc


def _read_expression_source(expression_file: Path) -> str:
    if str(expression_file) == "-":
        text: object = sys.stdin.read()
        return text if isinstance(text, str) else str(text)
    return _read_expression_file(expression_file)


def _resolve_optional_expression(
    expression: str | None,
    expression_file: Path | None,
) -> str | None:
    if expression is not None and expression_file is not None:
        raise PdikitError(
            code="cli.usage.conflicting-options",
            message="Options --expression and --expression-file are mutually exclusive.",
            hint="Provide only one of --expression or --expression-file.",
        )
    if expression is not None:
        return expression
    if expression_file is None:
        return None
    return _read_expression_source(expression_file)


def _resolve_expression(expression: str | None, expression_file: Path | None) -> str:
    resolved = _resolve_optional_expression(expression, expression_file)
    if resolved is None:
        raise PdikitError(
            code="cli.usage.missing-option",
            message="Missing required option '--expression' or '--expression-file'.",
            hint="Provide the measure expression with --expression or --expression-file.",
        )
    return resolved


def _measure_add(  # noqa: PLR0913 - CLI options are passed through explicitly
    *,
    model_path: Path | None,
    table_name: str,
    measure_name: str,
    expression: str | None,
    expression_file: Path | None,
    format_string: str | None,
    display_folder: str | None,
    description: str | None,
    is_hidden: bool,
    dry_run: bool,
    json_output: bool,
) -> None:
    if table_name == "" or measure_name == "":
        raise PdikitError(
            code="cli.usage.invalid-value",
            message="Table and measure names must not be empty.",
            hint="Provide non-empty values for --table and --name.",
        )
    resolved_expression = _resolve_expression(expression, expression_file)
    request = MeasureAddRequest(
        table=table_name,
        name=measure_name,
        expression=resolved_expression,
        format_string=format_string,
        display_folder=display_folder,
        description=description,
        is_hidden=is_hidden,
    )
    result = execute_mutation(
        model_path,
        cwd=Path.cwd(),
        store=LocalModelStore(),
        locate_model=discover_model,
        analyzer=LocalDaxAnalyzer(),
        rebuild_model=rebuild_loaded_model,
        build_plan=lambda loaded, baseline: add_measure_plan(loaded, baseline, request),
        dry_run=dry_run,
    )
    _raise_failure(result)
    _emit_mutation_success("measure add", result, json_output=json_output)


def _expression_summary(expression: str | None) -> str:
    if expression is None:
        return ""
    collapsed = " ".join(expression.split())
    if len(collapsed) <= _SUMMARY_LIMIT:
        return collapsed
    return collapsed[: _SUMMARY_LIMIT - 3] + "..."


def build_measure_list_payload(
    measures: tuple[ListedMeasure, ...],
    *,
    table_name: str | None,
) -> dict[str, JsonValue]:
    """Build the deterministic JSON payload for ``measure list``."""
    return {
        "table": table_name,
        "measures": [
            {
                "table": measure.table.value,
                "name": measure.name.value,
                "expression": measure.expression,
            }
            for measure in measures
        ],
    }


def render_measure_list_human(
    measures: tuple[ListedMeasure, ...],
) -> str:
    """Render a Rich table of measure names and truncated expression summaries."""
    table = RichTable(title="Measures")
    table.add_column("Table")
    table.add_column("Name")
    table.add_column("Expression")
    for measure in measures:
        table.add_row(
            measure.table.value,
            measure.name.value,
            _expression_summary(measure.expression),
        )
    buffer = StringIO()
    console = Console(
        file=buffer,
        force_terminal=False,
        color_system=None,
        no_color=True,
        width=200,
        soft_wrap=False,
    )
    console.print(table)
    return buffer.getvalue()


def _measure_list(
    model_path: Path | None,
    *,
    table_name: str | None,
    json_output: bool,
) -> None:
    if table_name == "":
        raise PdikitError(
            code="cli.usage.invalid-value",
            message="The --table filter must not be empty.",
            hint="Omit --table to list all tables or provide a non-empty table name.",
        )
    inspection = inspect_model(
        model_path,
        cwd=Path.cwd(),
        store=LocalModelStore(),
        locate_model=discover_model,
    )
    if inspection.errors:
        raise PdikitError(
            code="validation.failed",
            message=f"Model has {len(inspection.errors)} error(s).",
            hint="Fix the errors and run 'pdikit measure list' again.",
            diagnostics=to_contract_diagnostics(inspection.errors),
            warnings=to_contract_diagnostics(inspection.warnings),
        )
    measures = list_measures(inspection.loaded, table_name=table_name)
    warning_models = to_contract_diagnostics(inspection.warnings)
    canonical_table = table_name
    if table_name is not None and measures:
        canonical_table = measures[0].table.value
    if json_output:
        payload = build_measure_list_payload(measures, table_name=canonical_table)
        envelope = envelope_success("measure list", payload, warnings=warning_models)
        click.echo(format_envelope_json(envelope))
        return
    for warning in warning_models:
        click.echo(format_human_diagnostic(warning), err=True)
    click.echo(render_measure_list_human(measures).rstrip("\n"))


@click.command(
    name="add",
    cls=PdikitCommand,
    help="Add a measure to an existing table.",
)
@click.option("--table", "table_name", required=True, help="Target table name.")
@click.option("--name", "measure_name", required=True, help="New measure name.")
@click.option("--expression", "expression", default=None, help="DAX measure expression.")
@click.option(
    "--expression-file",
    "expression_file",
    type=click.Path(path_type=Path),
    default=None,
    help="Read the DAX expression from a file, or - for stdin.",
)
@click.option("--format-string", default=None, help="Canonical formatString property.")
@click.option("--display-folder", default=None, help="Canonical displayFolder property.")
@click.option("--description", default=None, help="Description block text.")
@click.option("--is-hidden/--no-is-hidden", default=None, help="Set the isHidden flag.")
@click.option("--dry-run", is_flag=True, help="Return the change plan without modifying files.")
@click.option(
    "--model",
    "model_path",
    type=click.Path(path_type=Path),
    help="Path to a semantic model folder, definition folder, or model.tmdl file.",
)
@click.option("--json", "json_output", is_flag=True, help="Emit a JSON envelope on stdout.")
def measure_add_command(  # noqa: PLR0913 - Click command signature matches CLI options
    *,
    table_name: str,
    measure_name: str,
    expression: str | None,
    expression_file: Path | None,
    format_string: str | None,
    display_folder: str | None,
    description: str | None,
    is_hidden: bool | None,
    dry_run: bool,
    model_path: Path | None,
    json_output: bool,
) -> None:
    """Run ``pdikit measure add``."""
    _measure_add(
        model_path=model_path,
        table_name=table_name,
        measure_name=measure_name,
        expression=expression,
        expression_file=expression_file,
        format_string=format_string,
        display_folder=display_folder,
        description=description,
        is_hidden=bool(is_hidden),
        dry_run=dry_run,
        json_output=json_output,
    )


@click.command(
    name="list",
    cls=PdikitCommand,
    help="List measures in the model or a single table.",
)
@click.option("--table", "table_name", default=None, help="Optional table filter.")
@click.option(
    "--model",
    "model_path",
    type=click.Path(path_type=Path),
    help="Path to a semantic model folder, definition folder, or model.tmdl file.",
)
@click.option("--json", "json_output", is_flag=True, help="Emit a JSON envelope on stdout.")
def measure_list_command(
    *,
    table_name: str | None,
    model_path: Path | None,
    json_output: bool,
) -> None:
    """Run ``pdikit measure list``."""
    _measure_list(model_path, table_name=table_name, json_output=json_output)


def _measure_update(  # noqa: PLR0913 - CLI options are passed through explicitly
    *,
    model_path: Path | None,
    table_name: str,
    measure_name: str,
    expression: str | None,
    expression_file: Path | None,
    format_string: str | None,
    display_folder: str | None,
    description: str | None,
    is_hidden: bool | None,
    clear_fields: tuple[str, ...],
    dry_run: bool,
    json_output: bool,
) -> None:
    resolved_expression = _resolve_optional_expression(expression, expression_file)
    request = MeasureUpdateRequest(
        table=table_name,
        name=measure_name,
        expression=resolved_expression,
        format_string=format_string,
        display_folder=display_folder,
        description=description,
        is_hidden=is_hidden,
        clear=clear_fields,
    )
    validate_measure_update_request(request)
    result = execute_mutation(
        model_path,
        cwd=Path.cwd(),
        store=LocalModelStore(),
        locate_model=discover_model,
        analyzer=LocalDaxAnalyzer(),
        rebuild_model=rebuild_loaded_model,
        build_plan=lambda loaded, baseline: update_measure_plan(loaded, baseline, request),
        dry_run=dry_run,
    )
    _raise_failure(result)
    _emit_mutation_success("measure update", result, json_output=json_output)


def _measure_delete(
    *,
    model_path: Path | None,
    table_name: str,
    measure_name: str,
    dry_run: bool,
    json_output: bool,
) -> None:
    if table_name == "" or measure_name == "":
        raise PdikitError(
            code="cli.usage.invalid-value",
            message="Table and measure names must not be empty.",
            hint="Provide non-empty values for --table and --name.",
        )
    request = MeasureDeleteRequest(table=table_name, name=measure_name)
    result = execute_mutation(
        model_path,
        cwd=Path.cwd(),
        store=LocalModelStore(),
        locate_model=discover_model,
        analyzer=LocalDaxAnalyzer(),
        rebuild_model=rebuild_loaded_model,
        build_plan=lambda loaded, baseline: delete_measure_plan(loaded, baseline, request),
        dry_run=dry_run,
    )
    _raise_failure(result)
    _emit_mutation_success("measure delete", result, json_output=json_output)


@click.command(
    name="update",
    cls=PdikitCommand,
    help="Partially update an existing measure.",
)
@click.option("--table", "table_name", required=True, help="Target table name.")
@click.option("--name", "measure_name", required=True, help="Target measure name.")
@click.option("--expression", "expression", default=None, help="Replacement DAX expression.")
@click.option(
    "--expression-file",
    "expression_file",
    type=click.Path(path_type=Path),
    default=None,
    help="Read the replacement DAX expression from a file, or - for stdin.",
)
@click.option("--format-string", default=None, help="Canonical formatString property.")
@click.option("--display-folder", default=None, help="Canonical displayFolder property.")
@click.option("--description", default=None, help="Description block text.")
@click.option("--is-hidden/--no-is-hidden", default=None, help="Set or unset the isHidden flag.")
@click.option(
    "--clear",
    "clear_fields",
    multiple=True,
    help=(
        "Clear one field (repeatable): expression, format-string, "
        "display-folder, description, is-hidden."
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
def measure_update_command(  # noqa: PLR0913 - Click command signature matches CLI options
    *,
    table_name: str,
    measure_name: str,
    expression: str | None,
    expression_file: Path | None,
    format_string: str | None,
    display_folder: str | None,
    description: str | None,
    is_hidden: bool | None,
    clear_fields: tuple[str, ...],
    dry_run: bool,
    model_path: Path | None,
    json_output: bool,
) -> None:
    """Run ``pdikit measure update``."""
    _measure_update(
        model_path=model_path,
        table_name=table_name,
        measure_name=measure_name,
        expression=expression,
        expression_file=expression_file,
        format_string=format_string,
        display_folder=display_folder,
        description=description,
        is_hidden=is_hidden,
        clear_fields=clear_fields,
        dry_run=dry_run,
        json_output=json_output,
    )


@click.command(
    name="delete",
    cls=PdikitCommand,
    help="Delete an existing measure.",
)
@click.option("--table", "table_name", required=True, help="Target table name.")
@click.option("--name", "measure_name", required=True, help="Target measure name.")
@click.option("--dry-run", is_flag=True, help="Return the change plan without modifying files.")
@click.option(
    "--model",
    "model_path",
    type=click.Path(path_type=Path),
    help="Path to a semantic model folder, definition folder, or model.tmdl file.",
)
@click.option("--json", "json_output", is_flag=True, help="Emit a JSON envelope on stdout.")
def measure_delete_command(
    *,
    table_name: str,
    measure_name: str,
    dry_run: bool,
    model_path: Path | None,
    json_output: bool,
) -> None:
    """Run ``pdikit measure delete``."""
    _measure_delete(
        model_path=model_path,
        table_name=table_name,
        measure_name=measure_name,
        dry_run=dry_run,
        json_output=json_output,
    )
