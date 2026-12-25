"""DAX analysis value objects shared by the port, adapters, and validation."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

from pbikit.domain.values import DocumentId, ExpressionForm, ObjectName, SourceRef

if TYPE_CHECKING:
    from pbikit.domain.diagnostics import Diagnostic
    from pbikit.domain.document import TmdlDocument
    from pbikit.domain.snapshot import Snapshot
    from pbikit.domain.values import Expression

__all__ = [
    "DaxAnalysis",
    "DaxAnalysisTarget",
    "DaxArgument",
    "DaxIndexCompleteness",
    "DaxModelIndex",
    "DaxReference",
    "DaxReferenceKind",
    "DaxSourceLine",
    "DaxSourceMap",
    "DaxTableIndex",
    "DaxToken",
    "DaxTokenKind",
    "build_model_index",
    "build_source_map",
    "build_validation_index",
    "is_effectively_empty_dax",
    "iter_measure_analysis_targets",
]


class DaxTokenKind(StrEnum):
    """The lexical category of one DAX token."""

    WHITESPACE = "whitespace"
    COMMENT = "comment"
    IDENTIFIER = "identifier"
    KEYWORD = "keyword"
    NUMBER = "number"
    STRING = "string"
    TABLE = "table"
    BRACKET = "bracket"
    DATE_LITERAL = "date-literal"
    OPERATOR = "operator"
    PUNCTUATION = "punctuation"


class DaxReferenceKind(StrEnum):
    """The kind of reference extracted from a DAX expression."""

    TABLE = "table"
    QUALIFIED_MEMBER = "qualified-member"
    UNQUALIFIED_MEMBER = "unqualified-member"
    VARIABLE = "variable"
    VARIABLE_DECLARATION = "variable-declaration"
    CALL = "call"


@dataclass(frozen=True, slots=True)
class DaxToken:
    """One lexed token with both local offsets and mapped source location."""

    kind: DaxTokenKind
    raw: str
    value: str
    start: int
    end: int
    source: SourceRef


@dataclass(frozen=True, slots=True)
class DaxArgument:
    """One balanced argument span of a function call."""

    start: int
    end: int
    source: SourceRef


@dataclass(frozen=True, slots=True)
class DaxReference:
    """A table, member, variable, or call extracted from an expression."""

    kind: DaxReferenceKind
    raw: str
    start: int
    end: int
    source: SourceRef
    name: ObjectName | None = None
    table: ObjectName | None = None
    arguments: tuple[DaxArgument, ...] = ()


@dataclass(frozen=True, slots=True)
class DaxTableIndex:
    """A read-only table and its columns for DAX reference resolution."""

    name: ObjectName
    columns: tuple[ObjectName, ...]
    _columns_by_key: dict[str, ObjectName] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        # Derived lookup index over columns; declaration order stays in ``columns``.
        by_key: dict[str, ObjectName] = {}
        for column in self.columns:
            by_key.setdefault(column.key, column)
        object.__setattr__(self, "_columns_by_key", by_key)

    def column(self, name: ObjectName) -> ObjectName | None:
        """Return the matching column case-insensitively, if present."""
        return self._columns_by_key.get(name.key)


class DaxIndexCompleteness(StrEnum):
    """Whether a model index covers all loaded documents without parse failures."""

    COMPLETE = "complete"
    PARTIAL = "partial"


@dataclass(frozen=True, slots=True)
class DaxModelIndex:
    """The read-only reference index derived from a model snapshot."""

    tables: tuple[DaxTableIndex, ...]
    measures: tuple[ObjectName, ...]
    completeness: DaxIndexCompleteness = DaxIndexCompleteness.COMPLETE
    _tables_by_key: dict[str, DaxTableIndex] = field(init=False, repr=False, compare=False)
    _measures_by_key: dict[str, tuple[ObjectName, ...]] = field(
        init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        # Derived lookup indexes; declaration order stays in ``tables`` and ``measures``.
        tables_by_key: dict[str, DaxTableIndex] = {}
        for table in self.tables:
            tables_by_key.setdefault(table.name.key, table)
        grouped: dict[str, list[ObjectName]] = {}
        for measure in self.measures:
            grouped.setdefault(measure.key, []).append(measure)
        object.__setattr__(self, "_tables_by_key", tables_by_key)
        object.__setattr__(
            self, "_measures_by_key", {key: tuple(items) for key, items in grouped.items()}
        )

    @property
    def is_complete(self) -> bool:
        """Return whether the index can drive hard unknown-table/member errors."""
        return self.completeness is DaxIndexCompleteness.COMPLETE

    def table(self, name: ObjectName) -> DaxTableIndex | None:
        """Return the matching table case-insensitively, if present."""
        return self._tables_by_key.get(name.key)

    def measures_named(self, name: ObjectName) -> tuple[ObjectName, ...]:
        """Return every model measure matching ``name`` case-insensitively."""
        return self._measures_by_key.get(name.key, ())


@dataclass(frozen=True, slots=True)
class DaxSourceLine:
    """Mapping for one expression-value line back to absolute TMDL offsets."""

    value_start: int
    value_end: int
    source_start: int
    line: int
    column: int


@dataclass(frozen=True, slots=True)
class DaxAnalysisTarget:
    """One existing measure expression paired with its document, table, and name."""

    document: TmdlDocument
    expression: Expression
    current_table: ObjectName
    measure_name: ObjectName


@dataclass(frozen=True, slots=True)
class DaxSourceMap:
    """Maps expression-local offsets to absolute TMDL source references."""

    document: DocumentId
    lines: tuple[DaxSourceLine, ...]
    value_length: int
    fallback: SourceRef

    def _position(self, offset: int) -> tuple[int, int, int]:
        if not self.lines:
            return self.fallback.start_line, self.fallback.start_column, self.fallback.start
        clamped = max(0, min(offset, self.value_length))
        index = (
            bisect_right(
                self.lines,
                clamped,
                key=lambda line: line.value_start,
            )
            - 1
        )
        line = self.lines[max(0, index)]
        if clamped > line.value_end and index + 1 < len(self.lines):
            line = self.lines[index + 1]
        delta = clamped - line.value_start
        return line.line, line.column + delta, line.source_start + delta

    def span(self, start: int, end: int) -> SourceRef:
        """Map a half-open local span to an absolute TMDL ``SourceRef``."""
        start_line, start_column, start_offset = self._position(start)
        clamped_end = max(start, end)
        end_line, end_column, end_offset = self._position(clamped_end)
        if end_offset < start_offset:
            end_line, end_column, end_offset = start_line, start_column, start_offset
        return SourceRef(
            document=self.document,
            start=start_offset,
            end=end_offset,
            start_line=start_line,
            start_column=start_column,
            end_line=end_line,
            end_column=end_column,
        )


@dataclass(frozen=True, slots=True)
class DaxAnalysis:
    """Tokens, references, and shared diagnostics returned by ``DaxAnalyzer``."""

    tokens: tuple[DaxToken, ...] = ()
    references: tuple[DaxReference, ...] = ()
    diagnostics: tuple[Diagnostic, ...] = ()


def build_model_index(
    snapshot: Snapshot,
    *,
    completeness: DaxIndexCompleteness = DaxIndexCompleteness.COMPLETE,
) -> DaxModelIndex:
    """Build the read-only DAX reference index from a snapshot."""
    tables = tuple(
        DaxTableIndex(
            name=table.name,
            columns=tuple(column.name for column in table.columns),
        )
        for table in snapshot.tables
    )
    measures = tuple(measure.name for table in snapshot.tables for measure in table.measures)
    return DaxModelIndex(tables=tables, measures=measures, completeness=completeness)


def is_effectively_empty_dax(text: str) -> bool:
    """Return whether DAX text contains only whitespace and closed comments."""
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char.isspace():
            index += 1
            continue
        if text.startswith("//", index) or text.startswith("--", index):
            index += 2
            while index < length and text[index] not in "\r\n\u0085\u2028\u2029":
                index += 1
            continue
        if text.startswith("/*", index):
            close = text.find("*/", index + 2)
            if close < 0:
                return False
            index = close + 2
            continue
        return False
    return True


def iter_measure_analysis_targets(
    snapshot: Snapshot,
    *,
    suppressed_documents: frozenset[DocumentId] = frozenset(),
) -> tuple[DaxAnalysisTarget, ...]:
    """Select existing non-empty measure expressions eligible for DAX analysis."""
    documents = {document.document_id: document for document in snapshot.documents}
    targets: list[DaxAnalysisTarget] = []
    for table in snapshot.tables:
        for measure in table.measures:
            expression = measure.expression
            if expression is None or is_effectively_empty_dax(expression.value):
                continue
            if expression.raw_span.document in suppressed_documents:
                continue
            document = documents[expression.raw_span.document]
            targets.append(
                DaxAnalysisTarget(
                    document=document,
                    expression=expression,
                    current_table=table.name,
                    measure_name=measure.name,
                )
            )
    return tuple(targets)


def build_validation_index(
    snapshot: Snapshot,
    *,
    suppressed_documents: frozenset[DocumentId] = frozenset(),
) -> DaxModelIndex:
    """Build the validation index, marking the model partial when syntax failed."""
    completeness = (
        DaxIndexCompleteness.PARTIAL if suppressed_documents else DaxIndexCompleteness.COMPLETE
    )
    return build_model_index(snapshot, completeness=completeness)


def build_source_map(document: TmdlDocument, expression: Expression) -> DaxSourceMap:
    """Build a source map for one parsed TMDL expression value."""
    if expression.form is ExpressionForm.INLINE:
        line = DaxSourceLine(
            value_start=0,
            value_end=len(expression.value),
            source_start=expression.raw_span.start,
            line=expression.raw_span.start_line,
            column=expression.raw_span.start_column,
        )
        return DaxSourceMap(
            document=document.document_id,
            lines=(line,),
            value_length=len(expression.value),
            fallback=expression.raw_span,
        )
    if expression.form is ExpressionForm.INDENTED:
        lines = _indented_source_lines(document, expression)
    else:
        lines = _fenced_source_lines(document, expression)
    return DaxSourceMap(
        document=document.document_id,
        lines=lines,
        value_length=len(expression.value),
        fallback=expression.raw_span,
    )


def _line_index(document: TmdlDocument, offset: int) -> int:
    for index, line in enumerate(document.lines):
        if line.start <= offset <= line.content_end:
            return index
    return max(0, len(document.lines) - 1)


def _indented_source_lines(
    document: TmdlDocument,
    expression: Expression,
) -> tuple[DaxSourceLine, ...]:
    if not document.lines:
        return ()
    start_index = _line_index(document, expression.raw_span.start)
    end_index = _line_index(document, expression.raw_span.end)
    body = tuple(enumerate(document.lines))[start_index : end_index + 1]
    semantic_lines = expression.value.split("\n")
    mapped: list[DaxSourceLine] = []
    value_offset = 0
    for (index, line), semantic in zip(body, semantic_lines, strict=False):
        raw = document.text[line.start : line.content_end]
        prefix = 0 if raw.strip() == "" else max(0, len(raw) - len(semantic))
        mapped.append(
            DaxSourceLine(
                value_start=value_offset,
                value_end=value_offset + len(semantic),
                source_start=line.start + prefix,
                line=index + 1,
                column=prefix + 1,
            )
        )
        value_offset += len(semantic) + 1
    return tuple(mapped)


def _fenced_source_lines(
    document: TmdlDocument,
    expression: Expression,
) -> tuple[DaxSourceLine, ...]:
    if not document.lines:
        return ()
    opening_index = _line_index(document, expression.raw_span.start)
    closing_index = _find_closing_fence(document, opening_index, expression.raw_span.end)
    close_indent = document.lines[closing_index].indent if closing_index is not None else ""
    if closing_index is None:
        end_index = _line_index(document, expression.raw_span.end)
        body_end = end_index + 1
    else:
        body_end = closing_index
    body = tuple(enumerate(document.lines))[opening_index + 1 : body_end]
    if not body:
        return ()
    semantic_lines = expression.value.split("\n")
    mapped: list[DaxSourceLine] = []
    value_offset = 0
    for (index, line), semantic in zip(body, semantic_lines, strict=False):
        raw = document.text[line.start : line.content_end]
        prefix = len(close_indent) if close_indent and raw.startswith(close_indent) else 0
        mapped.append(
            DaxSourceLine(
                value_start=value_offset,
                value_end=value_offset + len(semantic),
                source_start=line.start + prefix,
                line=index + 1,
                column=prefix + 1,
            )
        )
        value_offset += len(semantic) + 1
    return tuple(mapped)


def _find_closing_fence(document: TmdlDocument, opening_index: int, end: int) -> int | None:
    for index in range(opening_index + 1, len(document.lines)):
        line = document.lines[index]
        if line.start > end:
            break
        stripped = document.text[line.start : line.content_end].strip()
        if stripped.startswith("```") and line.content_end <= end:
            return index
    return None
