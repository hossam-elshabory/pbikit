"""The model validation use case: locate, load, validate, and classify diagnostics."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from pdikit.domain.diagnostics import order_diagnostics
from pdikit.domain.rules import validate_snapshot
from pdikit.domain.values import Severity

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from pdikit.domain.diagnostics import Diagnostic
    from pdikit.ports.model_store import LoadedModel, ModelLocation, ModelStore

__all__ = ["ModelValidation", "validate_model"]

type LocateModel = Callable[[Path | None, Path], ModelLocation]

_HARD_PARSER_PREFIXES = ("tmdl.syntax.", "tmdl.encoding.")


@dataclass(frozen=True, slots=True)
class ModelValidation:
    """A loaded model with its ordered error and warning diagnostics."""

    loaded: LoadedModel
    diagnostics: tuple[Diagnostic, ...]
    errors: tuple[Diagnostic, ...]
    warnings: tuple[Diagnostic, ...]


def _has_hard_parser_error(diagnostics: tuple[Diagnostic, ...]) -> bool:
    return any(
        diagnostic.severity is Severity.ERROR and diagnostic.id.startswith(_HARD_PARSER_PREFIXES)
        for diagnostic in diagnostics
    )


def validate_model(
    model_path: Path | None,
    *,
    cwd: Path,
    store: ModelStore,
    locate_model: LocateModel,
) -> ModelValidation:
    """Resolve, load, and validate a model without writing to disk."""
    location = locate_model(model_path, cwd)
    loaded = store.load(location)
    rule_diagnostics: tuple[Diagnostic, ...] = ()
    if not _has_hard_parser_error(loaded.diagnostics):
        rule_diagnostics = validate_snapshot(loaded.snapshot)
    diagnostics = order_diagnostics(
        (*loaded.diagnostics, *rule_diagnostics),
        loaded.snapshot.document_ids,
    )
    errors = tuple(
        diagnostic for diagnostic in diagnostics if diagnostic.severity is Severity.ERROR
    )
    warnings = tuple(
        diagnostic for diagnostic in diagnostics if diagnostic.severity is Severity.WARNING
    )
    return ModelValidation(
        loaded=loaded,
        diagnostics=diagnostics,
        errors=errors,
        warnings=warnings,
    )
