"""Convert domain diagnostics into the stable Pydantic JSON boundary models."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pbikit.contract import Diagnostic as ContractDiagnostic
from pbikit.contract import Location, Position

if TYPE_CHECKING:
    from collections.abc import Iterable

    from pbikit.domain.diagnostics import DetailValue, Diagnostic
    from pbikit.domain.values import SourceRef

__all__ = ["to_contract_diagnostic", "to_contract_diagnostics", "to_location"]


def to_location(source: SourceRef) -> Location:
    """Convert a domain source span into its JSON boundary location."""
    return Location(
        file=str(source.document),
        start=Position(
            line=source.start_line,
            column=source.start_column,
            offset=source.start,
        ),
        end=Position(
            line=source.end_line,
            column=source.end_column,
            offset=source.end,
        ),
    )


def _details(details: tuple[tuple[str, DetailValue], ...]) -> dict[str, DetailValue] | None:
    if not details:
        return None
    return dict(details)


def to_contract_diagnostic(diagnostic: Diagnostic) -> ContractDiagnostic:
    """Convert one domain diagnostic to the complete contract shape."""
    return ContractDiagnostic(
        id=diagnostic.id,
        severity=diagnostic.severity.value,
        message=diagnostic.message,
        hint=diagnostic.hint,
        details=_details(diagnostic.details),
        location=to_location(diagnostic.source) if diagnostic.source is not None else None,
    )


def to_contract_diagnostics(
    diagnostics: Iterable[Diagnostic],
) -> tuple[ContractDiagnostic, ...]:
    """Convert an ordered diagnostic sequence for an envelope."""
    return tuple(to_contract_diagnostic(diagnostic) for diagnostic in diagnostics)
