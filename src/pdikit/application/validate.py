"""The model validation use case: locate, load, validate, and classify diagnostics."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from pdikit.domain.dax import DaxAnalysis, build_model_index, build_source_map
from pdikit.domain.diagnostics import HARD_PARSER_DIAGNOSTIC_IDS, order_diagnostics
from pdikit.domain.rules import validate_snapshot
from pdikit.domain.values import Severity
from pdikit.ports.dax_analyzer import DaxRequest

if TYPE_CHECKING:
    from pathlib import Path

    from pdikit.application.inspect import LocateModel
    from pdikit.domain.diagnostics import Diagnostic
    from pdikit.domain.values import DocumentId
    from pdikit.ports.dax_analyzer import DaxAnalyzer
    from pdikit.ports.model_store import LoadedModel, ModelStore

__all__ = ["ModelValidation", "validate_model"]


@dataclass(frozen=True, slots=True)
class ModelValidation:
    """A loaded model with its ordered error and warning diagnostics."""

    loaded: LoadedModel
    diagnostics: tuple[Diagnostic, ...]
    errors: tuple[Diagnostic, ...]
    warnings: tuple[Diagnostic, ...]


def _suppressed_documents(diagnostics: tuple[Diagnostic, ...]) -> frozenset[DocumentId]:
    return frozenset(
        diagnostic.source.document
        for diagnostic in diagnostics
        if diagnostic.severity is Severity.ERROR
        and diagnostic.id in HARD_PARSER_DIAGNOSTIC_IDS
        and diagnostic.source is not None
    )


def _analyze_measures(
    loaded: LoadedModel,
    analyzer: DaxAnalyzer,
    *,
    suppressed_documents: frozenset[DocumentId],
) -> tuple[Diagnostic, ...]:
    documents = {document.document_id: document for document in loaded.documents}
    index = build_model_index(loaded.snapshot, is_complete=not suppressed_documents)
    collected: list[Diagnostic] = []
    for table in loaded.snapshot.tables:
        for measure in table.measures:
            expression = measure.expression
            if expression is None or expression.is_empty:
                continue
            if expression.raw_span.document in suppressed_documents:
                continue
            document = documents.get(expression.raw_span.document)
            if document is None:
                continue
            analysis: DaxAnalysis = analyzer.analyze(
                DaxRequest(
                    expression=expression.value,
                    index=index,
                    current_table=table.name,
                    source_map=build_source_map(document, expression),
                )
            )
            collected.extend(analysis.diagnostics)
    return tuple(collected)


def validate_model(
    model_path: Path | None,
    *,
    cwd: Path,
    store: ModelStore,
    locate_model: LocateModel,
    analyzer: DaxAnalyzer | None = None,
) -> ModelValidation:
    """Resolve, load, and validate a model without writing to disk."""
    location = locate_model(model_path, cwd)
    loaded = store.load(location)
    suppressed_documents = _suppressed_documents(loaded.diagnostics)
    rule_diagnostics = validate_snapshot(
        loaded.snapshot,
        suppressed_documents=suppressed_documents,
    )
    dax_diagnostics = (
        _analyze_measures(loaded, analyzer, suppressed_documents=suppressed_documents)
        if analyzer is not None
        else ()
    )
    diagnostics = order_diagnostics(
        (*loaded.diagnostics, *rule_diagnostics, *dax_diagnostics),
        loaded.snapshot.document_ids,
    )
    errors = tuple(
        diagnostic for diagnostic in diagnostics if diagnostic.severity is Severity.ERROR
    )
    warnings = tuple(
        diagnostic for diagnostic in diagnostics if diagnostic.severity is Severity.WARNING
    )
    return ModelValidation(
        loaded=loaded,
        diagnostics=diagnostics,
        errors=errors,
        warnings=warnings,
    )
