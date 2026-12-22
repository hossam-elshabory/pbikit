"""Hand-written DAX v1 analyzer: references, structural checks, and advisory lint."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from pdikit.adapters.dax.lexer import LexedToken, LexError, lex
from pdikit.domain.dax import (
    DaxAnalysis,
    DaxArgument,
    DaxReference,
    DaxReferenceKind,
    DaxToken,
    DaxTokenKind,
)
from pdikit.domain.diagnostics import Diagnostic
from pdikit.domain.values import ObjectName, Severity

if TYPE_CHECKING:
    from pdikit.domain.dax import DaxModelIndex, DaxSourceMap
    from pdikit.domain.values import SourceRef
    from pdikit.ports.dax_analyzer import DaxRequest

__all__ = ["LocalDaxAnalyzer"]

_TRIVIA = frozenset({DaxTokenKind.WHITESPACE, DaxTokenKind.COMMENT})
_ENUM_ARGUMENTS = frozenset(
    {
        "DAY",
        "MONTH",
        "QUARTER",
        "YEAR",
        "WEEK",
        "WEEKNUM",
        "ISO",
        "ASC",
        "DESC",
        "BOTH",
        "NONE",
        "INNER",
        "OUTER",
        "LEFT",
        "RIGHT",
        "FULL",
        "MATCHBY",
        "INTEGER",
        "DOUBLE",
        "STRING",
        "BOOLEAN",
        "CURRENCY",
        "DATETIME",
        "MEDIAN",
        "DEFAULT",
        "RELATED",
        "SKIP",
        "FIRST",
        "LAST",
    }
)
_TABLE_ARG_FUNCTIONS: dict[str, frozenset[int]] = {
    "COUNTROWS": frozenset({0}),
    "FILTER": frozenset({0}),
    "ALL": frozenset({0}),
    "ALLEXCEPT": frozenset({0}),
    "ALLSELECTED": frozenset({0}),
    "ALLNOBLANKROW": frozenset({0}),
    "VALUES": frozenset({0}),
    "DISTINCT": frozenset({0}),
    "RELATEDTABLE": frozenset({0}),
    "ADDCOLUMNS": frozenset({0}),
    "SELECTCOLUMNS": frozenset({0}),
    "SUMMARIZE": frozenset({0}),
    "SUMMARIZECOLUMNS": frozenset({0}),
    "GROUPBY": frozenset({0}),
    "SUMX": frozenset({0}),
    "AVERAGEX": frozenset({0}),
    "COUNTX": frozenset({0}),
    "MINX": frozenset({0}),
    "MAXX": frozenset({0}),
    "PRODUCTX": frozenset({0}),
    "CONCATENATEX": frozenset({0}),
    "RANKX": frozenset({0}),
    "CONTAINS": frozenset({0}),
    "CALCULATETABLE": frozenset({0}),
    "TOPN": frozenset({1}),
    "SAMPLE": frozenset({1}),
}
_AGGREGATORS = frozenset(
    {
        "SUM",
        "AVERAGE",
        "MIN",
        "MAX",
        "COUNT",
        "COUNTA",
        "DISTINCTCOUNT",
        "MEDIAN",
        "PRODUCT",
        "STDEV.P",
        "STDEV.S",
        "VAR.P",
        "VAR.S",
    }
)
_VOLATILE_FUNCTIONS = frozenset({"TODAY", "NOW", "UTCNOW", "UTCTODAY"})
_ITERATORS = frozenset({"SUMX", "AVERAGEX", "COUNTX", "MINX", "MAXX"})
_CALCULATE_FUNCTIONS = frozenset({"CALCULATE", "CALCULATETABLE"})
_MULTIPLE_IF_THRESHOLD = 3
_YEAR_LITERAL_LENGTH = 4


@dataclass(frozen=True, slots=True)
class _Arg:
    token_start: int
    token_end: int
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class _Call:
    name_raw: str
    name_key: str
    name_idx: int
    lparen_idx: int
    rparen_idx: int
    args: tuple[_Arg, ...]


@dataclass(frozen=True, slots=True)
class _VarDecl:
    name_raw: str
    name_key: str
    var_idx: int
    name_idx: int


@dataclass(frozen=True, slots=True)
class _Finding:
    diagnostic_id: str
    severity: Severity
    message: str
    hint: str
    start: int
    end: int


@dataclass(slots=True)
class _VarReturnState:
    seen_return: bool = False
    any_var: bool = False
    last_var_token: LexedToken | None = None


class LocalDaxAnalyzer:
    """Offline DAX v1 analyzer implementing the ``DaxAnalyzer`` port."""

    def analyze(self, request: DaxRequest) -> DaxAnalysis:
        """Analyze one measure expression and return mapped tokens and diagnostics."""
        lexed, lex_error = lex(request.expression)
        tokens = _map_tokens(lexed, request.source_map)
        if lex_error is not None:
            return DaxAnalysis(
                tokens=tokens,
                references=(),
                diagnostics=(_map_finding(_lex_finding(lex_error), request.source_map),),
            )
        significant = [token for token in lexed if token.kind not in _TRIVIA]
        if not significant:
            finding = _Finding(
                diagnostic_id="dax.syntax.empty-expression",
                severity=Severity.ERROR,
                message="Expression is empty.",
                hint="Provide a non-empty DAX expression.",
                start=0,
                end=len(request.expression),
            )
            return DaxAnalysis(
                tokens=tokens,
                references=(),
                diagnostics=(_map_finding(finding, request.source_map),),
            )
        state = _ExpressionState(significant, request)
        structural = state.structural_finding()
        if structural is not None:
            return DaxAnalysis(
                tokens=tokens,
                references=(),
                diagnostics=(_map_finding(structural, request.source_map),),
            )
        references, findings = state.analyze_references_and_lint()
        ordered = tuple(
            sorted(
                findings, key=lambda item: (item.start, item.end, item.diagnostic_id, item.message)
            )
        )
        return DaxAnalysis(
            tokens=tokens,
            references=references,
            diagnostics=tuple(_map_finding(finding, request.source_map) for finding in ordered),
        )


def _map_tokens(tokens: tuple[LexedToken, ...], source_map: DaxSourceMap) -> tuple[DaxToken, ...]:
    return tuple(
        DaxToken(
            kind=token.kind,
            raw=token.raw,
            value=token.value,
            start=token.start,
            end=token.end,
            source=source_map.span(token.start, token.end),
        )
        for token in tokens
    )


def _lex_finding(error: LexError) -> _Finding:
    return _Finding(
        diagnostic_id=error.diagnostic_id,
        severity=Severity.ERROR,
        message=error.message,
        hint=error.hint,
        start=error.start,
        end=error.end,
    )


def _map_finding(finding: _Finding, source_map: DaxSourceMap) -> Diagnostic:
    return Diagnostic(
        id=finding.diagnostic_id,
        severity=finding.severity,
        message=finding.message,
        hint=finding.hint,
        source=source_map.span(finding.start, finding.end),
    )


class _ExpressionState:
    """Precomputed token structure and reference/lint analysis for one expression."""

    def __init__(self, tokens: list[LexedToken], request: DaxRequest) -> None:
        self.tokens = tokens
        self.request = request
        self.index: DaxModelIndex = request.index
        self.depths, self.paths = _depths_and_paths(tokens)
        self.matches = _match_delimiters(tokens)
        self.calls = _extract_calls(tokens, self.matches)
        self.calls_by_name_idx = {call.name_idx: call for call in self.calls}
        self.var_decls = _extract_variables(tokens)
        self.var_decl_name_indices = {decl.name_idx for decl in self.var_decls}
        self.references: list[DaxReference] = []
        self.findings: list[_Finding] = []

    def structural_finding(self) -> _Finding | None:
        delimiter = self._delimiter_finding()
        if delimiter is not None:
            return delimiter
        return self._var_return_finding()

    def _delimiter_finding(self) -> _Finding | None:
        stack: list[tuple[str, int]] = []
        for index, token in enumerate(self.tokens):
            raw = token.raw
            if raw in {"(", "{"}:
                stack.append((raw, index))
                continue
            if raw not in {")", "}"}:
                continue
            expected = "(" if raw == ")" else "{"
            if not stack or stack[-1][0] != expected:
                line = self.request.source_map.span(token.start, token.end).start_line
                return _Finding(
                    diagnostic_id="dax.syntax.unbalanced-delimiter",
                    severity=Severity.ERROR,
                    message=f"Unmatched closing delimiter '{raw}' on line {line}.",
                    hint=f"Remove or match the unmatched '{raw}' delimiter on line {line}.",
                    start=token.start,
                    end=token.end,
                )
            stack.pop()
        if stack:
            opener, index = stack[0]
            token = self.tokens[index]
            closer = ")" if opener == "(" else "}"
            line = self.request.source_map.span(token.start, token.end).start_line
            return _Finding(
                diagnostic_id="dax.syntax.unbalanced-delimiter",
                severity=Severity.ERROR,
                message=f"Delimiter '{opener}' opened on line {line} is not closed.",
                hint=(
                    f"Add the matching closing delimiter '{closer}' for '{opener}' on line {line}."
                ),
                start=token.start,
                end=token.end,
            )
        return None

    def _var_return_finding(self) -> _Finding | None:
        top = [index for index, depth in enumerate(self.depths) if depth == 0]
        state = _VarReturnState()
        for position, index in enumerate(top):
            token = self.tokens[index]
            keyword = token.raw.upper() if token.kind is DaxTokenKind.KEYWORD else ""
            if (
                keyword in {"VAR", "RETURN"}
                and index + 1 < len(self.tokens)
                and self.tokens[index + 1].kind is DaxTokenKind.BRACKET
            ):
                continue
            if keyword == "RETURN":
                finding = self._return_finding(token, state)
            elif keyword == "VAR":
                finding = self._var_finding(index, token, top[position + 1 :], state)
            else:
                continue
            if finding is not None:
                return finding
        if state.any_var and not state.seen_return and state.last_var_token is not None:
            return _malformed_var_return(
                "VAR declaration is missing a RETURN clause.",
                "Add 'RETURN <expression>' after the VAR declarations.",
                state.last_var_token,
            )
        return None

    def _return_finding(self, token: LexedToken, state: _VarReturnState) -> _Finding | None:
        if state.seen_return:
            return _malformed_var_return(
                "Expression has multiple top-level RETURN clauses.",
                "Keep exactly one top-level RETURN clause.",
                token,
            )
        state.seen_return = True
        return None

    def _var_finding(
        self,
        index: int,
        token: LexedToken,
        remaining_top: list[int],
        state: _VarReturnState,
    ) -> _Finding | None:
        if state.seen_return:
            return _malformed_var_return(
                "VAR declaration appears after RETURN.",
                "Declare all VAR expressions before RETURN.",
                token,
            )
        state.any_var = True
        state.last_var_token = token
        return self._var_declaration_problem(index, token, remaining_top)

    def _var_declaration_problem(
        self,
        index: int,
        token: LexedToken,
        remaining_top: list[int],
    ) -> _Finding | None:
        if (
            index + 1 >= len(self.tokens)
            or self.tokens[index + 1].kind is not DaxTokenKind.IDENTIFIER
        ):
            return _malformed_var_return(
                "VAR declaration is missing a variable name.",
                "Use 'VAR <name> = <expression>' followed by 'RETURN <expression>'.",
                token,
            )
        if (
            index + 2 >= len(self.tokens)
            or self.tokens[index + 2].kind is not DaxTokenKind.OPERATOR
            or self.tokens[index + 2].raw != "="
        ):
            return _malformed_var_return(
                "VAR declaration is missing '='.",
                "Use 'VAR <name> = <expression>' followed by 'RETURN <expression>'.",
                token,
            )
        next_top = next((candidate for candidate in remaining_top if candidate > index + 2), None)
        if next_top is None:
            return _malformed_var_return(
                "VAR declaration is missing an initializer expression.",
                "Use 'VAR <name> = <expression>' followed by 'RETURN <expression>'.",
                token,
            )
        next_token = self.tokens[next_top]
        next_keyword = next_token.raw.upper() if next_token.kind is DaxTokenKind.KEYWORD else ""
        if next_keyword in {"VAR", "RETURN"}:
            return _malformed_var_return(
                "VAR declaration is missing an initializer expression.",
                "Use 'VAR <name> = <expression>' followed by 'RETURN <expression>'.",
                token,
            )
        return None

    def analyze_references_and_lint(self) -> tuple[tuple[DaxReference, ...], list[_Finding]]:
        consumed: set[int] = set(self.var_decl_name_indices)
        consumed.update(call.name_idx for call in self.calls)
        table_arg_indices = self._table_argument_indices()
        for index, token in enumerate(self.tokens):
            if index in consumed:
                continue
            self._visit_token(index, token, consumed, table_arg_indices)
        self.references.extend(self._call_references())
        self.references.extend(self._variable_declaration_references())
        self._lint(self.findings)
        ordered_refs = tuple(
            sorted(
                self.references,
                key=lambda item: (item.start, item.end, item.kind.value, item.raw),
            )
        )
        return ordered_refs, self.findings

    def _visit_token(
        self,
        index: int,
        token: LexedToken,
        consumed: set[int],
        table_arg_indices: frozenset[int],
    ) -> None:
        if token.kind is DaxTokenKind.BRACKET:
            self._unqualified_member(token, self.references, self.findings)
        elif token.kind is DaxTokenKind.TABLE:
            self._visit_table(index, token, consumed)
        elif token.kind is DaxTokenKind.KEYWORD:
            self._visit_keyword(index, token, consumed, table_arg_indices)
        elif token.kind is DaxTokenKind.IDENTIFIER:
            self._visit_identifier(index, token, consumed, table_arg_indices)

    def _visit_table(
        self,
        index: int,
        token: LexedToken,
        consumed: set[int],
    ) -> None:
        if _is_followed_by_bracket(self.tokens, index):
            consumed.add(index + 1)
            self._qualified_member(
                index,
                token,
                self.tokens[index + 1],
                self.references,
                self.findings,
            )
        else:
            self._quoted_table(token, self.references, self.findings)

    def _visit_keyword(
        self,
        index: int,
        token: LexedToken,
        consumed: set[int],
        table_arg_indices: frozenset[int],
    ) -> None:
        if _is_followed_by_bracket(self.tokens, index):
            consumed.add(index + 1)
            self._qualified_member(
                index,
                token,
                self.tokens[index + 1],
                self.references,
                self.findings,
            )
            return
        is_table_name = self.index.table(ObjectName(token.raw, raw=token.raw)) is not None
        if index in table_arg_indices or is_table_name:
            self._bare_identifier(
                index,
                token,
                table_arg_indices,
                self.references,
                self.findings,
            )

    def _visit_identifier(
        self,
        index: int,
        token: LexedToken,
        consumed: set[int],
        table_arg_indices: frozenset[int],
    ) -> None:
        if _is_followed_by_bracket(self.tokens, index):
            consumed.add(index + 1)
            self._qualified_member(
                index,
                token,
                self.tokens[index + 1],
                self.references,
                self.findings,
            )
            return
        if _is_followed_by_call(self.tokens, index):
            return
        self._bare_identifier(
            index,
            token,
            table_arg_indices,
            self.references,
            self.findings,
        )

    def _table_argument_indices(self) -> frozenset[int]:
        indices: set[int] = set()
        for call in self.calls:
            positions = _TABLE_ARG_FUNCTIONS.get(call.name_key.upper(), frozenset())
            for arg_index in positions:
                if arg_index >= len(call.args):
                    continue
                arg = call.args[arg_index]
                if arg.token_end - arg.token_start == 1:
                    indices.add(arg.token_start)
        return frozenset(indices)

    def _quoted_table(
        self,
        token: LexedToken,
        references: list[DaxReference],
        findings: list[_Finding],
    ) -> None:
        table_name = ObjectName(token.value, raw=token.raw)
        references.append(
            DaxReference(
                kind=DaxReferenceKind.TABLE,
                raw=token.raw,
                start=token.start,
                end=token.end,
                source=self.request.source_map.span(token.start, token.end),
                name=table_name,
            )
        )
        if self.index.table(table_name) is not None:
            return
        if self.index.is_complete:
            findings.append(
                _Finding(
                    diagnostic_id="dax.reference.unknown-table",
                    severity=Severity.ERROR,
                    message=f"Table '{token.value}' does not exist in the model.",
                    hint="Use an existing table name or declare the table in the model.",
                    start=token.start,
                    end=token.end,
                )
            )

    def _qualified_member(
        self,
        qualifier_index: int,
        qualifier: LexedToken,
        bracket: LexedToken,
        references: list[DaxReference],
        findings: list[_Finding],
    ) -> None:
        table_name = ObjectName(qualifier.value, raw=qualifier.raw)
        member_name = ObjectName(bracket.value, raw=bracket.raw)
        references.append(
            DaxReference(
                kind=DaxReferenceKind.QUALIFIED_MEMBER,
                raw=f"{qualifier.raw}{bracket.raw}",
                start=qualifier.start,
                end=bracket.end,
                source=self.request.source_map.span(qualifier.start, bracket.end),
                name=member_name,
                table=table_name,
            )
        )
        variable_decls = self._matching_variable_declarations(
            qualifier_index,
            qualifier.value.casefold(),
        )
        if variable_decls:
            findings.append(
                _Finding(
                    diagnostic_id="dax.reference.invalid-variable-column-ref",
                    severity=Severity.WARNING,
                    message=(
                        f"Table variable '{qualifier.value}' cannot be referenced "
                        "with column syntax."
                    ),
                    hint=(
                        f"Reference columns inside the table expression instead of "
                        f"'{qualifier.raw}{bracket.raw}'."
                    ),
                    start=qualifier.start,
                    end=bracket.end,
                )
            )
            return
        table = self.index.table(table_name)
        if table is None:
            if self.index.is_complete:
                findings.append(
                    _Finding(
                        diagnostic_id="dax.reference.unknown-table",
                        severity=Severity.ERROR,
                        message=f"Table '{qualifier.value}' does not exist in the model.",
                        hint="Use an existing table name or declare the table in the model.",
                        start=qualifier.start,
                        end=qualifier.end,
                    )
                )
            return
        self._resolve_qualified_member(
            table.name, table.column(member_name), member_name, bracket, findings
        )

    def _resolve_qualified_member(
        self,
        table_name: ObjectName,
        column: ObjectName | None,
        member: ObjectName,
        bracket: LexedToken,
        findings: list[_Finding],
    ) -> None:
        measures = self.index.measures_named(member)
        candidate_count = (1 if column is not None else 0) + len(measures)
        if column is not None and measures:
            findings.append(
                _ambiguity_finding(
                    (
                        f"Qualified reference '{table_name.value}[{member.value}]' "
                        "matches both a column and a measure."
                    ),
                    bracket,
                    (f"{table_name.value}[{member.value}]", member.value),
                )
            )
            return
        if column is not None:
            return
        if measures:
            findings.append(
                _Finding(
                    diagnostic_id="dax.qualified-measure-ref",
                    severity=Severity.WARNING,
                    message=(
                        f"Reference '{table_name.value}[{member.value}]' resolves to model measure "
                        f"'{member.value}'."
                    ),
                    hint=f"Reference the measure as '[{member.value}]' without a table qualifier.",
                    start=bracket.start,
                    end=bracket.end,
                )
            )
            return
        if candidate_count == 0 and self.index.is_complete:
            findings.append(
                _Finding(
                    diagnostic_id="dax.reference.unknown-member",
                    severity=Severity.ERROR,
                    message=(
                        f"Column or measure '{member.value}' does not exist in table "
                        f"'{table_name.value}'."
                    ),
                    hint=f"Use an existing column of '{table_name.value}' or a model measure.",
                    start=bracket.start,
                    end=bracket.end,
                )
            )

    def _unqualified_member(
        self,
        token: LexedToken,
        references: list[DaxReference],
        findings: list[_Finding],
    ) -> None:
        member = ObjectName(token.value, raw=token.raw)
        references.append(
            DaxReference(
                kind=DaxReferenceKind.UNQUALIFIED_MEMBER,
                raw=token.raw,
                start=token.start,
                end=token.end,
                source=self.request.source_map.span(token.start, token.end),
                name=member,
            )
        )
        measures = self.index.measures_named(member)
        current_table = self.index.table(self.request.current_table)
        current_column = current_table.column(member) if current_table is not None else None
        if not measures and current_column is None:
            findings.append(
                _Finding(
                    diagnostic_id="dax.reference.unknown-member-unqualified",
                    severity=Severity.WARNING,
                    message=(
                        f"Reference '[{member.value}]' matches no model measure or column in table "
                        f"'{self.request.current_table.value}'."
                    ),
                    hint=(
                        "Use a measure name or a column of the current table, or verify iterator "
                        "row context."
                    ),
                    start=token.start,
                    end=token.end,
                )
            )
            return
        candidates = (
            *[f"measure {measure.value}" for measure in measures],
            *(
                [f"{current_table.name.value}[{current_column.value}]"]
                if current_column is not None and current_table is not None
                else []
            ),
        )
        if len(candidates) > 1:
            findings.append(
                _ambiguity_finding(
                    f"Reference '[{member.value}]' is ambiguous.", token, tuple(candidates)
                )
            )

    def _bare_identifier(
        self,
        index: int,
        token: LexedToken,
        table_arg_indices: frozenset[int],
        references: list[DaxReference],
        findings: list[_Finding],
    ) -> None:
        name_key = token.value.casefold()
        declarations = self._matching_variable_declarations(index, name_key)
        visible = [decl for decl in declarations if decl.var_idx < index]
        later = [decl for decl in declarations if decl.var_idx > index]
        if visible:
            references.append(
                _variable_ref(token, self.request.source_map.span(token.start, token.end))
            )
            return
        if later:
            findings.append(
                _Finding(
                    diagnostic_id="dax.reference.use-before-declaration",
                    severity=Severity.WARNING,
                    message=f"Variable '{token.value}' is used before it is declared.",
                    hint="Declare the variable before referencing it.",
                    start=token.start,
                    end=token.end,
                )
            )
            references.append(
                _variable_ref(token, self.request.source_map.span(token.start, token.end))
            )
            return
        table_name = ObjectName(token.value, raw=token.raw)
        if self.index.table(table_name) is not None:
            references.append(
                DaxReference(
                    kind=DaxReferenceKind.TABLE,
                    raw=token.raw,
                    start=token.start,
                    end=token.end,
                    source=self.request.source_map.span(token.start, token.end),
                    name=table_name,
                )
            )
            return
        if index in table_arg_indices:
            references.append(
                DaxReference(
                    kind=DaxReferenceKind.TABLE,
                    raw=token.raw,
                    start=token.start,
                    end=token.end,
                    source=self.request.source_map.span(token.start, token.end),
                    name=table_name,
                )
            )
            if self.index.is_complete:
                findings.append(
                    _Finding(
                        diagnostic_id="dax.reference.unknown-table",
                        severity=Severity.ERROR,
                        message=f"Table '{token.value}' does not exist in the model.",
                        hint="Use an existing table name or declare the table in the model.",
                        start=token.start,
                        end=token.end,
                    )
                )
            return
        if token.raw.upper() in _ENUM_ARGUMENTS:
            return
        findings.append(
            _Finding(
                diagnostic_id="dax.reference.unknown-variable",
                severity=Severity.WARNING,
                message=(
                    f"Identifier '{token.value}' is not a declared variable, model table, or "
                    "recognised keyword."
                ),
                hint="Declare a VAR before use or use a model table or function name.",
                start=token.start,
                end=token.end,
            )
        )

    def _matching_variable_declarations(self, index: int, name_key: str) -> list[_VarDecl]:
        path = self.paths[index]
        matches: list[_VarDecl] = []
        for decl in self.var_decls:
            if decl.name_key != name_key:
                continue
            decl_path = self.paths[decl.var_idx]
            if len(decl_path) > len(path):
                continue
            if path[: len(decl_path)] == decl_path:
                matches.append(decl)
        return matches

    def _call_references(self) -> list[DaxReference]:
        references: list[DaxReference] = []
        for call in self.calls:
            token = self.tokens[call.name_idx]
            arguments = tuple(
                DaxArgument(
                    start=arg.start,
                    end=arg.end,
                    source=self.request.source_map.span(arg.start, arg.end),
                )
                for arg in call.args
            )
            references.append(
                DaxReference(
                    kind=DaxReferenceKind.CALL,
                    raw=call.name_raw,
                    start=token.start,
                    end=token.end,
                    source=self.request.source_map.span(token.start, token.end),
                    name=ObjectName(call.name_raw, raw=call.name_raw),
                    arguments=arguments,
                )
            )
        return references

    def _variable_declaration_references(self) -> list[DaxReference]:
        references: list[DaxReference] = []
        for decl in self.var_decls:
            token = self.tokens[decl.name_idx]
            references.append(
                DaxReference(
                    kind=DaxReferenceKind.VARIABLE_DECLARATION,
                    raw=decl.name_raw,
                    start=token.start,
                    end=token.end,
                    source=self.request.source_map.span(token.start, token.end),
                    name=ObjectName(decl.name_raw, raw=decl.name_raw),
                )
            )
        return references

    def _lint(self, findings: list[_Finding]) -> None:
        self._duplicate_variable_findings(findings)
        for token in self.tokens:
            if token.kind is DaxTokenKind.OPERATOR and token.raw == "/":
                findings.append(
                    _Finding(
                        diagnostic_id="dax.lint.division-operator",
                        severity=Severity.WARNING,
                        message="Division operator '/' used instead of DIVIDE().",
                        hint=(
                            "Use DIVIDE(numerator, denominator) to handle zero denominators safely."
                        ),
                        start=token.start,
                        end=token.end,
                    )
                )
            elif token.kind is DaxTokenKind.NUMBER and _is_year_literal(token.raw):
                findings.append(
                    _Finding(
                        diagnostic_id="dax.lint.hardcoded-year",
                        severity=Severity.WARNING,
                        message=f"Hardcoded year literal '{token.raw}' found.",
                        hint="Use a date or year parameter instead of a hardcoded year.",
                        start=token.start,
                        end=token.end,
                    )
                )
        if_calls: list[_Call] = []
        for call in self.calls:
            upper = call.name_key.upper()
            token = self.tokens[call.name_idx]
            if upper == "IFERROR":
                findings.append(
                    _call_finding(
                        "dax.lint.iferror",
                        "IFERROR() call found.",
                        "Prefer DIVIDE() or explicit checks to avoid IFERROR performance costs.",
                        token,
                    )
                )
            elif upper == "EARLIER":
                findings.append(
                    _call_finding(
                        "dax.lint.earlier",
                        "EARLIER() call found.",
                        "Consider using VAR and earlier variable references where possible.",
                        token,
                    )
                )
            elif upper in _VOLATILE_FUNCTIONS:
                findings.append(
                    _call_finding(
                        "dax.lint.volatile-function",
                        f"Volatile function '{upper}()' found.",
                        (
                            "Use a fixed date or parameter instead of a volatile "
                            "date function when possible."
                        ),
                        token,
                    )
                )
            if upper == "IF":
                if_calls.append(call)
            self._aggregator_finding(call, upper, findings)
        if len(if_calls) >= _MULTIPLE_IF_THRESHOLD:
            token = self.tokens[if_calls[2].name_idx]
            findings.append(
                _Finding(
                    diagnostic_id="dax.lint.multiple-if",
                    severity=Severity.WARNING,
                    message="Expression contains 3+ IF calls.",
                    hint="Consider SWITCH() or VAR to simplify multiple IF calls.",
                    start=token.start,
                    end=token.end,
                )
            )
        self._calculate_filter_findings(findings)
        self._iterator_filter_findings(findings)

    def _duplicate_variable_findings(self, findings: list[_Finding]) -> None:
        seen: dict[tuple[tuple[int, ...], str], _VarDecl] = {}
        for decl in self.var_decls:
            path = self.paths[decl.var_idx]
            key = (path, decl.name_key)
            if key not in seen:
                seen[key] = decl
                continue
            token = self.tokens[decl.name_idx]
            findings.append(
                _Finding(
                    diagnostic_id="dax.reference.duplicate-variable",
                    severity=Severity.WARNING,
                    message=(
                        f"Variable '{decl.name_raw}' is declared more than once in the same scope."
                    ),
                    hint="Rename or remove the duplicate VAR declaration.",
                    start=token.start,
                    end=token.end,
                )
            )

    def _aggregator_finding(self, call: _Call, upper: str, findings: list[_Finding]) -> None:
        if upper not in _AGGREGATORS or not call.args:
            return
        first = call.args[0]
        if first.token_end - first.token_start != 1:
            return
        token = self.tokens[first.token_start]
        if token.kind is not DaxTokenKind.BRACKET:
            return
        findings.append(
            _Finding(
                diagnostic_id="dax.lint.unqualified-aggregator",
                severity=Severity.WARNING,
                message=(
                    f"Aggregator '{upper}' is applied directly to unqualified "
                    f"reference '{token.raw}'."
                ),
                hint=(
                    "Qualify the column with its table or verify the reference "
                    "resolves to the intended measure."
                ),
                start=token.start,
                end=token.end,
            )
        )

    def _calculate_filter_findings(self, findings: list[_Finding]) -> None:
        open_calculate = 0
        stack: list[tuple[int, bool]] = []
        for call in self.calls:
            while stack and stack[-1][0] < call.name_idx:
                _, was_calculate = stack.pop()
                if was_calculate:
                    open_calculate -= 1
            upper = call.name_key.upper()
            if upper == "FILTER" and open_calculate > 0:
                token = self.tokens[call.name_idx]
                findings.append(
                    _Finding(
                        diagnostic_id="dax.lint.calculate-filter-table",
                        severity=Severity.WARNING,
                        message="CALCULATE() contains FILTER() over a table.",
                        hint=(
                            "Use a direct predicate in CALCULATE() or a model column "
                            "instead of FILTER(Table, ...)."
                        ),
                        start=token.start,
                        end=token.end,
                    )
                )
            is_calculate = upper in _CALCULATE_FUNCTIONS
            if is_calculate:
                open_calculate += 1
            stack.append((call.rparen_idx, is_calculate))

    def _iterator_filter_findings(self, findings: list[_Finding]) -> None:
        emitted: set[int] = set()
        for call in self.calls:
            upper = call.name_key.upper()
            if upper not in _ITERATORS or not call.args:
                continue
            first = call.args[0]
            filter_call = self.calls_by_name_idx.get(first.token_start)
            if (
                filter_call is None
                or filter_call.name_key.upper() != "FILTER"
                or filter_call.lparen_idx != first.token_start + 1
                or filter_call.rparen_idx != first.token_end - 1
                or filter_call.name_idx in emitted
            ):
                continue
            emitted.add(filter_call.name_idx)
            token = self.tokens[filter_call.name_idx]
            findings.append(
                _Finding(
                    diagnostic_id="dax.lint.iterator-over-filter",
                    severity=Severity.WARNING,
                    message=f"{upper}() is applied directly over FILTER().",
                    hint=(
                        "Filter the table directly or use CALCULATE() so the engine "
                        "can fold the filter."
                    ),
                    start=token.start,
                    end=token.end,
                )
            )


def _malformed_var_return(message: str, hint: str, token: LexedToken) -> _Finding:
    return _Finding(
        diagnostic_id="dax.syntax.malformed-var-return",
        severity=Severity.ERROR,
        message=message,
        hint=hint,
        start=token.start,
        end=token.end,
    )


def _call_finding(diagnostic_id: str, message: str, hint: str, token: LexedToken) -> _Finding:
    return _Finding(
        diagnostic_id=diagnostic_id,
        severity=Severity.WARNING,
        message=message,
        hint=hint,
        start=token.start,
        end=token.end,
    )


def _ambiguity_finding(message: str, token: LexedToken, candidates: tuple[str, ...]) -> _Finding:
    ordered = ", ".join(sorted(candidates))
    return _Finding(
        diagnostic_id="dax.reference.measure-vs-column-ambiguity",
        severity=Severity.WARNING,
        message=f"{message} Candidates: {ordered}.",
        hint="Qualify the reference or rename the object to remove ambiguity.",
        start=token.start,
        end=token.end,
    )


def _variable_ref(token: LexedToken, source: SourceRef) -> DaxReference:
    return DaxReference(
        kind=DaxReferenceKind.VARIABLE,
        raw=token.raw,
        start=token.start,
        end=token.end,
        source=source,
        name=ObjectName(token.value, raw=token.raw),
    )


def _is_followed_by_bracket(tokens: list[LexedToken], index: int) -> bool:
    return index + 1 < len(tokens) and tokens[index + 1].kind is DaxTokenKind.BRACKET


def _is_followed_by_call(tokens: list[LexedToken], index: int) -> bool:
    return (
        index + 1 < len(tokens)
        and tokens[index + 1].kind is DaxTokenKind.PUNCTUATION
        and tokens[index + 1].raw == "("
    )


def _is_year_literal(raw: str) -> bool:
    return len(raw) == _YEAR_LITERAL_LENGTH and raw.isdigit() and raw[:2] in {"19", "20"}


def _depths_and_paths(tokens: list[LexedToken]) -> tuple[list[int], list[tuple[int, ...]]]:
    depths: list[int] = []
    paths: list[tuple[int, ...]] = []
    depth = 0
    path = [0]
    next_segment = 1
    for token in tokens:
        raw = token.raw
        if raw in {")", "}"} and depth > 0:
            depth -= 1
            path.pop()
            depths.append(depth)
            paths.append(tuple(path))
            continue
        depths.append(depth)
        paths.append(tuple(path))
        if raw in {"(", "{"}:
            depth += 1
            path.append(next_segment)
            next_segment += 1
        elif raw == "," and depth < len(path):
            path[depth] = next_segment
            next_segment += 1
    return depths, paths


def _match_delimiters(tokens: list[LexedToken]) -> dict[int, int]:
    stack: list[int] = []
    matches: dict[int, int] = {}
    for index, token in enumerate(tokens):
        if token.raw in {"(", "{"}:
            stack.append(index)
        elif token.raw in {")", "}"} and stack:
            opening = stack.pop()
            matches[opening] = index
            matches[index] = opening
    return matches


def _extract_calls(tokens: list[LexedToken], matches: dict[int, int]) -> tuple[_Call, ...]:
    calls: list[_Call] = []
    for index, token in enumerate(tokens):
        if token.kind not in {DaxTokenKind.IDENTIFIER, DaxTokenKind.KEYWORD}:
            continue
        if not _is_followed_by_call(tokens, index):
            continue
        lparen = index + 1
        rparen = matches.get(lparen)
        if rparen is None:
            continue
        args = _split_arguments(tokens, lparen, rparen)
        calls.append(
            _Call(
                name_raw=token.raw,
                name_key=token.value.casefold(),
                name_idx=index,
                lparen_idx=lparen,
                rparen_idx=rparen,
                args=args,
            )
        )
    return tuple(calls)


def _split_arguments(tokens: list[LexedToken], lparen: int, rparen: int) -> tuple[_Arg, ...]:
    if rparen == lparen + 1:
        return ()
    args: list[_Arg] = []
    start = lparen + 1
    paren_depth = 0
    brace_depth = 0
    for index in range(lparen + 1, rparen):
        raw = tokens[index].raw
        if raw == "(":
            paren_depth += 1
        elif raw == ")":
            paren_depth -= 1
        elif raw == "{":
            brace_depth += 1
        elif raw == "}":
            brace_depth -= 1
        elif raw == "," and paren_depth == 0 and brace_depth == 0:
            args.append(_make_arg(tokens, start, index))
            start = index + 1
    args.append(_make_arg(tokens, start, rparen))
    return tuple(args)


def _make_arg(tokens: list[LexedToken], start_index: int, end_index: int) -> _Arg:
    if start_index >= end_index:
        anchor = tokens[start_index - 1].end if start_index > 0 else 0
        return _Arg(token_start=start_index, token_end=end_index, start=anchor, end=anchor)
    return _Arg(
        token_start=start_index,
        token_end=end_index,
        start=tokens[start_index].start,
        end=tokens[end_index - 1].end,
    )


def _extract_variables(
    tokens: list[LexedToken],
) -> tuple[_VarDecl, ...]:
    declarations: list[_VarDecl] = []
    for index, token in enumerate(tokens):
        if token.kind is not DaxTokenKind.KEYWORD or token.raw.upper() != "VAR":
            continue
        if index + 2 >= len(tokens):
            continue
        name = tokens[index + 1]
        equals = tokens[index + 2]
        if name.kind is not DaxTokenKind.IDENTIFIER:
            continue
        if equals.kind is not DaxTokenKind.OPERATOR or equals.raw != "=":
            continue
        declarations.append(
            _VarDecl(
                name_raw=name.raw,
                name_key=name.value.casefold(),
                var_idx=index,
                name_idx=index + 1,
            )
        )
    return tuple(declarations)
