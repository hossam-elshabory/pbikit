"""End-to-end ``measure add`` and ``measure list`` behavior, bytes, and safety gates."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from click.testing import CliRunner, Result

from pbikit.cli import cli

if TYPE_CHECKING:
    from pathlib import Path


def _write_model(root: Path, table_text: str, *, model_text: str | None = None) -> Path:
    definition = root / "definition"
    tables = definition / "tables"
    tables.mkdir(parents=True, exist_ok=True)
    (definition / "model.tmdl").write_text(
        model_text if model_text is not None else "model M\n\nref table T\n",
        encoding="utf-8",
        newline="\n",
    )
    (tables / "T.tmdl").write_text(table_text, encoding="utf-8", newline="\n")
    return root


def _invoke(*args: str) -> Result:
    return CliRunner().invoke(cli, ("measure", *args))


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_measure_add_renders_canonical_inline_properties_description_and_quoting(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        "table T\n\tcolumn A\n\t\tdataType: int64\n",
    )
    result = _invoke(
        "add",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "O'Brien %",
        "--expression",
        "SUM(T[A])\n",
        "--format-string",
        '0.0"x"',
        "--display-folder",
        " Folder",
        "--description",
        "Line one\n\nLine three",
        "--is-hidden",
        "--json",
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["data"]["plan"]["changes"][0]["operation"] == (
        "add measure 'O'Brien %' to table 'T'"
    )
    assert payload["data"]["changed_files"] == ["tables/T.tmdl"]
    expected = (
        "table T\n"
        "\tcolumn A\n"
        "\t\tdataType: int64\n"
        "\n"
        "\t/// Line one\n"
        "\t///\n"
        "\t/// Line three\n"
        "\tmeasure 'O''Brien %' = SUM(T[A])\n"
        '\t\tformatString: "0.0""x"""\n'
        '\t\tdisplayFolder: " Folder"\n'
        "\t\tisHidden\n"
    )
    assert (model / "definition" / "tables" / "T.tmdl").read_text(encoding="utf-8") == expected


def test_measure_add_renders_reserved_name_quoted_and_multiline_indented(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        "table T\n\tcolumn A\n\t\tdataType: int64\n",
    )
    result = _invoke(
        "add",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "table",
        "--expression",
        "VAR x = SUM(T[A])\nRETURN\n    x * 2",
        "--json",
    )
    assert result.exit_code == 0, result.output
    expected = (
        "table T\n"
        "\tcolumn A\n"
        "\t\tdataType: int64\n"
        "\n"
        "\tmeasure 'table' =\n"
        "\t\t\tVAR x = SUM(T[A])\n"
        "\t\t\tRETURN\n"
        "\t\t\t    x * 2\n"
    )
    assert (model / "definition" / "tables" / "T.tmdl").read_text(encoding="utf-8") == expected


def test_measure_add_fences_expressions_that_cannot_round_trip_when_indented(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        "table T\n\tcolumn A\n\t\tdataType: int64\n",
    )
    result = _invoke(
        "add",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "Fence",
        "--expression",
        "SUM(T[A])   \n",
        "--json",
    )
    assert result.exit_code == 0, result.output
    expected = (
        "table T\n"
        "\tcolumn A\n"
        "\t\tdataType: int64\n"
        "\n"
        "\tmeasure Fence = ```\n"
        "\t\tSUM(T[A])   \n"
        "\t\t```\n"
    )
    assert (model / "definition" / "tables" / "T.tmdl").read_text(encoding="utf-8") == expected


def test_measure_add_dry_run_and_noop_touch_no_files_or_temp_files(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        "table T\n\tcolumn A\n\t\tdataType: int64\n",
    )
    table_file = model / "definition" / "tables" / "T.tmdl"
    before = _snapshot(model)
    dry = _invoke(
        "add",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--expression",
        "SUM(T[A])",
        "--dry-run",
        "--json",
    )
    assert dry.exit_code == 0, dry.output
    payload = json.loads(dry.stdout)
    assert payload["data"]["applied"] is False
    assert payload["data"]["changed_files"] == []
    assert payload["data"]["plan"]["changes"]
    assert _snapshot(model) == before
    assert not list(model.rglob("*.tmp"))
    assert not list(model.rglob(".*pbikit*"))

    applied = _invoke(
        "add",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--expression",
        "SUM(T[A])",
        "--json",
    )
    assert applied.exit_code == 0, applied.output
    mtime = table_file.stat().st_mtime_ns
    after_apply = _snapshot(model)
    again = _invoke(
        "add",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--expression",
        "SUM(T[A])",
        "--json",
    )
    assert again.exit_code == 0, again.output
    payload = json.loads(again.stdout)
    assert payload["data"]["plan"] == {"changes": [], "diagnostics": []}
    assert payload["data"]["applied"] is False
    assert payload["data"]["changed_files"] == []
    assert _snapshot(model) == after_apply
    assert table_file.stat().st_mtime_ns == mtime


def test_measure_add_expression_file_stdin_and_conflict_failures(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        "table T\n\tcolumn A\n\t\tdataType: int64\n",
    )
    expression_file = tmp_path / "expr.dax"
    expression_file.write_text("SUM(T[A])\n", encoding="utf-8", newline="\n")
    from_file = _invoke(
        "add",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "FromFile",
        "--expression-file",
        str(expression_file),
        "--json",
    )
    assert from_file.exit_code == 0, from_file.output
    from_stdin = CliRunner().invoke(
        cli,
        (
            "measure",
            "add",
            "--model",
            str(model),
            "--table",
            "T",
            "--name",
            "FromStdin",
            "--expression-file",
            "-",
            "--json",
        ),
        input="SUM(T[A])\n",
    )
    assert from_stdin.exit_code == 0, from_stdin.output
    conflict = _invoke(
        "add",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "Conflict",
        "--expression",
        "SUM(T[A])",
        "--expression-file",
        str(expression_file),
        "--json",
    )
    assert conflict.exit_code == 2
    payload = json.loads(conflict.stdout)
    assert payload["error"]["code"] == "cli.usage.conflicting-options"


def test_measure_add_refuses_hard_syntax_errors_before_planning(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        "table T\n\tcolumn A\n\t\tdataType: int64\n",
    )
    (model / "definition" / "tables" / "Bad.tmdl").write_text(
        "table 'Bad\n",
        encoding="utf-8",
        newline="\n",
    )
    before = _snapshot(model)
    result = _invoke(
        "add",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--expression",
        "SUM(T[A])",
        "--json",
    )
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "validation.failed"
    assert "tmdl.syntax.unclosed-quote" in {item["id"] for item in payload["error"]["diagnostics"]}
    assert _snapshot(model) == before


def test_measure_add_downgrades_unrelated_existing_error_and_blocks_new_errors(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "Broken.SemanticModel",
        "table T\n\tcolumn A\n\t\tdataType: int64\n",
        model_text="model M\n\nref table T\nref table T\n",
    )
    allowed = _invoke(
        "add",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--expression",
        "SUM(T[A])",
        "--json",
    )
    assert allowed.exit_code == 0, allowed.output
    payload = json.loads(allowed.stdout)
    warning = next(item for item in payload["warnings"] if item["id"] == "model.duplicate-ref")
    assert warning["severity"] == "warning"
    assert warning["details"]["original_severity"] == "error"

    other = _write_model(
        tmp_path / "NewError.SemanticModel",
        "table T\n\tcolumn A\n\t\tdataType: int64\n",
    )
    table_file = other / "definition" / "tables" / "T.tmdl"
    before = table_file.read_bytes()
    blocked = _invoke(
        "add",
        "--model",
        str(other),
        "--table",
        "T",
        "--name",
        "Bad",
        "--expression",
        "SUM(Missing[A])",
        "--json",
    )
    assert blocked.exit_code == 1
    payload = json.loads(blocked.stdout)
    assert payload["error"]["code"] == "validation.failed"
    assert [item["id"] for item in payload["error"]["diagnostics"]] == [
        "dax.reference.unknown-table"
    ]
    assert table_file.read_bytes() == before


def test_measure_list_filters_by_table_and_human_summarizes_expression(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        (
            "table T\n"
            "\tcolumn A\n"
            "\t\tdataType: int64\n"
            "\n"
            "\tmeasure LongName =\n"
            "\t\t\tVAR total =\n"
            "\t\t\t\tSUM(T[A])\n"
            "\t\t\tRETURN total + 1\n"
        ),
        model_text="model M\n\nref table T\n",
    )
    definition = model / "definition"
    (definition / "tables" / "U.tmdl").write_text(
        "table U\n\tcolumn B\n\t\tdataType: int64\n\n\tmeasure Other = 1\n",
        encoding="utf-8",
        newline="\n",
    )
    json_result = _invoke("list", "--model", str(model), "--table", "T", "--json")
    assert json_result.exit_code == 0, json_result.output
    payload = json.loads(json_result.stdout)
    assert payload["data"]["table"] == "T"
    assert [item["name"] for item in payload["data"]["measures"]] == ["LongName"]
    assert payload["data"]["measures"][0]["expression"] == (
        "VAR total =\n\tSUM(T[A])\nRETURN total + 1"
    )

    all_result = _invoke("list", "--model", str(model), "--json")
    assert all_result.exit_code == 0, all_result.output
    names = [item["name"] for item in json.loads(all_result.stdout)["data"]["measures"]]
    assert names == ["LongName", "Other"]

    human = _invoke("list", "--model", str(model), "--table", "T")
    assert human.exit_code == 0, human.output
    assert "LongName" in human.stdout
    assert "VAR total =\n" not in human.stdout
    assert "VAR total = SUM(T[A]) RETURN total + 1" in human.stdout
    assert "\x1b[" not in human.stdout


def test_measure_list_returns_canonical_table_for_empty_table_filter(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        "table 'Ventes Éclair'\n\tcolumn A\n\t\tdataType: int64\n",
    )
    result = _invoke(
        "list",
        "--model",
        str(model),
        "--table",
        "ventes éclair",
        "--json",
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["data"]["table"] == "Ventes Éclair"
    assert payload["data"]["measures"] == []


def test_measure_list_missing_table_fails_closed(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        "table T\n\tcolumn A\n\t\tdataType: int64\n",
    )
    result = _invoke("list", "--model", str(model), "--table", "Nope", "--json")
    assert result.exit_code == 1
    assert json.loads(result.stdout)["error"]["code"] == "table.not-found"


def test_measure_add_downgrades_unrelated_error_inside_target_table(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        ("table T\n\tcolumn A\n\t\tdataType: int64\n\t\tsortByColumn: Missing\n"),
    )
    result = _invoke(
        "add",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--expression",
        "SUM(T[A])",
        "--json",
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    warning = next(
        item for item in payload["warnings"] if item["id"] == "column.missing-sort-target"
    )
    assert warning["severity"] == "warning"
    assert warning["details"]["original_severity"] == "error"


def test_measure_add_refuses_cross_document_duplicate_child_scope(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        "table T\n\tcolumn A\n\t\tdataType: int64\n\n\tmeasure Dup = 1\n",
        model_text="model M\n\nref table T\n",
    )
    (model / "definition" / "tables" / "T2.tmdl").write_text(
        "table T\n\n\tmeasure Dup = 2\n",
        encoding="utf-8",
        newline="\n",
    )
    before = _snapshot(model)
    result = _invoke(
        "add",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--expression",
        "SUM(T[A])",
        "--json",
    )
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "validation.failed"
    assert "model.duplicate-child" in {item["id"] for item in payload["error"]["diagnostics"]}
    assert _snapshot(model) == before


def test_measure_add_rejects_empty_names_as_usage_error(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        "table T\n\tcolumn A\n\t\tdataType: int64\n",
    )
    result = _invoke(
        "add",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "",
        "--expression",
        "SUM(T[A])",
        "--json",
    )
    assert result.exit_code == 2
    assert json.loads(result.stdout)["error"]["code"] == "cli.usage.invalid-value"


def test_measure_add_fences_expression_with_leading_indentation(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        "table T\n\tcolumn A\n\t\tdataType: int64\n",
    )
    result = _invoke(
        "add",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "Leading",
        "--expression",
        "  SUM(T[A])",
        "--json",
    )
    assert result.exit_code == 0, result.output
    text = (model / "definition" / "tables" / "T.tmdl").read_text(encoding="utf-8")
    assert "\tmeasure Leading = ```\n\t\t  SUM(T[A])\n\t\t```\n" in text
