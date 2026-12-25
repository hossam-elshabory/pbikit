"""Shared measure-expression analysis loop for application use cases."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from pbikit.domain.dax import build_source_map, iter_measure_analysis_targets
from pbikit.ports.dax_analyzer import DaxRequest

if TYPE_CHECKING:
    from pbikit.domain.dax import DaxAnalysis, DaxAnalysisTarget, DaxModelIndex
    from pbikit.domain.snapshot import Snapshot
    from pbikit.domain.values import DocumentId
    from pbikit.ports.dax_analyzer import DaxAnalyzer

__all__ = ["MeasureAnalysis", "analyze_measure_targets"]


@dataclass(frozen=True, slots=True)
class MeasureAnalysis:
    """One measure analysis target paired with its analyzer result."""

    target: DaxAnalysisTarget
    analysis: DaxAnalysis


def analyze_measure_targets(
    snapshot: Snapshot,
    analyzer: DaxAnalyzer,
    *,
    index: DaxModelIndex,
    suppressed_documents: frozenset[DocumentId] = frozenset(),
) -> tuple[MeasureAnalysis, ...]:
    """Analyze each eligible measure expression against one shared model index."""
    results: list[MeasureAnalysis] = []
    for target in iter_measure_analysis_targets(
        snapshot,
        suppressed_documents=suppressed_documents,
    ):
        analysis = analyzer.analyze(
            DaxRequest(
                expression=target.expression.value,
                index=index,
                current_table=target.current_table,
                source_map=build_source_map(target.document, target.expression),
            )
        )
        results.append(MeasureAnalysis(target=target, analysis=analysis))
    return tuple(results)
