"""The model inspection use case: locate, load, and classify diagnostics."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from pbikit.domain.values import Severity

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from pbikit.domain.diagnostics import Diagnostic
    from pbikit.ports.model_store import LoadedModel, ModelLocation, ModelStore

__all__ = ["LocateModel", "ModelInspection", "inspect_model"]

type LocateModel = Callable[[Path | None, Path], ModelLocation]


@dataclass(frozen=True, slots=True)
class ModelInspection:
    """A loaded model split into hard errors and advisory warnings."""

    loaded: LoadedModel
    errors: tuple[Diagnostic, ...]
    warnings: tuple[Diagnostic, ...]


def inspect_model(
    model_path: Path | None,
    *,
    cwd: Path,
    store: ModelStore,
    locate_model: LocateModel,
) -> ModelInspection:
    """Resolve the model location, load it, and split load diagnostics by severity."""
    location = locate_model(model_path, cwd)
    loaded = store.load(location)
    errors = tuple(
        diagnostic for diagnostic in loaded.diagnostics if diagnostic.severity is Severity.ERROR
    )
    warnings = tuple(
        diagnostic for diagnostic in loaded.diagnostics if diagnostic.severity is Severity.WARNING
    )
    return ModelInspection(loaded=loaded, errors=errors, warnings=warnings)
