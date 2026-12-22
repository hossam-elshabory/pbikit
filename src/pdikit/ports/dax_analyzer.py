"""The typed DaxAnalyzer port for offline DAX measure-expression analysis."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from pdikit.domain.dax import DaxAnalysis, DaxModelIndex, DaxSourceMap
    from pdikit.domain.values import ObjectName

__all__ = ["DaxAnalyzer", "DaxRequest"]


@dataclass(frozen=True, slots=True)
class DaxRequest:
    """Expression text, read-only model index, current table, and source map."""

    expression: str
    index: DaxModelIndex
    current_table: ObjectName
    source_map: DaxSourceMap


class DaxAnalyzer(Protocol):
    """The port that analyses one measure expression offline and statically."""

    def analyze(self, request: DaxRequest) -> DaxAnalysis:
        """Return tokens, references, and diagnostics for one expression."""
        ...
