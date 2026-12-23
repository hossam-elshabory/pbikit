"""Shared JSON and human rendering for mutation command results."""

from __future__ import annotations

from typing import TYPE_CHECKING

import click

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
    from collections.abc import Sequence

    from pydantic import JsonValue

    from pdikit.application.mutation import MutationResult
    from pdikit.domain.change_plan import ChangePlan
    from pdikit.domain.values import DocumentId

__all__ = [
    "MUTATION_PAYLOAD_KEYS",
    "build_mutation_payload",
    "build_plan_result_payload",
    "emit_mutation_success",
    "plan_payload",
    "raise_mutation_failure",
    "render_change_plan_human",
    "render_plan_human",
]

MUTATION_PAYLOAD_KEYS = ("plan", "applied", "changed_files")


def plan_payload(plan: ChangePlan) -> ContractPlan:
    """Convert an internal change plan into its stable JSON contract model."""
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


def raise_mutation_failure(result: MutationResult) -> None:
    """Raise one canonical command failure for a refused mutation result."""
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


def render_change_plan_human(
    plan: ChangePlan,
    *,
    applied: bool,
    changed_files: Sequence[DocumentId],
    dry_run: bool,
) -> str:
    """Render a deterministic human-readable change plan summary."""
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
    if dry_run:
        lines.append("Applied: no (dry run)")
    elif applied and changed_files:
        lines.append("Applied: " + ", ".join(str(item) for item in changed_files))
    else:
        lines.append("Applied: no changes")
    return "\n".join(lines)


def render_plan_human(result: MutationResult) -> str:
    """Render a deterministic human-readable plan summary."""
    return render_change_plan_human(
        result.plan,
        applied=result.applied,
        changed_files=result.changed_files,
        dry_run=not result.applied,
    )


def build_plan_result_payload(
    plan: ChangePlan,
    *,
    applied: bool,
    changed_files: Sequence[DocumentId],
) -> dict[str, JsonValue]:
    """Build the deterministic JSON ``data`` payload for a plan-based mutation."""
    return {
        "plan": plan_payload(plan).model_dump(mode="json"),
        "applied": applied,
        "changed_files": [str(item) for item in changed_files],
    }


def build_mutation_payload(result: MutationResult) -> dict[str, JsonValue]:
    """Build the deterministic JSON ``data`` payload for a successful mutation."""
    return build_plan_result_payload(
        result.plan,
        applied=result.applied,
        changed_files=result.changed_files,
    )


def emit_mutation_success(command: str, result: MutationResult, *, json_output: bool) -> None:
    """Emit the successful JSON envelope or human plan summary and warnings."""
    payload = build_mutation_payload(result)
    warning_models = to_contract_diagnostics(result.warnings)
    if json_output:
        envelope = envelope_success(command, payload, warnings=warning_models)
        click.echo(format_envelope_json(envelope))
        return
    for warning in warning_models:
        click.echo(format_human_diagnostic(warning), err=True)
    click.echo(render_plan_human(result))
