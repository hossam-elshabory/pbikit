"""Typed ModelStore port for loading a local TMDL semantic model."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from pdikit.domain.change_plan import ChangePlan, CommitResult

if TYPE_CHECKING:
    from pathlib import Path

    from pdikit.domain.diagnostics import Diagnostic
    from pdikit.domain.document import TmdlDocument
    from pdikit.domain.snapshot import Snapshot

__all__ = ["ChangePlan", "CommitResult", "LoadedModel", "ModelLocation", "ModelStore"]


@dataclass(frozen=True, slots=True)
class ModelLocation:
    """Resolved on-disk entry point for one semantic model."""

    model_file: Path
    definition_dir: Path

    def __post_init__(self) -> None:
        if self.model_file.name != "model.tmdl":
            msg = "model location must point at a model.tmdl file"
            raise ValueError(msg)
        if self.definition_dir != self.model_file.parent:
            msg = "definition_dir must be the parent directory of model_file"
            raise ValueError(msg)


@dataclass(frozen=True, slots=True)
class LoadedModel:
    """All parsed documents, the merged snapshot, and load diagnostics."""

    location: ModelLocation
    documents: tuple[TmdlDocument, ...]
    snapshot: Snapshot
    diagnostics: tuple[Diagnostic, ...]


class ModelStore(Protocol):
    """The port through which pdikit loads and commits a local semantic model."""

    def load(self, location: ModelLocation) -> LoadedModel:
        """Load all model documents and return a best-effort snapshot."""
        ...

    def commit(self, plan: ChangePlan) -> CommitResult:
        """Commit all file changes in ``plan`` atomically or fail closed."""
        ...
