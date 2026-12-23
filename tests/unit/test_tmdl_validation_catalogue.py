"""Fixture-backed exact diagnostics for every TMDL and model rule."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

import pbikit.domain.rules as rules_module
from pbikit.adapters.tmdl.parser import read_tmdl
from pbikit.adapters.tmdl.snapshot_builder import build_snapshot
from pbikit.codes import CODE_REGISTRY, CodeCategory, get_code_spec
from pbikit.domain.diagnostics import Diagnostic
from pbikit.domain.rules import RULES, Rule, validate_snapshot
from pbikit.domain.snapshot import Snapshot
from pbikit.domain.values import DocumentId, Severity

SNIPPET_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "snippets" / "tmdl"
VALIDATION_DIR = SNIPPET_DIR / "validation"


@dataclass(frozen=True, slots=True)
class Expected:
    id: str
    severity: Severity
    message: str
    hint: str
    document: str
    start: int
    end: int
    start_line: int
    start_column: int
    end_line: int
    end_column: int


def _assert_diagnostic(actual: Diagnostic, expected: Expected) -> None:
    assert actual.id == expected.id
    assert actual.severity is expected.severity
    assert actual.message == expected.message
    assert actual.hint == expected.hint
    assert actual.source is not None
    source = actual.source
    assert str(source.document) == expected.document
    assert source.start == expected.start
    assert source.end == expected.end
    assert source.start_line == expected.start_line
    assert source.start_column == expected.start_column
    assert source.end_line == expected.end_line
    assert source.end_column == expected.end_column


def _validated_diagnostics(case: str) -> tuple[Diagnostic, ...]:
    root = VALIDATION_DIR / case
    parsed = [
        read_tmdl(
            DocumentId(path.relative_to(root).as_posix()),
            path.read_bytes(),
        )
        for path in sorted(root.rglob("*.tmdl"), key=lambda item: item.relative_to(root).as_posix())
    ]
    snapshot = build_snapshot(tuple(item.document for item in parsed))
    return validate_snapshot(snapshot)


PARSER_CASES: tuple[tuple[str, str, tuple[Expected, ...]], ...] = (
    (
        "malformed_unclosed_quote.tmdl",
        "tmdl.syntax.unclosed-quote",
        (
            Expected(
                "tmdl.syntax.unclosed-quote",
                Severity.ERROR,
                "Quoted name is not closed.",
                "Close the single-quoted name and double any embedded apostrophes.",
                "malformed_unclosed_quote.tmdl",
                84,
                93,
                2,
                7,
                2,
                16,
            ),
        ),
    ),
    (
        "malformed_unclosed_fence.tmdl",
        "tmdl.syntax.unclosed-fence",
        (
            Expected(
                "tmdl.syntax.unclosed-fence",
                Severity.ERROR,
                "Code fence is not closed.",
                "Close the fence with a line containing only ```.",
                "malformed_unclosed_fence.tmdl",
                96,
                99,
                3,
                19,
                3,
                22,
            ),
        ),
    ),
    (
        "malformed_unclosed_expression.tmdl",
        "tmdl.syntax.unclosed-expression",
        (
            Expected(
                "tmdl.syntax.unclosed-expression",
                Severity.ERROR,
                "Expression header is not followed by an expression body.",
                "Add an inline expression or indent expression lines beneath the header.",
                "malformed_unclosed_expression.tmdl",
                110,
                111,
                3,
                17,
                3,
                18,
            ),
        ),
    ),
    (
        "malformed_mixed_indentation.tmdl",
        "tmdl.syntax.mixed-indentation",
        (
            Expected(
                "tmdl.syntax.mixed-indentation",
                Severity.ERROR,
                "Indentation mixes tab-indented and space-indented lines.",
                "Use tabs consistently or spaces consistently within a file.",
                "malformed_mixed_indentation.tmdl",
                93,
                97,
                4,
                1,
                4,
                5,
            ),
        ),
    ),
    (
        "malformed_bad_indent.tmdl",
        "tmdl.syntax.bad-indent",
        (
            Expected(
                "tmdl.syntax.bad-indent",
                Severity.ERROR,
                "Indentation jumps from level 0 to level 2.",
                "Indent each child declaration by exactly one indent unit.",
                "malformed_bad_indent.tmdl",
                89,
                89,
                3,
                3,
                3,
                3,
            ),
        ),
    ),
    (
        "malformed_unclosed_text_value.tmdl",
        "tmdl.syntax.unclosed-quote",
        (
            Expected(
                "tmdl.syntax.unclosed-quote",
                Severity.ERROR,
                "Double-quoted property value is not closed.",
                'Close the double quote; double embedded quotes as "".',
                "malformed_unclosed_text_value.tmdl",
                122,
                135,
                4,
                17,
                4,
                30,
            ),
        ),
    ),
    (
        "malformed_unsupported_encoding.tmdl",
        "tmdl.encoding.unsupported",
        (
            Expected(
                "tmdl.encoding.unsupported",
                Severity.ERROR,
                "The TMDL file is not valid UTF-8.",
                "Save the file as UTF-8 (with or without a BOM).",
                "malformed_unsupported_encoding.tmdl",
                0,
                0,
                1,
                1,
                1,
                1,
            ),
        ),
    ),
    (
        "tolerant_detached_description.tmdl",
        "tmdl.detached-description",
        (
            Expected(
                "tmdl.detached-description",
                Severity.WARNING,
                "Description block is not attached to a declaration.",
                "Place the /// lines directly above a declaration at the same indentation.",
                "tolerant_detached_description.tmdl",
                67,
                91,
                2,
                1,
                2,
                25,
            ),
        ),
    ),
    (
        "tolerant_document_comment.tmdl",
        "tmdl.document-comment",
        (
            Expected(
                "tmdl.document-comment",
                Severity.WARNING,
                "Document-level comment was preserved as opaque trivia.",
                "TMDL has no standard document comment; the line is preserved unchanged.",
                "tolerant_document_comment.tmdl",
                0,
                67,
                1,
                1,
                1,
                68,
            ),
        ),
    ),
    (
        "tolerant_legacy_equals_property.tmdl",
        "tmdl.legacy-delimiter",
        (
            Expected(
                "tmdl.legacy-delimiter",
                Severity.WARNING,
                "Ordinary property 'formatString' uses '='; canonical TMDL uses ':'.",
                "Existing delimiter is preserved unchanged.",
                "tolerant_legacy_equals_property.tmdl",
                75,
                96,
                4,
                3,
                4,
                24,
            ),
        ),
    ),
    (
        "tolerant_legacy_double_quoted_name.tmdl",
        "tmdl.legacy-quoting",
        (
            Expected(
                "tmdl.legacy-quoting",
                Severity.WARNING,
                "Double-quoted object names are legacy; canonical TMDL uses single quotes.",
                "Existing spelling is preserved unchanged.",
                "tolerant_legacy_double_quoted_name.tmdl",
                52,
                67,
                2,
                7,
                2,
                22,
            ),
        ),
    ),
    (
        "tolerant_legacy_culture.tmdl",
        "tmdl.legacy-culture-spelling",
        (
            Expected(
                "tmdl.legacy-culture-spelling",
                Severity.WARNING,
                "The 'culture' keyword is legacy; canonical TMDL uses 'cultureInfo'.",
                "Existing spelling is preserved unchanged.",
                "tolerant_legacy_culture.tmdl",
                54,
                61,
                2,
                1,
                2,
                8,
            ),
            Expected(
                "tmdl.legacy-culture-spelling",
                Severity.WARNING,
                "The 'ref culture' spelling is legacy; canonical TMDL uses 'ref cultureInfo'.",
                "Existing spelling is preserved unchanged.",
                "tolerant_legacy_culture.tmdl",
                128,
                135,
                7,
                5,
                7,
                12,
            ),
        ),
    ),
    (
        "tolerant_noncanonical_casing.tmdl",
        "tmdl.noncanonical-casing",
        (
            Expected(
                "tmdl.noncanonical-casing",
                Severity.WARNING,
                "Keyword 'Table' should be written 'table'.",
                "Existing spelling is preserved unchanged.",
                "tolerant_noncanonical_casing.tmdl",
                69,
                74,
                2,
                1,
                2,
                6,
            ),
        ),
    ),
    (
        "tolerant_unknown_construct.tmdl",
        "tmdl.unknown-property",
        (
            Expected(
                "tmdl.unknown-property",
                Severity.WARNING,
                "Unknown property 'futureProperty' was preserved.",
                "Unknown properties are preserved unchanged.",
                "tolerant_unknown_construct.tmdl",
                117,
                131,
                5,
                3,
                5,
                17,
            ),
        ),
    ),
    (
        "tolerant_unknown_enum.tmdl",
        "tmdl.unknown-enum-value",
        (
            Expected(
                "tmdl.unknown-enum-value",
                Severity.WARNING,
                "Unknown value 'median' for property 'summarizeBy' was preserved.",
                "Unknown enum values are advisory and preserved unchanged.",
                "tolerant_unknown_enum.tmdl",
                101,
                107,
                5,
                16,
                5,
                22,
            ),
        ),
    ),
)


@pytest.mark.parametrize(
    ("filename", "rule_id", "expected"),
    PARSER_CASES,
    ids=[case[0] for case in PARSER_CASES],
)
def test_parser_rules_emit_exact_documented_diagnostics(
    filename: str,
    rule_id: str,
    expected: tuple[Expected, ...],
) -> None:
    parsed = read_tmdl(DocumentId(filename), (SNIPPET_DIR / filename).read_bytes())
    matching = [diagnostic for diagnostic in parsed.diagnostics if diagnostic.id == rule_id]
    assert len(matching) >= len(expected)
    for actual, wanted in zip(matching[: len(expected)], expected, strict=True):
        _assert_diagnostic(actual, wanted)


DOMAIN_CASES: tuple[tuple[str, tuple[Expected, ...]], ...] = (
    (
        "ambiguous_relationship_file",
        (
            Expected(
                "model.ambiguous-relationship-file",
                Severity.ERROR,
                "Both 'relationships.tmdl' and 'relationship.tmdl' exist.",
                "Keep a single relationship document and remove the duplicate file.",
                "relationship.tmdl",
                0,
                0,
                1,
                1,
                1,
                1,
            ),
        ),
    ),
    ("clean", ()),
    (
        "column_missing_sort_target",
        (
            Expected(
                "column.missing-sort-target",
                Severity.ERROR,
                "Column 'T.B' sortByColumn target 'T.Missing' does not exist.",
                "Point sortByColumn at an existing column in the model or remove it.",
                "tables/T.tmdl",
                70,
                93,
                8,
                3,
                8,
                26,
            ),
        ),
    ),
    (
        "duplicate_child",
        (
            Expected(
                "model.duplicate-child",
                Severity.ERROR,
                "Duplicate declaration of column 'A' in table 'T'.",
                "Each child object may be declared only once in a scope; remove the duplicate "
                "declaration.",
                "tables/B.tmdl",
                10,
                18,
                3,
                2,
                3,
                10,
            ),
        ),
    ),
    (
        "duplicate_declaration",
        (
            Expected(
                "model.duplicate-declaration",
                Severity.ERROR,
                "Declaration of table 'T' appears more than once in the same document.",
                "Keep each declaration once per document; move partial declarations to a "
                "separate document.",
                "tables/T.tmdl",
                39,
                46,
                6,
                1,
                6,
                8,
            ),
        ),
    ),
    (
        "duplicate_property",
        (
            Expected(
                "tmdl.duplicate-property",
                Severity.ERROR,
                "Property 'dataType' is declared more than once in column 'A'.",
                "Remove the duplicate property so each property appears once per object.",
                "tables/T.tmdl",
                40,
                55,
                5,
                3,
                5,
                18,
            ),
        ),
    ),
    (
        "duplicate_property_partial",
        (
            Expected(
                "tmdl.duplicate-property",
                Severity.ERROR,
                "Property 'isHidden' is declared more than once in table 'T'.",
                "Remove the duplicate property so each property appears once per object.",
                "tables/B.tmdl",
                10,
                18,
                3,
                2,
                3,
                10,
            ),
        ),
    ),
    (
        "duplicate_ref",
        (
            Expected(
                "model.duplicate-ref",
                Severity.ERROR,
                "Reference to table 'T' is declared more than once in model.tmdl.",
                "Remove the duplicate ref line; each object may be referenced once.",
                "model.tmdl",
                32,
                43,
                4,
                1,
                4,
                12,
            ),
        ),
    ),
    (
        "measure_missing_table",
        (
            Expected(
                "measure.missing-table",
                Severity.ERROR,
                "Measure 'Orphan' is not declared inside a table.",
                "Move the measure under an existing table declaration.",
                "tables/Orphan.tmdl",
                0,
                18,
                1,
                1,
                1,
                19,
            ),
        ),
    ),
    (
        "missing_ref_target",
        (
            Expected(
                "model.missing-ref-target",
                Severity.ERROR,
                "Level 'L' references missing column 'Missing'.",
                "Point the level at an existing column in its table.",
                "tables/T.tmdl",
                65,
                80,
                8,
                4,
                8,
                19,
            ),
        ),
    ),
    (
        "relationship_duplicate",
        (
            Expected(
                "relationship.duplicate",
                Severity.ERROR,
                "Relationship duplicates the endpoint pair 'T.A' -> 'U.C'.",
                "Keep only one relationship for each ordered endpoint pair.",
                "relationships.tmdl",
                83,
                132,
                5,
                1,
                5,
                50,
            ),
        ),
    ),
    (
        "relationship_missing_endpoint",
        (
            Expected(
                "relationship.missing-endpoint",
                Severity.ERROR,
                "Relationship fromColumn endpoint 'T.Missing' references missing column "
                "'Missing' in table 'T'.",
                "Point the relationship endpoint at an existing table and column.",
                "relationships.tmdl",
                51,
                72,
                2,
                2,
                2,
                23,
            ),
            Expected(
                "relationship.missing-endpoint",
                Severity.ERROR,
                "Relationship is missing a toColumn endpoint.",
                "Add 'toColumn: Table.Column' to the relationship.",
                "relationships.tmdl",
                89,
                138,
                5,
                1,
                5,
                50,
            ),
        ),
    ),
    (
        "unsafe_filename",
        (
            Expected(
                "model.unsafe-filename",
                Severity.ERROR,
                "Object name 'CON' is not safe as a cross-platform filename.",
                "Rename the object to a safe filename without path separators, reserved "
                "characters, trailing dots or spaces, or Windows device names.",
                "tables/T.tmdl",
                0,
                11,
                1,
                1,
                1,
                12,
            ),
        ),
    ),
    (
        "warnings_only",
        (
            Expected(
                "model.dangling-ref",
                Severity.WARNING,
                "Reference to table 'Missing' has no matching declaration.",
                "Declare the referenced object or remove the ref line from model.tmdl.",
                "model.tmdl",
                28,
                45,
                4,
                1,
                4,
                18,
            ),
            Expected(
                "model.orphan-file",
                Severity.WARNING,
                "Document declares table 'Orphan' without a matching ref in model.tmdl.",
                "Add 'ref table Orphan' to model.tmdl or remove the unreferenced document.",
                "tables/Orphan.tmdl",
                0,
                12,
                1,
                1,
                1,
                13,
            ),
            Expected(
                "table.no-columns",
                Severity.WARNING,
                "Table 'Orphan' has no columns.",
                "Add at least one column to the table.",
                "tables/Orphan.tmdl",
                0,
                12,
                1,
                1,
                1,
                13,
            ),
            Expected(
                "measure.empty-expression",
                Severity.WARNING,
                "Measure 'Empty' has an empty expression.",
                "Add a DAX expression to the measure.",
                "tables/T.tmdl",
                40,
                53,
                6,
                2,
                6,
                15,
            ),
        ),
    ),
)


@pytest.mark.parametrize(
    ("case", "expected"),
    DOMAIN_CASES,
    ids=[case[0] for case in DOMAIN_CASES],
)
def test_model_rules_emit_exact_documented_diagnostics(
    case: str,
    expected: tuple[Expected, ...],
) -> None:
    diagnostics = _validated_diagnostics(case)
    assert len(diagnostics) == len(expected)
    for actual, wanted in zip(diagnostics, expected, strict=True):
        _assert_diagnostic(actual, wanted)


def test_every_tmdl_and_model_code_has_an_exact_fixture_test() -> None:
    covered = {case[1] for case in PARSER_CASES} | {
        diagnostic.id for _, expected in DOMAIN_CASES for diagnostic in expected
    }
    catalogue = {
        spec.code
        for spec in CODE_REGISTRY
        if spec.category in {CodeCategory.TMDL_MODEL_ERROR, CodeCategory.TMDL_MODEL_WARNING}
    }
    assert covered == catalogue


DOMAIN_RULE_IDS = {
    "tmdl.duplicate-property",
    "model.duplicate-declaration",
    "model.duplicate-child",
    "model.duplicate-ref",
    "model.missing-ref-target",
    "model.ambiguous-relationship-file",
    "model.unsafe-filename",
    "relationship.missing-endpoint",
    "relationship.duplicate",
    "column.missing-sort-target",
    "measure.missing-table",
    "model.dangling-ref",
    "model.orphan-file",
    "table.no-columns",
    "measure.empty-expression",
}


def test_rule_registry_is_static_and_matches_the_canonical_code_registry() -> None:
    assert isinstance(RULES, tuple)
    assert {rule.id for rule in RULES} == DOMAIN_RULE_IDS
    for rule in RULES:
        expected_category = (
            CodeCategory.TMDL_MODEL_ERROR
            if rule.severity is Severity.ERROR
            else CodeCategory.TMDL_MODEL_WARNING
        )
        assert get_code_spec(rule.id).category is expected_category


def test_validate_snapshot_stamps_registered_rule_id_and_severity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def mismatched_check(snapshot: Snapshot) -> tuple[Diagnostic, ...]:
        del snapshot
        return (
            Diagnostic(
                id="table.no-columns",
                severity=Severity.WARNING,
                message="mismatched",
            ),
        )

    monkeypatch.setattr(
        rules_module,
        "RULES",
        (Rule(id="model.orphan-file", severity=Severity.ERROR, check=mismatched_check),),
    )
    result = validate_snapshot(Snapshot())
    assert len(result) == 1
    assert result[0].id == "model.orphan-file"
    assert result[0].severity is Severity.ERROR


def test_duplicate_diagnostic_exposes_both_spans_in_details() -> None:
    diagnostics = _validated_diagnostics("duplicate_property")
    assert len(diagnostics) == 1
    diagnostic = diagnostics[0]
    assert diagnostic.related_sources
    assert diagnostic.details_dict() == {
        "first_file": "tables/T.tmdl",
        "first_start_offset": 21,
        "first_end_offset": 37,
        "first_start_line": 4,
        "first_start_column": 3,
        "first_end_line": 4,
        "first_end_column": 19,
    }
