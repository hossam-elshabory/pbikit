"""The shared mutation pipeline: load, plan, validate in memory, then commit or dry-run."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from pdikit.application.validate import validate_loaded_model
from pdikit.domain.change_plan import ChangePlan
from pdikit.domain.diagnostics import Diagnostic, order_diagnostics
from pdikit.domain.values import Severity

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from pdikit.application.inspect import LocateModel
    from pdikit.domain.change_plan import FileChange
    from pdikit.domain.values import DocumentId
    from pdikit.ports.dax_analyzer import DaxAnalyzer
    from pdikit.ports.model_store import LoadedModel, ModelStore

__all__ = [
    "BuildPlan",
    "MutationResult",
    "PlanRefusedError",
    "RebuildModel",
    "execute_mutation",
]

type BuildPlan = Callable[[LoadedModel, tuple[Diagnostic, ...]], ChangePlan]
type RebuildModel = Callable[[LoadedModel, tuple[FileChange, ...]], LoadedModel]


@dataclass(slots=True)
class PlanRefusedError(Exception):
    """A fail-closed planning refusal carrying domain diagnostics."""

    code: str
    message: str
    hint: str
    diagnostics: tuple[Diagnostic, ...] = ()
    warnings: tuple[Diagnostic, ...] = ()

    def __post_init__(self) -> None:
        Exception.__init__(self, self.message)


@dataclass(frozen=True, slots=True)
class MutationResult:
    """Outcome of validating and optionally committing one mutation plan."""

    plan: ChangePlan
    applied: bool
    changed_files: tuple[DocumentId, ...]
    warnings: tuple[Diagnostic, ...]
    new_errors: tuple[Diagnostic, ...]
    document_ids: tuple[DocumentId, ...]
    failure_code: str | None = None
    failure_message: str | None = None
    failure_hint: str | None = None


def _error_key(diagnostic: Diagnostic) -> tuple[str, str, str | None]:
    document = str(diagnostic.source.document) if diagnostic.source is not None else None
    return (diagnostic.id, diagnostic.message, document)


def _downgrade(diagnostic: Diagnostic) -> Diagnostic:
    details = (*diagnostic.details, ("original_severity", "error"))
    return replace(diagnostic, severity=Severity.WARNING, details=details)


def _classify_result_diagnostics(
    baseline_errors: tuple[Diagnostic, ...],
    result_diagnostics: tuple[Diagnostic, ...],
) -> tuple[tuple[Diagnostic, ...], tuple[Diagnostic, ...]]:
    remaining = Counter(_error_key(diagnostic) for diagnostic in baseline_errors)
    warnings: list[Diagnostic] = []
    new_errors: list[Diagnostic] = []
    for diagnostic in result_diagnostics:
        if diagnostic.severity is Severity.WARNING:
            warnings.append(diagnostic)
            continue
        key = _error_key(diagnostic)
        if remaining[key] > 0:
            remaining[key] -= 1
            warnings.append(_downgrade(diagnostic))
        else:
            new_errors.append(diagnostic)
    return tuple(warnings), tuple(new_errors)


def _hard_load_errors(loaded: LoadedModel) -> tuple[Diagnostic, ...]:
    return tuple(
        diagnostic for diagnostic in loaded.diagnostics if diagnostic.severity is Severity.ERROR
    )


def _load_warnings(loaded: LoadedModel) -> tuple[Diagnostic, ...]:
    return tuple(
        diagnostic for diagnostic in loaded.diagnostics if diagnostic.severity is Severity.WARNING
    )


def execute_mutation(  # noqa: PLR0913 - explicit ports and options mirror the use case
    model_path: Path | None,
    *,
    cwd: Path,
    store: ModelStore,
    locate_model: LocateModel,
    analyzer: DaxAnalyzer,
    rebuild_model: RebuildModel,
    build_plan: BuildPlan,
    dry_run: bool,
) -> MutationResult:
    """Load, build a plan, validate the in-memory result, then commit unless dry-run."""
    location = locate_model(model_path, cwd)
    loaded = store.load(location)
    hard_errors = _hard_load_errors(loaded)
    if hard_errors:
        return MutationResult(
            plan=ChangePlan(),
            applied=False,
            changed_files=(),
            warnings=_load_warnings(loaded),
            new_errors=hard_errors,
            document_ids=loaded.snapshot.document_ids,
            failure_code="validation.failed",
            failure_message=f"Model has {len(hard_errors)} error(s) and cannot be edited.",
            failure_hint="Fix the syntax or encoding errors and retry the mutation.",
        )
    baseline_diagnostics = validate_loaded_model(loaded, analyzer)
    baseline_errors = tuple(
        diagnostic for diagnostic in baseline_diagnostics if diagnostic.severity is Severity.ERROR
    )
    try:
        plan = build_plan(loaded, baseline_errors)
    except PlanRefusedError as refusal:
        return MutationResult(
            plan=ChangePlan(),
            applied=False,
            changed_files=(),
            warnings=refusal.warnings,
            new_errors=refusal.diagnostics,
            document_ids=loaded.snapshot.document_ids,
            failure_code=refusal.code,
            failure_message=refusal.message,
            failure_hint=refusal.hint,
        )
    if plan.file_changes:
        rebuilt = rebuild_model(loaded, plan.file_changes)
        result_diagnostics = validate_loaded_model(rebuilt, analyzer)
        document_ids = rebuilt.snapshot.document_ids
    else:
        result_diagnostics = baseline_diagnostics
        document_ids = loaded.snapshot.document_ids
    warnings, new_errors = _classify_result_diagnostics(baseline_errors, result_diagnostics)
    warnings = order_diagnostics(warnings, document_ids)
    plan = replace(plan, diagnostics=warnings)
    if new_errors:
        noun = "error" if len(new_errors) == 1 else "errors"
        return MutationResult(
            plan=plan,
            applied=False,
            changed_files=(),
            warnings=warnings,
            new_errors=new_errors,
            document_ids=document_ids,
            failure_code="validation.failed",
            failure_message=f"Validation failed with {len(new_errors)} {noun}.",
            failure_hint="Fix the errors and retry the mutation.",
        )
    changed_files: tuple[DocumentId, ...] = ()
    if plan.file_changes and not dry_run:
        commit_result = store.commit(plan)
        changed_files = commit_result.changed_files
    return MutationResult(
        plan=plan,
        applied=not dry_run and bool(plan.file_changes),
        changed_files=changed_files,
        warnings=warnings,
        new_errors=(),
        document_ids=document_ids,
    )
