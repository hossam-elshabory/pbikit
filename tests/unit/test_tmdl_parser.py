"""Lossless TMDL scanner behavior: spans, expressions, warnings, and failures."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from pbikit.adapters.tmdl.parser import ParsedTmdl, parse_tmdl, read_tmdl
from pbikit.domain.document import IndentStyle, NodeKind, TmdlNode
from pbikit.domain.values import DocumentId, ExpressionForm, ExpressionLanguage, Severity

SNIPPET_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "snippets" / "tmdl"


def _load(name: str) -> tuple[ParsedTmdl, bytes]:
    path = SNIPPET_DIR / name
    data = path.read_bytes()
    return read_tmdl(DocumentId(name), data), data


def _diagnostic_ids(parsed: ParsedTmdl) -> list[str]:
    return [diagnostic.id for diagnostic in parsed.diagnostics]


def _find_declaration(parsed: ParsedTmdl, keyword: str, name: str) -> TmdlNode:
    for node in parsed.document.nodes:
        for descendant in node.walk():
            if (
                descendant.kind is NodeKind.DECLARATION
                and descendant.keyword == keyword
                and descendant.name is not None
                and descendant.name.value == name
            ):
                return descendant
    message = f"declaration not found: {keyword} {name}"
    raise AssertionError(message)


def test_valid_snippets_round_trip_byte_identically_without_errors() -> None:
    valid_paths = sorted(SNIPPET_DIR.glob("valid_*.tmdl"))
    assert valid_paths
    for path in valid_paths:
        parsed, data = _load(path.name)
        assert parsed.document.to_bytes() == data
        assert all(item.severity is Severity.WARNING for item in parsed.diagnostics)
        assert any(item.id == "tmdl.document-comment" for item in parsed.diagnostics)


def test_parser_preserves_lf_crlf_bom_and_missing_final_newline() -> None:
    base = "table T\n\tcolumn A\n\t\tdataType: string\n"
    variants = {
        "lf": base.encode("utf-8"),
        "crlf": base.replace("\n", "\r\n").encode("utf-8"),
        "bom": b"\xef\xbb\xbf" + base.encode("utf-8"),
        "no_final_newline": base.rstrip("\n").encode("utf-8"),
    }
    for name, data in variants.items():
        parsed = read_tmdl(DocumentId(f"{name}.tmdl"), data)
        assert not parsed.diagnostics
        assert parsed.document.to_bytes() == data
        assert parsed.document.has_bom is (name == "bom")
        assert parsed.document.has_final_newline is (name != "no_final_newline")
        expected_eol = "\r\n" if name == "crlf" else "\n"
        assert parsed.document.eol_style == expected_eol


def test_parser_accepts_consistent_spaces_indentation() -> None:
    parsed, _ = _load("valid_spaces_indent.tmdl")
    assert parsed.document.indent_style is IndentStyle.SPACES
    assert parsed.document.indent_width == 2
    table = _find_declaration(parsed, "table", "Sales")
    assert table.name is not None


def test_parser_preserves_tabs_and_expressions_in_all_forms() -> None:
    parsed, _ = _load("valid_expressions_inline_indented_fenced.tmdl")
    assert parsed.document.indent_style is IndentStyle.TABS
    inline = _find_declaration(parsed, "measure", "Inline")
    indented = _find_declaration(parsed, "measure", "Indented")
    fenced = _find_declaration(parsed, "measure", "Fenced")
    assert inline.expression is not None
    assert inline.expression.form is ExpressionForm.INLINE
    assert inline.expression.value == "SUM(T[Amount])"
    assert inline.expression.language is ExpressionLanguage.DAX
    assert indented.expression is not None
    assert indented.expression.form is ExpressionForm.INDENTED
    assert indented.expression.value == "SUM(\n\tT[Amount]\n)"
    assert fenced.expression is not None
    assert fenced.expression.form is ExpressionForm.FENCED
    assert fenced.expression.value == "SUM(T[Amount])\n"
    source = _find_declaration(parsed, "partition", "P")
    source_property = source.find_property("source")
    assert source_property is not None
    assert source_property.expression is not None
    assert source_property.expression.form is ExpressionForm.INDENTED
    assert source_property.expression.language is ExpressionLanguage.M
    assert source_property.expression.value == (
        'let\n\tSource = Sql.Database("srv", "db")\nin\n\tSource'
    )


def test_fenced_body_keeps_comments_verbatim_without_document_comment_warning() -> None:
    parsed, _ = _load("valid_fenced_comment_payload.tmdl")
    comment_ids = [item.id for item in parsed.diagnostics if item.id == "tmdl.document-comment"]
    assert len(comment_ids) == 1
    measure = _find_declaration(parsed, "measure", "Commented")
    assert measure.expression is not None
    assert measure.expression.value == (
        "-- inside fenced expression\n// also inside\nVAR x = 1\nRETURN x"
    )


def test_attached_description_block_is_part_of_declaration_span() -> None:
    parsed, _ = _load("valid_descriptions.tmdl")
    table = _find_declaration(parsed, "table", "Sales")
    assert table.description is not None
    assert table.description.text == ("Fact table for sales transactions\nSecond description line")
    assert table.span.start_line == 2
    assert table.span.end_line >= 4
    measure = _find_declaration(parsed, "measure", "Revenue YTD")
    assert measure.description is not None
    assert measure.description.text == "Year-to-date revenue"


def test_detached_descriptions_are_preserved_with_advisory_warnings() -> None:
    parsed, data = _load("tolerant_detached_description.tmdl")
    assert parsed.document.to_bytes() == data
    detached = [item for item in parsed.diagnostics if item.id == "tmdl.detached-description"]
    assert len(detached) == 2
    assert all(item.severity is Severity.WARNING for item in detached)
    assert any(node.kind is NodeKind.DESCRIPTION for node in parsed.document.nodes)


@pytest.mark.parametrize(
    ("filename", "expected_ids"),
    [
        (
            "tolerant_legacy_equals_property.tmdl",
            {"tmdl.legacy-delimiter"},
        ),
        (
            "tolerant_legacy_double_quoted_name.tmdl",
            {"tmdl.legacy-quoting"},
        ),
        (
            "tolerant_legacy_culture.tmdl",
            {"tmdl.legacy-culture-spelling"},
        ),
        (
            "tolerant_noncanonical_casing.tmdl",
            {"tmdl.noncanonical-casing"},
        ),
        (
            "tolerant_document_comment.tmdl",
            {"tmdl.document-comment"},
        ),
    ],
)
def test_tolerant_legacy_constructs_are_preserved_with_advisory_warnings(
    filename: str,
    expected_ids: set[str],
) -> None:
    parsed, data = _load(filename)
    assert parsed.document.to_bytes() == data
    ids = _diagnostic_ids(parsed)
    assert expected_ids <= set(ids)
    assert all(item.severity is Severity.WARNING for item in parsed.diagnostics)


def test_unknown_property_and_unknown_construct_are_opaque_with_warnings() -> None:
    parsed, data = _load("tolerant_unknown_construct.tmdl")
    assert parsed.document.to_bytes() == data
    unknown = [item for item in parsed.diagnostics if item.id == "tmdl.unknown-property"]
    assert len(unknown) == 3
    assert all(item.severity is Severity.WARNING for item in unknown)
    opaque_nodes = [
        node
        for root in parsed.document.nodes
        for node in root.walk()
        if node.kind is NodeKind.OPAQUE
    ]
    assert len(opaque_nodes) == 1
    assert opaque_nodes[0].raw_text == "customObject Thing"
    assert any(child.property_key == "inner" for child in opaque_nodes[0].children)


@pytest.mark.parametrize(
    ("filename", "expected_id"),
    [
        ("malformed_unclosed_quote.tmdl", "tmdl.syntax.unclosed-quote"),
        ("malformed_unclosed_fence.tmdl", "tmdl.syntax.unclosed-fence"),
        ("malformed_unclosed_expression.tmdl", "tmdl.syntax.unclosed-expression"),
        ("malformed_mixed_indentation.tmdl", "tmdl.syntax.mixed-indentation"),
        ("malformed_bad_indent.tmdl", "tmdl.syntax.bad-indent"),
        ("malformed_unclosed_text_value.tmdl", "tmdl.syntax.unclosed-quote"),
    ],
)
def test_hard_syntax_failures_emit_documented_diagnostics(
    filename: str,
    expected_id: str,
) -> None:
    parsed, _ = _load(filename)
    errors = [item for item in parsed.diagnostics if item.severity is Severity.ERROR]
    assert [item.id for item in errors] == [expected_id]
    error = errors[0]
    assert error.source is not None
    assert error.source.document == DocumentId(filename)
    assert error.source.start_line >= 1
    assert error.source.start_column >= 1
    assert error.hint is not None


def test_unsupported_encoding_fails_closed() -> None:
    vietnamese_text = "table T\n\tcolumn A\n"
    utf16 = b"\xff\xfe" + vietnamese_text.encode("utf-16-le")
    parsed = read_tmdl(DocumentId("tables/Bad.tmdl"), utf16)
    assert parsed.document.to_bytes() == b""
    encoding = [item for item in parsed.diagnostics if item.id == "tmdl.encoding.unsupported"]
    assert len(encoding) == 1
    assert encoding[0].severity is Severity.ERROR
    assert encoding[0].hint is not None
    assert encoding[0].source is not None
    assert encoding[0].source.document == DocumentId("tables/Bad.tmdl")


def test_source_ref_offsets_map_to_code_points_and_crlf_counts_once() -> None:
    text = 'table T\r\n\tcolumn A\r\n\t\tformatString: "unterminated\r\n'
    parsed = parse_tmdl(DocumentId("T.tmdl"), text)
    error = next(item for item in parsed.diagnostics if item.id == "tmdl.syntax.unclosed-quote")
    assert error.source is not None
    assert error.source.start_line == 3
    assert error.source.start_column == 17
    assert text[error.source.start : error.source.end].startswith('"unterminated')


def test_changed_property_bare_declaration_with_default_property_is_valid() -> None:
    text = "table T\n\tcolumn A\n\t\tchangedProperty = IsHidden\n"
    parsed = parse_tmdl(DocumentId("T.tmdl"), text)

    assert not [item for item in parsed.diagnostics if item.severity is Severity.ERROR]
    table = next(node for node in parsed.document.nodes if node.kind is NodeKind.DECLARATION)
    column = next(
        child for child in table.children if child.name is not None and child.name.value == "A"
    )
    changed = next(child for child in column.children if child.keyword == "changedProperty")
    assert changed.name is None
    assert changed.value == "IsHidden"


def test_empty_quoted_name_fails_closed_without_raising() -> None:
    parsed = parse_tmdl(DocumentId("T.tmdl"), "table ''\n")

    errors = [item for item in parsed.diagnostics if item.severity is Severity.ERROR]
    assert [item.id for item in errors] == ["tmdl.syntax.unclosed-quote"]
    assert "empty" in errors[0].message.lower()


def test_detail_rows_definition_is_parsed_as_an_indented_expression_property() -> None:
    text = "table T\n\tmeasure M = 1\n\t\tdetailRowsDefinition =\n\t\t\t\tDETAILROWS([M])\n"
    parsed = parse_tmdl(DocumentId("T.tmdl"), text)

    assert not [item for item in parsed.diagnostics if item.severity is Severity.ERROR]
    assert not [item for item in parsed.diagnostics if item.id == "tmdl.legacy-delimiter"]
    table = next(node for node in parsed.document.nodes if node.kind is NodeKind.DECLARATION)
    measure = next(
        child for child in table.children if child.name is not None and child.name.value == "M"
    )
    property_node = measure.find_property("detailRowsDefinition")
    assert property_node is not None
    assert property_node.expression is not None
    assert property_node.expression.form is ExpressionForm.INDENTED
    assert property_node.expression.language is ExpressionLanguage.DAX
    assert property_node.expression.value == "DETAILROWS([M])"


def test_utf16_without_bom_is_rejected_as_unsupported_encoding() -> None:
    data = "table T\n\tcolumn A\n".encode("utf-16-le")
    parsed = read_tmdl(DocumentId("T.tmdl"), data)

    ids = [item.id for item in parsed.diagnostics]
    assert ids == ["tmdl.encoding.unsupported"]
    assert parsed.document.to_bytes() == b""


def test_large_generated_document_and_8kb_line_fixture_scan_under_generous_guard() -> None:
    lines = ["table Large"]
    for index in range(1500):
        lines.extend((f"\tcolumn Column{index}", "\t\tdataType: string"))
    large_data = ("\n".join(lines) + "\n").encode("utf-8")
    large_line = (SNIPPET_DIR / "valid_unicode_large_line.tmdl").read_bytes()

    started = time.perf_counter()
    large = read_tmdl(DocumentId("tables/Large.tmdl"), large_data)
    long_line = read_tmdl(DocumentId("tables/Unicode.tmdl"), large_line)
    elapsed = time.perf_counter() - started

    assert not [item for item in large.diagnostics if item.severity is Severity.ERROR]
    assert len(large.document.top_level_declarations()) == 1
    assert large.document.to_bytes() == large_data
    assert not [item for item in long_line.diagnostics if item.severity is Severity.ERROR]
    assert long_line.document.to_bytes() == large_line
    assert max(len(line) for line in large_line.splitlines()) >= 8192
    assert len(large_data.splitlines()) == 3001
    assert elapsed < 1.5, f"large TMDL scan took {elapsed:.3f}s"


@pytest.mark.parametrize(
    ("text", "expected_message"),
    [
        ("ref !!!\n", "ref line is missing an object kind and name."),
        ("ref table\n", "ref line is missing an object name."),
    ],
)
def test_incomplete_ref_lines_fail_closed_with_diagnostic(
    text: str,
    expected_message: str,
) -> None:
    parsed = parse_tmdl(DocumentId("model.tmdl"), text)

    errors = [item for item in parsed.diagnostics if item.severity is Severity.ERROR]
    assert len(errors) == 1
    assert errors[0].id == "tmdl.syntax.unclosed-quote"
    assert errors[0].message == expected_message
    assert errors[0].hint is not None


def test_declaration_keyword_without_name_fails_closed() -> None:
    parsed = parse_tmdl(DocumentId("T.tmdl"), "table\n")

    errors = [item for item in parsed.diagnostics if item.severity is Severity.ERROR]
    assert [item.id for item in errors] == ["tmdl.syntax.unclosed-quote"]
    assert errors[0].message == "Declaration 'table' is missing a name."
    assert errors[0].hint is not None


@pytest.mark.parametrize(
    ("text", "expected_message"),
    [
        (
            "table T\n\tmeasure M = ```dax\n",
            "A code fence must be opened on a line containing only ```.",
        ),
        (
            "table T\n\tmeasure M =\n\t\t\t```\n\t\t\tSUM(T[A])\n\t\t\t``` trailing\n",
            "Closing fence must contain only ``` with no trailing content.",
        ),
    ],
)
def test_malformed_expression_code_fences_fail_closed(
    text: str,
    expected_message: str,
) -> None:
    parsed = parse_tmdl(DocumentId("T.tmdl"), text)

    errors = [item for item in parsed.diagnostics if item.severity is Severity.ERROR]
    assert [item.id for item in errors] == ["tmdl.syntax.unclosed-fence"]
    assert errors[0].message == expected_message
    assert errors[0].hint is not None
