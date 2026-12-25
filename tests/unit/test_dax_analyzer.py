"""DAX analyzer behavior: every rule, first-error suppression, and valid corpus."""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

import pytest

from pbikit.adapters.dax import LocalDaxAnalyzer
from pbikit.codes import CODE_REGISTRY, CodeCategory
from pbikit.domain.dax import (
    DaxAnalysis,
    DaxModelIndex,
    DaxReferenceKind,
    DaxSourceLine,
    DaxSourceMap,
    DaxTableIndex,
    DaxTokenKind,
)
from pbikit.domain.values import DocumentId, ObjectName, Severity, SourceRef
from pbikit.ports.dax_analyzer import DaxRequest

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "dax"
RULES_DIR = FIXTURES / "rules"
VALID_DIR = FIXTURES / "valid"

SALES = ObjectName("Sales")
PRODUCT = ObjectName("Product")
VENTES = ObjectName("Ventes Éclair")


def _identity_source_map(text: str) -> DaxSourceMap:
    lines: list[DaxSourceLine] = []
    offset = 0
    for index, line in enumerate(text.split("\n"), start=1):
        lines.append(
            DaxSourceLine(
                value_start=offset,
                value_end=offset + len(line),
                source_start=offset,
                line=index,
                column=1,
            )
        )
        offset += len(line) + 1
    fallback = SourceRef(DocumentId("test.tmdl"), 0, 0, 1, 1, 1, 1)
    return DaxSourceMap(
        document=DocumentId("test.tmdl"),
        lines=tuple(lines),
        value_length=len(text),
        fallback=fallback,
    )


def _model_index() -> DaxModelIndex:
    return DaxModelIndex(
        tables=(
            DaxTableIndex(
                name=SALES,
                columns=(
                    ObjectName("Quantity"),
                    ObjectName("NetPrice"),
                    ObjectName("Ambig"),
                    ObjectName("Qty]Name"),
                ),
            ),
            DaxTableIndex(name=PRODUCT, columns=(ObjectName("Name"),)),
            DaxTableIndex(
                name=VENTES,
                columns=(ObjectName("Montant"),),
            ),
            DaxTableIndex(
                name=ObjectName("Éclair"),
                columns=(ObjectName("Montant"),),
            ),
            DaxTableIndex(
                name=ObjectName("Sales 'Data"),
                columns=(ObjectName("EscapedCol"),),
            ),
            DaxTableIndex(
                name=ObjectName("Other"),
                columns=(ObjectName("Quantity"),),
            ),
            DaxTableIndex(
                name=ObjectName("Order"),
                columns=(ObjectName("Amount"),),
            ),
            DaxTableIndex(
                name=ObjectName("Year"),
                columns=(ObjectName("Value"),),
            ),
            DaxTableIndex(
                name=ObjectName("dt"),
                columns=(ObjectName("D"),),
            ),
        ),
        measures=(
            ObjectName("Total Sales"),
            ObjectName("Ambig"),
            ObjectName("Ambiguous"),
        ),
    )


def _analyze(expression: str, *, current_table: ObjectName = SALES) -> DaxAnalysis:
    request = DaxRequest(
        expression=expression,
        index=_model_index(),
        current_table=current_table,
        source_map=_identity_source_map(expression),
    )
    return LocalDaxAnalyzer().analyze(request)


@dataclass(frozen=True, slots=True)
class RuleCase:
    fixture: str
    diagnostic_id: str
    severity: Severity
    start: int
    end: int
    message: str
    hint: str


RULE_CASES: tuple[RuleCase, ...] = (
    RuleCase(
        "unterminated_token",
        "dax.syntax.unterminated-token",
        Severity.ERROR,
        23,
        28,
        "String literal is not terminated.",
        'Add the missing closing double quote (") for the string.',
    ),
    RuleCase(
        "unbalanced_delimiter",
        "dax.syntax.unbalanced-delimiter",
        Severity.ERROR,
        3,
        4,
        "Delimiter '(' opened on line 1 is not closed.",
        "Add the matching closing delimiter ')' for '(' on line 1.",
    ),
    RuleCase(
        "unexpected_token",
        "dax.syntax.unexpected-token",
        Severity.ERROR,
        16,
        17,
        "Unexpected token '!'.",
        "Use ASCII DAX syntax and remove or replace '!'.",
    ),
    RuleCase(
        "malformed_var_return",
        "dax.syntax.malformed-var-return",
        Severity.ERROR,
        0,
        3,
        "VAR declaration is missing a RETURN clause.",
        "Add 'RETURN <expression>' after the VAR declarations.",
    ),
    RuleCase(
        "malformed_date_literal",
        "dax.syntax.malformed-date-literal",
        Severity.ERROR,
        0,
        13,
        "Date literal is not terminated.",
        'Close the date literal with a double quote (") in dt"...".',
    ),
    RuleCase(
        "empty_expression",
        "dax.syntax.empty-expression",
        Severity.ERROR,
        0,
        15,
        "Expression is empty.",
        "Provide a non-empty DAX expression.",
    ),
    RuleCase(
        "unknown_table",
        "dax.reference.unknown-table",
        Severity.ERROR,
        0,
        7,
        "Table 'Missing' does not exist in the model.",
        "Use an existing table name or declare the table in the model.",
    ),
    RuleCase(
        "unknown_member",
        "dax.reference.unknown-member",
        Severity.ERROR,
        5,
        14,
        "Column or measure 'Missing' does not exist in table 'Sales'.",
        "Use an existing column of 'Sales' or a model measure.",
    ),
    RuleCase(
        "unknown_member_unqualified",
        "dax.reference.unknown-member-unqualified",
        Severity.WARNING,
        0,
        9,
        "Reference '[Missing]' matches no model measure or column in table 'Sales'.",
        "Use a measure name or a column of the current table, or verify iterator row context.",
    ),
    RuleCase(
        "unknown_variable",
        "dax.reference.unknown-variable",
        Severity.WARNING,
        0,
        10,
        "Identifier 'UnknownVar' is not a declared variable, model table, or recognised keyword.",
        "Declare a VAR before use or use a model table or function name.",
    ),
    RuleCase(
        "duplicate_variable",
        "dax.reference.duplicate-variable",
        Severity.WARNING,
        14,
        15,
        "Variable 'x' is declared more than once in the same scope.",
        "Rename or remove the duplicate VAR declaration.",
    ),
    RuleCase(
        "use_before_declaration",
        "dax.reference.use-before-declaration",
        Severity.WARNING,
        8,
        9,
        "Variable 'b' is used before it is declared.",
        "Declare the variable before referencing it.",
    ),
    RuleCase(
        "invalid_variable_column_ref",
        "dax.reference.invalid-variable-column-ref",
        Severity.WARNING,
        21,
        32,
        "Table variable 't' cannot be referenced with column syntax.",
        "Reference columns inside the table expression instead of 't[Quantity]'.",
    ),
    RuleCase(
        "qualified_measure_ref",
        "dax.qualified-measure-ref",
        Severity.WARNING,
        5,
        18,
        "Reference 'Sales[Total Sales]' resolves to model measure 'Total Sales'.",
        "Reference the measure as '[Total Sales]' without a table qualifier.",
    ),
    RuleCase(
        "measure_vs_column_ambiguity",
        "dax.reference.measure-vs-column-ambiguity",
        Severity.WARNING,
        5,
        12,
        "Qualified reference 'Sales[Ambig]' matches both a column and a measure. "
        "Candidates: Ambig, Sales[Ambig].",
        "Qualify the reference or rename the object to remove ambiguity.",
    ),
    RuleCase(
        "division_operator",
        "dax.lint.division-operator",
        Severity.WARNING,
        16,
        17,
        "Division operator '/' used instead of DIVIDE().",
        "Use DIVIDE(numerator, denominator) to handle zero denominators safely.",
    ),
    RuleCase(
        "iferror",
        "dax.lint.iferror",
        Severity.WARNING,
        0,
        7,
        "IFERROR() call found.",
        "Prefer DIVIDE() or explicit checks to avoid IFERROR performance costs.",
    ),
    RuleCase(
        "earlier",
        "dax.lint.earlier",
        Severity.WARNING,
        0,
        7,
        "EARLIER() call found.",
        "Consider using VAR and earlier variable references where possible.",
    ),
    RuleCase(
        "multiple_if",
        "dax.lint.multiple-if",
        Severity.WARNING,
        18,
        20,
        "Expression contains 3+ IF calls.",
        "Consider SWITCH() or VAR to simplify multiple IF calls.",
    ),
    RuleCase(
        "volatile_function",
        "dax.lint.volatile-function",
        Severity.WARNING,
        0,
        3,
        "Volatile function 'NOW()' found.",
        "Use a fixed date or parameter instead of a volatile date function when possible.",
    ),
    RuleCase(
        "hardcoded_year",
        "dax.lint.hardcoded-year",
        Severity.WARNING,
        0,
        4,
        "Hardcoded year literal '2024' found.",
        "Use a date or year parameter instead of a hardcoded year.",
    ),
    RuleCase(
        "unqualified_aggregator",
        "dax.lint.unqualified-aggregator",
        Severity.WARNING,
        4,
        14,
        "Aggregator 'SUM' is applied directly to unqualified reference '[Quantity]'.",
        "Qualify the column with its table or verify the reference resolves to the intended "
        "measure.",
    ),
    RuleCase(
        "calculate_filter_table",
        "dax.lint.calculate-filter-table",
        Severity.WARNING,
        27,
        33,
        "CALCULATE() contains FILTER() over a table.",
        "Use a direct predicate in CALCULATE() or a model column instead of FILTER(Table, ...).",
    ),
    RuleCase(
        "iterator_over_filter",
        "dax.lint.iterator-over-filter",
        Severity.WARNING,
        5,
        11,
        "SUMX() is applied directly over FILTER().",
        "Filter the table directly or use CALCULATE() so the engine can fold the filter.",
    ),
)


@pytest.mark.parametrize("case", RULE_CASES, ids=[case.fixture for case in RULE_CASES])
def test_every_dax_rule_fixture_emits_exact_diagnostic(case: RuleCase) -> None:
    expression = (RULES_DIR / f"{case.fixture}.dax").read_text(encoding="utf-8").removesuffix("\n")
    result = _analyze(expression)
    assert len(result.diagnostics) == 1
    diagnostic = result.diagnostics[0]
    assert diagnostic.id == case.diagnostic_id
    assert diagnostic.severity is case.severity
    assert diagnostic.message == case.message
    assert diagnostic.hint == case.hint
    assert diagnostic.source is not None
    assert diagnostic.source.start == case.start
    assert diagnostic.source.end == case.end
    assert diagnostic.source.start_line == 1
    assert diagnostic.source.start_column == case.start + 1
    assert diagnostic.source.end_column == case.end + 1


def test_every_dax_code_in_the_registry_has_an_exact_fixture_case() -> None:
    covered = {case.diagnostic_id for case in RULE_CASES}
    catalogue = {
        spec.code
        for spec in CODE_REGISTRY
        if spec.category in {CodeCategory.DAX_ERROR, CodeCategory.DAX_WARNING}
    }
    assert covered == catalogue


@pytest.mark.parametrize(
    ("expression", "expected_id", "hint_fragment"),
    [
        ('"oops', "dax.syntax.unterminated-token", '"'),
        ("'Sales", "dax.syntax.unterminated-token", "'"),
        ("Sales[Quantity", "dax.syntax.unterminated-token", "]"),
        ("/* open", "dax.syntax.unterminated-token", "*/"),
        ('dt"2024-01-01', "dax.syntax.malformed-date-literal", '"'),
        ('dt "2024-01-01"', "dax.syntax.malformed-date-literal", 'dt"'),
    ],
)
def test_unterminated_and_malformed_tokens_name_the_missing_delimiter(
    expression: str,
    expected_id: str,
    hint_fragment: str,
) -> None:
    result = _analyze(expression)
    assert len(result.diagnostics) == 1
    diagnostic = result.diagnostics[0]
    assert diagnostic.id == expected_id
    assert diagnostic.severity is Severity.ERROR
    assert diagnostic.hint is not None
    assert hint_fragment in diagnostic.hint


@pytest.mark.parametrize(
    ("expression", "message_hint"),
    [
        ("VAR x 1 RETURN x", "="),
        ("VAR x = 1 RETURN x VAR y = 2 RETURN y", "after RETURN"),
        ("VAR x = 1", "RETURN"),
        ("VAR x = 1 RETURN x RETURN x", "multiple"),
    ],
)
def test_malformed_var_return_cases_are_single_error(
    expression: str,
    message_hint: str,
) -> None:
    result = _analyze(expression)
    assert len(result.diagnostics) == 1
    diagnostic = result.diagnostics[0]
    assert diagnostic.id == "dax.syntax.malformed-var-return"
    assert message_hint in f"{diagnostic.message} {diagnostic.hint}"
    assert result.references == ()


def test_first_structural_error_suppresses_reference_and_lint_checks() -> None:
    result = _analyze('SUM(Sales[Missing]) / "unterminated')
    assert [diagnostic.id for diagnostic in result.diagnostics] == ["dax.syntax.unterminated-token"]
    assert result.references == ()


def test_unexpected_token_suppresses_reference_and_lint_checks() -> None:
    result = _analyze("SUM(Sales[Missing]) / 2 !")
    assert [diagnostic.id for diagnostic in result.diagnostics] == ["dax.syntax.unexpected-token"]
    assert result.references == ()


def test_unbalanced_delimiter_emits_one_error_for_multiple_unclosed_openers() -> None:
    result = _analyze("SUM((Sales[Quantity]")
    assert [diagnostic.id for diagnostic in result.diagnostics] == [
        "dax.syntax.unbalanced-delimiter"
    ]
    assert result.diagnostics[0].source is not None
    assert result.diagnostics[0].source.start == 3


def test_valid_dax_corpus_has_zero_hard_errors() -> None:
    paths = sorted(VALID_DIR.glob("*.dax"))
    assert paths
    for path in paths:
        expression = path.read_text(encoding="utf-8")
        result = _analyze(expression)
        errors = [
            diagnostic for diagnostic in result.diagnostics if diagnostic.severity is Severity.ERROR
        ]
        assert errors == [], (path.name, errors)


def test_reference_extraction_covers_members_tables_variables_and_calls() -> None:
    result = _analyze(
        "VAR total = COUNTROWS(FILTER(Sales, Sales[Quantity] IN { 1, 2 }))\n"
        "RETURN DIVIDE(total, Sales[NetPrice]) + 'Ventes Éclair'[Montant] + [Total Sales]"
    )
    assert [
        diagnostic.id for diagnostic in result.diagnostics if diagnostic.severity is Severity.ERROR
    ] == []
    kinds = [reference.kind for reference in result.references]
    assert DaxReferenceKind.VARIABLE_DECLARATION in kinds
    assert DaxReferenceKind.VARIABLE in kinds
    assert DaxReferenceKind.CALL in kinds
    assert DaxReferenceKind.TABLE in kinds
    assert DaxReferenceKind.QUALIFIED_MEMBER in kinds
    assert DaxReferenceKind.UNQUALIFIED_MEMBER in kinds
    divide_call = next(
        reference
        for reference in result.references
        if reference.kind is DaxReferenceKind.CALL and reference.raw == "DIVIDE"
    )
    assert len(divide_call.arguments) == 2
    filter_call = next(
        reference
        for reference in result.references
        if reference.kind is DaxReferenceKind.CALL and reference.raw == "FILTER"
    )
    assert len(filter_call.arguments) == 2
    assert filter_call.arguments[1].source.end > filter_call.arguments[1].source.start
    quoted = next(
        reference
        for reference in result.references
        if reference.kind is DaxReferenceKind.QUALIFIED_MEMBER and reference.table == VENTES
    )
    assert quoted.raw == "'Ventes Éclair'[Montant]"
    assert quoted.name == ObjectName("Montant")


def test_escaped_names_decode_for_lookup_and_keep_raw_spans() -> None:
    result = _analyze("SUM(Sales[Qty]]Name]) + SUM('Sales ''Data'[EscapedCol])")
    assert result.diagnostics == ()
    members = [
        reference
        for reference in result.references
        if reference.kind is DaxReferenceKind.QUALIFIED_MEMBER
    ]
    assert [member.name for member in members if member.name is not None] == [
        ObjectName("Qty]Name"),
        ObjectName("EscapedCol"),
    ]
    assert members[0].raw == "Sales[Qty]]Name]"
    assert members[1].table == ObjectName("Sales 'Data")


@pytest.mark.parametrize("expression", ["", "   \n\t", "/* only a comment */"])
def test_empty_whitespace_and_comment_only_expressions_are_hard_empty_errors(
    expression: str,
) -> None:
    result = _analyze(expression)
    assert [diagnostic.id for diagnostic in result.diagnostics] == ["dax.syntax.empty-expression"]
    assert result.diagnostics[0].severity is Severity.ERROR


@pytest.mark.parametrize(
    ("expression", "raw"),
    [
        ("Sales[Quantity] != 1", "!="),
        ("Sales => 1", "=>"),
        ("Sales[Quantity] : 1", ":"),
        ("Sales[Quantity] @ 1", "@"),
        ("`Sales`[Quantity]", "`"),
    ],
)
def test_unexpected_local_tokens_are_hard_errors_with_ascii_hint(
    expression: str,
    raw: str,
) -> None:
    result = _analyze(expression)
    assert len(result.diagnostics) == 1
    diagnostic = result.diagnostics[0]
    assert diagnostic.id == "dax.syntax.unexpected-token"
    assert diagnostic.severity is Severity.ERROR
    assert f"'{raw}'" in diagnostic.message
    assert "ASCII" in (diagnostic.hint or "")


def test_analysis_exposes_lexed_tokens_with_mapped_sources() -> None:
    result = _analyze('dt"2015-1-9T02:30:00" + 1.5')
    kinds = [token.kind for token in result.tokens]
    assert DaxTokenKind.DATE_LITERAL in kinds
    assert DaxTokenKind.NUMBER in kinds
    date_token = next(token for token in result.tokens if token.kind is DaxTokenKind.DATE_LITERAL)
    assert date_token.value == "2015-1-9T02:30:00"
    assert date_token.source.start == 0
    assert date_token.source.end == len('dt"2015-1-9T02:30:00"')


@pytest.mark.parametrize(
    "expression",
    ["SUM([])", "''", "SUM(''[x])", "Sales[]"],
)
def test_empty_names_emit_a_hard_unexpected_token_without_raising(
    expression: str,
) -> None:
    result = _analyze(expression)
    assert len(result.diagnostics) == 1
    assert result.diagnostics[0].id == "dax.syntax.unexpected-token"
    assert result.diagnostics[0].severity is Severity.ERROR


def test_keyword_named_table_qualifiers_are_extracted_and_resolved() -> None:
    result = _analyze("SUM(Order[Amount]) + SUM(BY[Amount])")
    assert [diagnostic.id for diagnostic in result.diagnostics] == ["dax.reference.unknown-table"]
    assert result.diagnostics[0].severity is Severity.ERROR
    qualified = [
        reference
        for reference in result.references
        if reference.kind is DaxReferenceKind.QUALIFIED_MEMBER
    ]
    assert [reference.table for reference in qualified if reference.table is not None] == [
        ObjectName("Order"),
        ObjectName("BY"),
    ]


def test_enum_named_tables_and_variables_resolve_before_enum_suppression() -> None:
    result = _analyze("COUNTROWS(Year) + COUNTROWS(Month)")
    assert [(diagnostic.id, diagnostic.severity) for diagnostic in result.diagnostics] == [
        ("dax.reference.unknown-table", Severity.ERROR)
    ]
    result = _analyze("VAR Year = 1 RETURN Year")
    assert result.diagnostics == ()
    result = _analyze("VAR a = Year VAR Year = 1 RETURN a")
    assert [diagnostic.id for diagnostic in result.diagnostics] == [
        "dax.reference.use-before-declaration"
    ]


def test_table_argument_and_quoted_table_unknown_table_errors() -> None:
    for expression in ("COUNTROWS(Missing)", "SUM('Missing'[Value])", "'Missing'"):
        result = _analyze(expression)
        assert [diagnostic.id for diagnostic in result.diagnostics] == [
            "dax.reference.unknown-table"
        ], expression
        assert result.diagnostics[0].severity is Severity.ERROR


def test_unqualified_ambiguity_considers_only_measures_and_current_table() -> None:
    result = _analyze("[Ambig]", current_table=SALES)
    assert [diagnostic.id for diagnostic in result.diagnostics] == [
        "dax.reference.measure-vs-column-ambiguity"
    ]
    result = _analyze("SUM([Quantity])", current_table=SALES)
    assert [diagnostic.id for diagnostic in result.diagnostics] == [
        "dax.lint.unqualified-aggregator"
    ]


def test_dt_can_still_be_a_variable_or_quoted_table_identifier() -> None:
    result = _analyze("VAR dt = 1 RETURN dt")
    assert result.diagnostics == ()
    result = _analyze("SUM(dt[D])")
    assert result.diagnostics == ()


def test_nested_variable_scopes_do_not_collide_with_outer_scope() -> None:
    result = _analyze("VAR x = 1 RETURN SUMX(Sales, VAR x = Sales[Quantity] RETURN x)")
    assert not [
        diagnostic
        for diagnostic in result.diagnostics
        if diagnostic.id == "dax.reference.duplicate-variable"
    ]


def test_return_and_not_followed_by_bracket_are_not_keyword_qualifiers() -> None:
    result = _analyze("VAR x = 1 RETURN [Total Sales]", current_table=SALES)
    assert result.diagnostics == ()
    result = _analyze("NOT [Missing]", current_table=SALES)
    assert [diagnostic.id for diagnostic in result.diagnostics] == [
        "dax.reference.unknown-member-unqualified"
    ]
    assert all(diagnostic.severity is Severity.WARNING for diagnostic in result.diagnostics)
    result = _analyze("NOT (Sales[Quantity] == 1)", current_table=SALES)
    assert not [
        diagnostic for diagnostic in result.diagnostics if diagnostic.severity is Severity.ERROR
    ]
    assert all(
        not (reference.kind is DaxReferenceKind.CALL and reference.name == ObjectName("NOT"))
        for reference in result.references
    )


def test_qualified_variable_reference_before_declaration_reports_use_before() -> None:
    result = _analyze("VAR a = t[Col] VAR t = Sales RETURN a", current_table=SALES)
    assert [diagnostic.id for diagnostic in result.diagnostics] == [
        "dax.reference.use-before-declaration"
    ]
    assert result.diagnostics[0].severity is Severity.WARNING


def test_adjacent_var_bracket_is_not_a_malformed_var_declaration() -> None:
    result = _analyze("VAR[Quantity]", current_table=SALES)
    assert not [
        diagnostic for diagnostic in result.diagnostics if diagnostic.severity is Severity.ERROR
    ]


def test_deeply_nested_calls_are_analyzed_without_recursion_or_error() -> None:
    expression = "SUM(" * 300 + "Sales[Quantity]" + ")" * 300
    result = _analyze(expression)
    assert not [
        diagnostic for diagnostic in result.diagnostics if diagnostic.severity is Severity.ERROR
    ]
    assert (
        len(
            [
                reference
                for reference in result.references
                if reference.kind is DaxReferenceKind.CALL
            ]
        )
        == 300
    )


def test_unknown_functions_are_never_rejected() -> None:
    result = _analyze("FUTURE.FUNCTIONNAME(1, Sales[Quantity]) + UNKNOWNFUNC()")
    assert not [
        diagnostic for diagnostic in result.diagnostics if diagnostic.severity is Severity.ERROR
    ]


def test_model_index_measure_lookup_is_case_insensitive() -> None:
    measures = (ObjectName("Measure One"),)
    index = DaxModelIndex(tables=(), measures=measures)

    assert index.measures_named(ObjectName("measure one")) == measures


def test_model_index_table_lookup_is_case_insensitive() -> None:
    table = DaxTableIndex(
        name=ObjectName("Sales"),
        columns=(ObjectName("Quantity"),),
    )
    index = DaxModelIndex(tables=(table,), measures=())

    assert index.table(ObjectName("sales")) is table
    assert table.column(ObjectName("QUANTITY")) == ObjectName("Quantity")


def test_model_index_measure_lookup_keeps_declaration_order_for_duplicate_names() -> None:
    duplicates = DaxModelIndex(
        tables=(),
        measures=(ObjectName("M"), ObjectName("Other"), ObjectName("m")),
    )

    assert duplicates.measures_named(ObjectName("m")) == (
        ObjectName("M"),
        ObjectName("m"),
    )


def test_model_index_lookups_stay_fast_for_large_models() -> None:
    measures = tuple(ObjectName(f"Measure {index}") for index in range(5000))
    tables = tuple(
        DaxTableIndex(
            name=ObjectName(f"T{index}"),
            columns=(ObjectName("C0"), ObjectName("C1")),
        )
        for index in range(40)
    )
    index = DaxModelIndex(tables=tables, measures=measures)

    started = time.perf_counter()
    for position in range(5000):
        name = ObjectName(f"MEASURE {position}")
        assert index.measures_named(name) == (measures[position],)
        assert index.table(ObjectName(f"t{position % 40}")) is not None
    elapsed = time.perf_counter() - started
    assert elapsed < 10.0, f"5000 indexed lookups took {elapsed:.3f}s"
