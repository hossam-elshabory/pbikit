"""Model-location discovery and the explicit ``--model`` path forms."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from pdikit.errors import PdikitError
from pdikit.ports.model_store import ModelLocation

if TYPE_CHECKING:
    from collections.abc import Iterator

__all__ = ["discover_model"]

_PRUNED_DIRECTORY_NAMES = frozenset({".git", ".venv", "node_modules", ".pbi", "TMDLScripts"})
_MISSING_LOCATION = "model.invalid-location"
_MISSING_DEFINITION = "model.missing-definition"
_NOT_FOUND = "model.not-found"
_AMBIGUOUS = "model.ambiguous-location"

_LOCATION_HINT = (
    "Pass --model PATH with a semantic-model folder, a definition folder, or a model.tmdl file."
)


def _invalid_location(message: str) -> PdikitError:
    return PdikitError(code=_MISSING_LOCATION, message=message, hint=_LOCATION_HINT)


def _missing_definition() -> PdikitError:
    return PdikitError(
        code=_MISSING_DEFINITION,
        message="The model definition is missing model.tmdl.",
        hint=_LOCATION_HINT,
    )


def _resolve_explicit(model_path: Path, cwd: Path) -> ModelLocation:
    path = model_path if model_path.is_absolute() else cwd / model_path
    try:
        path = path.resolve()
    except OSError as exc:
        msg = "The model path could not be resolved."
        raise _invalid_location(msg) from exc
    if not path.exists():
        msg = "The model path does not exist."
        raise _invalid_location(msg)
    if path.is_file():
        if path.name != "model.tmdl":
            msg = "A model file must be named model.tmdl or live under a model folder."
            raise _invalid_location(msg)
        return ModelLocation(model_file=path, definition_dir=path.parent)
    if not path.is_dir():
        msg = "The model path is not a file or directory."
        raise _invalid_location(msg)
    direct_model = path / "model.tmdl"
    if direct_model.is_file():
        resolved = direct_model.resolve()
        return ModelLocation(model_file=resolved, definition_dir=resolved.parent)
    nested_model = path / "definition" / "model.tmdl"
    if nested_model.is_file():
        resolved = nested_model.resolve()
        return ModelLocation(model_file=resolved, definition_dir=resolved.parent)
    if (
        (path / "definition").is_dir()
        or path.name == "definition"
        or path.name.endswith(".SemanticModel")
    ):
        raise _missing_definition()
    msg = "The model path is not a semantic-model folder, definition folder, or model.tmdl file."
    raise _invalid_location(msg)


def _iter_candidates(base: Path) -> Iterator[Path]:
    stack = [base]
    while stack:
        directory = stack.pop()
        try:
            entries = sorted(directory.iterdir(), key=lambda entry: entry.name.casefold())
        except OSError:
            continue
        subdirectories: list[Path] = []
        for entry in entries:
            if entry.is_dir() and not entry.is_symlink():
                if entry.name in _PRUNED_DIRECTORY_NAMES or entry.name.startswith("."):
                    continue
                subdirectories.append(entry)
            elif entry.is_file() and entry.name == "model.tmdl":
                yield entry
        stack.extend(reversed(subdirectories))


def _discover_from_cwd(base: Path) -> ModelLocation:
    candidates: set[Path] = {candidate.resolve() for candidate in _iter_candidates(base)}
    ordered = sorted(candidates, key=lambda path: path.as_posix())
    if not ordered:
        raise PdikitError(
            code=_NOT_FOUND,
            message="No semantic model was found under the current directory.",
            hint=_LOCATION_HINT,
        )
    if len(ordered) > 1:
        raise PdikitError(
            code=_AMBIGUOUS,
            message="Multiple semantic models were found under the current directory.",
            hint="Pass --model PATH to choose one semantic model.",
        )
    model_file = ordered[0]
    return ModelLocation(model_file=model_file, definition_dir=model_file.parent)


def discover_model(
    model_path: Path | None,
    cwd: Path | None = None,
) -> ModelLocation:
    """Resolve an explicit model path or search cwd downward for one model."""
    working_directory = (cwd if cwd is not None else Path.cwd()).resolve()
    if model_path is not None:
        return _resolve_explicit(model_path, working_directory)
    return _discover_from_cwd(working_directory)
