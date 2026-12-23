"""Render the JSON envelope and human diagnostics for the CLI boundary."""

from __future__ import annotations

from collections.abc import Mapping
from io import StringIO
from typing import TYPE_CHECKING

from pydantic import BaseModel, JsonValue
from rich.console import Console

from pdikit.contract import Diagnostic, Envelope, Error

if TYPE_CHECKING:
    from collections.abc import Sequence

    from rich.table import Table as RichTable

__all__ = [
    "envelope_failure",
    "envelope_success",
    "format_envelope_json",
    "format_human_diagnostic",
    "format_human_error",
    "pluralize",
    "render_rich",
]

_RICH_WIDTH = 400


def _to_json_value(value: object) -> JsonValue:
    if isinstance(value, BaseModel):
        return _to_json_value(value.model_dump(mode="json"))
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Mapping):
        return {str(key): _to_json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_json_value(item) for item in value]
    msg = f"value is not JSON-serializable: {type(value).__name__}"
    raise TypeError(msg)


def envelope_success(
    command: str | None,
    data: object = None,
    warnings: Sequence[Diagnostic] = (),
) -> Envelope:
    """Build a successful JSON envelope with warning diagnostics."""
    return Envelope(
        command=command,
        ok=True,
        data=_to_json_value(data),
        warnings=tuple(warnings),
    )


def envelope_failure(
    command: str | None,
    error: Error,
    warnings: Sequence[Diagnostic] = (),
) -> Envelope:
    """Build a failed JSON envelope carrying one error object."""
    return Envelope(
        command=command,
        ok=False,
        data=None,
        warnings=tuple(warnings),
        error=error,
    )


def format_envelope_json(envelope: Envelope) -> str:
    """Serialize an envelope as one deterministic JSON object."""
    return envelope.model_dump_json(indent=2)


def _format_location_lines(location_file: str, line: int, column: int) -> str:
    return f"at {location_file}:{line}:{column}"


def format_human_diagnostic(diagnostic: Diagnostic) -> str:
    """Format one diagnostic as ``severity[id]: message`` plus hint and location."""
    lines = [f"{diagnostic.severity}[{diagnostic.id}]: {diagnostic.message}"]
    if diagnostic.hint is not None:
        lines.append(f"hint: {diagnostic.hint}")
    if diagnostic.location is not None:
        lines.append(
            _format_location_lines(
                diagnostic.location.file,
                diagnostic.location.start.line,
                diagnostic.location.start.column,
            )
        )
    return "\n".join(lines)


def format_human_error(error: Error) -> str:
    """Format a failed outcome with its code, hint, location, and diagnostics."""
    lines = [f"error[{error.code}]: {error.message}"]
    if error.hint is not None:
        lines.append(f"hint: {error.hint}")
    if error.location is not None:
        lines.append(
            _format_location_lines(
                error.location.file,
                error.location.start.line,
                error.location.start.column,
            )
        )
    if error.diagnostics is not None and len(error.diagnostics) > 0:
        lines.extend(format_human_diagnostic(diagnostic) for diagnostic in error.diagnostics)
    return "\n".join(lines)


def pluralize(count: int, singular: str, plural: str) -> str:
    """Return the singular or plural noun for a count."""
    return singular if count == 1 else plural


def render_rich(renderables: Sequence[RichTable | str]) -> str:
    """Render Rich tables or text deterministically without terminal control."""
    buffer = StringIO()
    console = Console(
        file=buffer,
        force_terminal=False,
        color_system=None,
        no_color=True,
        width=_RICH_WIDTH,
        soft_wrap=False,
    )
    for renderable in renderables:
        console.print(renderable)
    return buffer.getvalue()
