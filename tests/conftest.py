"""Shared test fixtures for skills content and filesystem helpers."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path
    from types import ModuleType

LOCKED_DESCRIPTIONS = {
    "pbikit": (
        "Author a local Power BI TMDL semantic model with the pbikit CLI: locate and inspect "
        "the model, plan edits, apply, and validate. Routes to the measure-authoring, "
        "model-editing, and model-validation skills and states the shared dry-run, JSON, and "
        "exit-code contract."
    ),
    "pbikit-measure-authoring": (
        "Add, update, or delete DAX measures in a pbikit semantic model: author expressions, "
        "format strings, descriptions, and display folders, then validate measure references."
    ),
    "pbikit-model-editing": (
        "Add, update, or delete tables, columns, and relationships in a pbikit semantic model, "
        "including data types, sort-by columns, cardinality, and model.tmdl ref synchronization."
    ),
    "pbikit-model-validation": (
        "Validate a pbikit semantic model, interpret TMDL and DAX diagnostics, fix hard errors "
        "and advisory warnings, and confirm a clean validation result."
    ),
}
COMPATIBILITY = "Requires the pbikit CLI on PATH; operates offline on local TMDL semantic models."


def _write_skill(
    root: Path,
    *,
    skill_md: str | None = None,
    frontmatter: str | None = None,
    body: str = "# Skill\n\nBody text.\n",
    files: dict[str, str] | None = None,
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    if skill_md is None:
        if frontmatter is None:
            frontmatter = (
                "---\n"
                f"name: {root.name}\n"
                "description: Valid skill description.\n"
                "license: MIT\n"
                "---\n"
            )
        skill_md = frontmatter + body
    (root / "SKILL.md").write_text(skill_md, encoding="utf-8", newline="\n")
    for relative, content in (files or {}).items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
    return root


@pytest.fixture
def locked_descriptions() -> dict[str, str]:
    """Return the locked bundled skill descriptions."""
    return dict(LOCKED_DESCRIPTIONS)


@pytest.fixture
def write_skill() -> Callable[..., Path]:
    """Return the shared skill-directory writer helper."""
    return _write_skill


@pytest.fixture
def use_bundled_root(
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[[ModuleType, Path], None]:
    """Point a skills module's bundled resource lookup at a temporary root."""

    def configure(module: ModuleType, root: Path) -> None:
        monkeypatch.setattr(module, "files", lambda _package: root)

    return configure
