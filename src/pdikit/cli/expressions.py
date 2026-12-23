"""Shared CLI helpers for reading DAX expressions from flags, files, and stdin."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

from pdikit.errors import PdikitError

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["resolve_expression", "resolve_optional_expression"]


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


def resolve_optional_expression(
    expression: str | None,
    expression_file: Path | None,
) -> str | None:
    """Resolve at most one of ``--expression`` and ``--expression-file``."""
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


def resolve_expression(expression: str | None, expression_file: Path | None) -> str:
    """Resolve a required expression from ``--expression`` or ``--expression-file``."""
    resolved = resolve_optional_expression(expression, expression_file)
    if resolved is None:
        raise PdikitError(
            code="cli.usage.missing-option",
            message="Missing required option '--expression' or '--expression-file'.",
            hint="Provide the expression with --expression or --expression-file.",
        )
    return resolved
