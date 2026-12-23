"""Location-first diagnostic ordering and deduplication."""

from __future__ import annotations

from pbikit.domain.diagnostics import Diagnostic, order_diagnostics
from pbikit.domain.values import DocumentId, Severity, SourceRef

MODEL = DocumentId("model.tmdl")
TABLE = DocumentId("tables/T.tmdl")


def _source(document: DocumentId, start: int, end: int) -> SourceRef:
    return SourceRef(
        document=document,
        start=start,
        end=end,
        start_line=1,
        start_column=start + 1,
        end_line=1,
        end_column=end + 1,
    )


def _diagnostic(
    diagnostic_id: str,
    *,
    severity: Severity,
    message: str,
    source: SourceRef | None = None,
    hint: str | None = None,
) -> Diagnostic:
    return Diagnostic(
        id=diagnostic_id,
        severity=severity,
        message=message,
        hint=hint,
        source=source,
    )


def test_order_is_location_first_never_severity_first_across_documents() -> None:
    warning_in_first_doc = _diagnostic(
        "model.dangling-ref",
        severity=Severity.WARNING,
        message="warning first",
        source=_source(MODEL, 20, 30),
    )
    error_in_second_doc = _diagnostic(
        "tmdl.duplicate-property",
        severity=Severity.ERROR,
        message="error later",
        source=_source(TABLE, 1, 5),
    )
    ordered = order_diagnostics(
        [error_in_second_doc, warning_in_first_doc],
        (MODEL, TABLE),
    )
    assert [diagnostic.message for diagnostic in ordered] == [
        "warning first",
        "error later",
    ]


def test_order_sorts_same_offset_by_rule_id_then_message_then_nonlocated() -> None:
    located_b = _diagnostic(
        "table.no-columns",
        severity=Severity.WARNING,
        message="b",
        source=_source(MODEL, 5, 8),
    )
    located_a = _diagnostic(
        "model.orphan-file",
        severity=Severity.WARNING,
        message="a",
        source=_source(MODEL, 5, 8),
    )
    located_same_id_z = _diagnostic(
        "model.orphan-file",
        severity=Severity.WARNING,
        message="z",
        source=_source(MODEL, 5, 8),
    )
    nonlocated = _diagnostic(
        "validation.failed",
        severity=Severity.ERROR,
        message="no location",
    )
    ordered = order_diagnostics(
        [nonlocated, located_b, located_same_id_z, located_a],
        (MODEL,),
    )
    assert [diagnostic.message for diagnostic in ordered] == ["a", "z", "b", "no location"]


def test_order_deduplicates_by_id_location_and_message_across_documents() -> None:
    model_source = _source(MODEL, 3, 8)
    table_source = _source(TABLE, 10, 20)
    first_model = _diagnostic(
        "model.dangling-ref",
        severity=Severity.WARNING,
        message="duplicate model",
        source=model_source,
        hint="first hint",
    )
    duplicate_model = _diagnostic(
        "model.dangling-ref",
        severity=Severity.WARNING,
        message="duplicate model",
        source=_source(MODEL, 3, 8),
        hint="second hint",
    )
    first_table = _diagnostic(
        "measure.empty-expression",
        severity=Severity.WARNING,
        message="duplicate",
        source=table_source,
        hint="first hint",
    )
    duplicate_table = _diagnostic(
        "measure.empty-expression",
        severity=Severity.WARNING,
        message="duplicate",
        source=_source(TABLE, 10, 20),
        hint="second hint",
    )
    different_message = _diagnostic(
        "measure.empty-expression",
        severity=Severity.WARNING,
        message="different",
        source=table_source,
    )
    ordered = order_diagnostics(
        [different_message, first_table, duplicate_table, first_model, duplicate_model],
        (MODEL, TABLE),
    )
    assert len(ordered) == 3
    assert [diagnostic.message for diagnostic in ordered] == [
        "duplicate model",
        "different",
        "duplicate",
    ]
    assert ordered[0].hint == "first hint"
    assert ordered[2].hint == "first hint"
