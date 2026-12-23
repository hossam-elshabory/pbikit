"""Typed change-plan values shared by application use cases and the store port."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from pdikit.domain.diagnostics import Diagnostic
    from pdikit.domain.values import DocumentId, ObjectName

__all__ = [
    "ChangePlan",
    "CommitResult",
    "FileChange",
    "PlanTarget",
    "PlannedChange",
]


@dataclass(frozen=True, slots=True)
class PlanTarget:
    """The semantic-model object a planned change targets."""

    kind: str
    name: ObjectName
    table: ObjectName | None = None


@dataclass(frozen=True, slots=True)
class FileChange:
    """One full-file text replacement or document deletion for safe commit."""

    document_id: DocumentId
    path: Path
    original_hash: str | None
    new_text: str
    summary: str
    has_bom: bool = False
    is_deletion: bool = False


@dataclass(frozen=True, slots=True)
class PlannedChange:
    """One logical edit with its target, file effects, and before/after summary."""

    operation: str
    target: PlanTarget
    files: tuple[FileChange, ...] = ()
    before: str | None = None
    after: str | None = None


@dataclass(frozen=True, slots=True)
class ChangePlan:
    """An ordered set of planned edits and the resulting file changes."""

    changes: tuple[PlannedChange, ...] = ()
    diagnostics: tuple[Diagnostic, ...] = ()

    @property
    def file_changes(self) -> tuple[FileChange, ...]:
        """Return all file changes in planned-change order."""
        return tuple(change for planned in self.changes for change in planned.files)

    @property
    def is_empty(self) -> bool:
        """Return whether the plan contains no changes at all."""
        return not self.changes


@dataclass(frozen=True, slots=True)
class CommitResult:
    """The model-relative documents changed by an atomic commit."""

    changed_files: tuple[DocumentId, ...] = ()
