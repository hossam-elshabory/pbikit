"""The one shared diagnostic value and its deterministic ordering."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from pbikit.domain.values import DocumentId, Severity, SourceRef

__all__ = [
    "HARD_PARSER_DIAGNOSTIC_IDS",
    "DetailValue",
    "Diagnostic",
    "order_diagnostics",
]

type DetailValue = str | int | float | bool | None

HARD_PARSER_DIAGNOSTIC_IDS: frozenset[str] = frozenset(
    {
        "tmdl.syntax.unclosed-quote",
        "tmdl.syntax.unclosed-fence",
        "tmdl.syntax.unclosed-expression",
        "tmdl.syntax.bad-indent",
        "tmdl.syntax.mixed-indentation",
        "tmdl.encoding.unsupported",
    }
)


@dataclass(frozen=True, slots=True)
class Diagnostic:
    """A parser, domain-rule, or analyzer finding with optional location."""

    id: str
    severity: Severity
    message: str
    hint: str | None = None
    source: SourceRef | None = None
    details: tuple[tuple[str, DetailValue], ...] = ()
    related_sources: tuple[SourceRef, ...] = ()

    def details_dict(self) -> dict[str, DetailValue] | None:
        """Return detail fields as a JSON-ready mapping, or ``None`` when empty."""
        if not self.details:
            return None
        return dict(self.details)


def _dedupe_key(diagnostic: Diagnostic) -> tuple[object, ...]:
    if diagnostic.source is None:
        location: tuple[object, ...] = (None,)
    else:
        source = diagnostic.source
        location = (
            str(source.document),
            source.start,
            source.end,
            source.start_line,
            source.start_column,
            source.end_line,
            source.end_column,
        )
    return (diagnostic.id, location, diagnostic.message)


def order_diagnostics(
    diagnostics: Iterable[Diagnostic],
    document_order: Sequence[DocumentId],
) -> tuple[Diagnostic, ...]:
    """Deduplicate and sort diagnostics location-first in document order."""
    order = {document_id: index for index, document_id in enumerate(document_order)}
    unique: dict[tuple[object, ...], Diagnostic] = {}
    for diagnostic in diagnostics:
        unique.setdefault(_dedupe_key(diagnostic), diagnostic)

    def sort_key(diagnostic: Diagnostic) -> tuple[object, ...]:
        source = diagnostic.source
        if source is None:
            return (1, 0, 0, diagnostic.id, diagnostic.message)
        return (
            0,
            order.get(source.document, len(order)),
            source.start,
            diagnostic.id,
            diagnostic.message,
        )

    return tuple(sorted(unique.values(), key=sort_key))
