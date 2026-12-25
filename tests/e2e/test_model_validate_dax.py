"""End-to-end DAX validation: source mapping, calculated columns, and performance."""

from __future__ import annotations

import json
import time
from pathlib import Path

from click.testing import CliRunner, Result

from pbikit.adapters.dax import LocalDaxAnalyzer
from pbikit.adapters.tmdl.discovery import discover_model
from pbikit.adapters.tmdl.store import LocalModelStore
from pbikit.application.validate import validate_model
from pbikit.cli import cli


def _invoke(*args: str) -> Result:
    return CliRunner().invoke(cli, ("model", "validate", *args))


def _write_model(root: Path, model_text: str, tables: dict[str, str]) -> Path:
    definition = root / "definition"
    (definition / "tables").mkdir(parents=True)
    (definition / "model.tmdl").write_text(model_text, encoding="utf-8", newline="\n")
    for relative, text in tables.items():
        target = definition / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
    return root


def test_dax_diagnostics_map_through_inline_indented_and_fenced_expressions(
    tmp_path: Path,
) -> None:
    table_text = (
        "table Sales\n"
        "\tcolumn Quantity\n"
        "\t\tdataType: int64\n"
        "\tcolumn Computed = SUM(Missing[Quantity]) ! @\n"
        "\n"
        "\tmeasure Inline = SUM(Sales[Missing])\n"
        "\n"
        "\tmeasure Indented =\n"
        "\t\t\tCOUNTROWS(\n"
        "\t\t\t\tMissing\n"
        "\t\t\t)\n"
        "\n"
        "\tmeasure Fenced = ```\n"
        "\t\t-- comment inside fence\n"
        "\t\tSUM(Missing[Quantity])\n"
        "\t\t```\n"
    )
    model = _write_model(
        tmp_path / "Mapping.SemanticModel",
        "model Mapping\n\nref table Sales\n",
        {"tables/Sales.tmdl": table_text},
    )
    result = _invoke("--model", str(model), "--json")
    assert result.exit_code == 1, result.output
    payload = json.loads(result.stdout)
    diagnostics = payload["error"]["diagnostics"]
    assert [item["id"] for item in diagnostics] == [
        "dax.reference.unknown-member",
        "dax.reference.unknown-table",
        "dax.reference.unknown-table",
    ]
    inline_start = table_text.index("[Missing]")
    indented_start = table_text.index("\t\t\t\tMissing") + len("\t\t\t\t")
    fenced_start = table_text.index("\t\tSUM(Missing[Quantity])") + len("\t\tSUM(")
    expected = (
        (inline_start, inline_start + len("[Missing]")),
        (indented_start, indented_start + len("Missing")),
        (fenced_start, fenced_start + len("Missing")),
    )
    for item, (start, end) in zip(diagnostics, expected, strict=True):
        assert item["severity"] == "error"
        location = item["location"]
        assert location["file"] == "tables/Sales.tmdl"
        assert location["start"]["offset"] == start
        assert location["end"]["offset"] == end
        expected_line = table_text.count("\n", 0, start) + 1
        line_start = table_text.rfind("\n", 0, start) + 1
        assert location["start"]["line"] == expected_line
        assert location["start"]["column"] == start - line_start + 1
    assert all(item["id"] != "dax.lint.unexpected-token" for item in diagnostics)
    assert "dax." not in {diagnostic["id"] for diagnostic in payload["warnings"]}


def test_unquoted_accented_table_name_validates_without_dax_errors(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "UnicodeTable.SemanticModel",
        "model UnicodeTable\n\nref table VentesÉclair\n",
        {
            "tables/VentesÉclair.tmdl": (
                "table VentesÉclair\n"
                "\tcolumn Montant\n"
                "\t\tdataType: double\n"
                "\n"
                "\tmeasure Total = SUM(VentesÉclair[Montant])\n"
            )
        },
    )
    result = _invoke("--model", str(model), "--json")
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["data"] == {"valid": True, "error_count": 0, "warning_count": 0}
    assert payload["warnings"] == []


def test_dax_advisory_warning_exits_zero_and_appears_in_warnings(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "Advisory.SemanticModel",
        "model Advisory\n\nref table T\n",
        {
            "tables/T.tmdl": (
                "table T\n\tcolumn A\n\t\tdataType: int64\n\n\tmeasure Ratio = SUM([A]) / 2\n"
            )
        },
    )
    result = _invoke("--model", str(model), "--json")
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["error"] is None
    assert [item["id"] for item in payload["warnings"]] == [
        "dax.lint.unqualified-aggregator",
        "dax.lint.division-operator",
    ]
    assert payload["data"] == {"valid": True, "error_count": 0, "warning_count": 2}


def test_calculated_column_dax_is_preserved_and_never_linted(tmp_path: Path) -> None:
    expression = "SUM(Missing[Quantity]) ! @"
    model = _write_model(
        tmp_path / "CalcColumn.SemanticModel",
        "model CalcColumn\n\nref table T\n",
        {
            "tables/T.tmdl": (
                f"table T\n\tcolumn A\n\t\tdataType: string\n\tcolumn Computed = {expression}\n"
            )
        },
    )
    result = _invoke("--model", str(model), "--json")
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["data"] == {"valid": True, "error_count": 0, "warning_count": 0}
    assert payload["warnings"] == []

    validation = validate_model(
        model,
        cwd=Path.cwd(),
        store=LocalModelStore(),
        locate_model=discover_model,
        analyzer=LocalDaxAnalyzer(),
    )
    column = validation.loaded.snapshot.tables[0].columns[1]
    assert column.expression is not None
    assert column.expression.value == expression
    assert all(not diagnostic.id.startswith("dax.") for diagnostic in validation.diagnostics)


def test_calculated_column_tmdl_syntax_errors_still_fail_validation(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "CalcColumnSyntax.SemanticModel",
        "model CalcColumnSyntax\n\nref table T\n",
        {
            "tables/T.tmdl": (
                "table T\n\tcolumn A\n\t\tdataType: string\n\tcolumn Bad = ```\n\t\tSUM(T[A])\n"
            )
        },
    )
    result = _invoke("--model", str(model), "--json")
    assert result.exit_code == 1, result.output
    payload = json.loads(result.stdout)
    ids = [item["id"] for item in payload["error"]["diagnostics"]]
    assert "tmdl.syntax.unclosed-fence" in ids
    assert not any(diagnostic_id.startswith("dax.") for diagnostic_id in ids)


VALID_PERFORMANCE_EXPRESSIONS = (
    "SUM(T[A])",
    "DIVIDE(SUM(T[A]), COUNTROWS(T))",
    "VAR total = SUM(T[A]) RETURN total + SUM(T[B])",
    "CALCULATE(SUM(T[A]), T[B] > 0)",
    "IF(T[A] == 1, SUM(T[A]), SUM(T[B]))",
    "STDEV.P(T[A]) + NORM.S.DIST(1, TRUE)",
    "SUMX(T, T[A] * T[B])",
    "COALESCE(UNKNOWNFUNCTION(T[A]), 0)",
)


def test_comment_only_existing_measure_stays_a_tmdl_warning(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "CommentOnly.SemanticModel",
        "model CommentOnly\n\nref table T\n",
        {
            "tables/T.tmdl": (
                "table T\n\tcolumn A\n\t\tdataType: int64\n\n\tmeasure Todo = /* TODO */\n"
            )
        },
    )
    result = _invoke("--model", str(model), "--json")
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert [item["id"] for item in payload["warnings"]] == ["measure.empty-expression"]
    assert payload["data"] == {"valid": True, "error_count": 0, "warning_count": 1}


def test_valid_inline_indented_and_fenced_measures_validate_without_hard_errors(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "ValidForms.SemanticModel",
        "model ValidForms\n\nref table T\n",
        {
            "tables/T.tmdl": (
                "table T\n"
                "\tcolumn A\n"
                "\t\tdataType: int64\n"
                "\tcolumn B\n"
                "\t\tdataType: int64\n"
                "\n"
                "\tmeasure Inline = SUM(T[A])\n"
                "\n"
                "\tmeasure Indented =\n"
                "\t\t\tVAR total = SUM(T[A])\n"
                "\t\t\tRETURN DIVIDE(total, COUNTROWS(T))\n"
                "\n"
                "\tmeasure Fenced = ```\n"
                "\t\t-- comment inside valid fenced expression\n"
                "\t\tSUMX(\n"
                "\t\t\tT,\n"
                "\t\t\tT[A] * T[B]\n"
                "\t\t)\n"
                "\t\t```\n"
            )
        },
    )
    result = _invoke("--model", str(model), "--json")
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["error"] is None
    assert payload["data"] == {"valid": True, "error_count": 0, "warning_count": 0}


def test_generated_500_measure_corpus_validates_under_generous_time_guard(
    tmp_path: Path,
) -> None:
    measure_lines = [
        "\tmeasure M"
        f"{index} = {VALID_PERFORMANCE_EXPRESSIONS[index % len(VALID_PERFORMANCE_EXPRESSIONS)]}"
        for index in range(500)
    ]
    table_text = (
        "table T\n"
        "\tcolumn A\n"
        "\t\tdataType: int64\n"
        "\tcolumn B\n"
        "\t\tdataType: int64\n"
        "\n" + "\n".join(measure_lines) + "\n"
    )
    model = _write_model(
        tmp_path / "Perf.SemanticModel",
        "model Perf\n\nref table T\n",
        {"tables/T.tmdl": table_text},
    )
    started = time.perf_counter()
    validation = validate_model(
        model,
        cwd=Path.cwd(),
        store=LocalModelStore(),
        locate_model=discover_model,
        analyzer=LocalDaxAnalyzer(),
    )
    elapsed = time.perf_counter() - started
    assert validation.errors == ()
    assert sum(1 for diagnostic in validation.warnings if diagnostic.id.startswith("dax.")) == 0
    assert elapsed < 1.5, f"500-measure validation took {elapsed:.3f}s"
