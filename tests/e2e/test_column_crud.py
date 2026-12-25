"""End-to-end column CRUD: calculated/data forms, updates, deletion, and safety."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner, Result

from pbikit.cli import cli

if TYPE_CHECKING:
    from pathlib import Path


def _write_model(
    root: Path,
    *,
    model_text: str = "model M\n\nref table T\n",
    tables: dict[str, str] | None = None,
    relationships_text: str | None = None,
) -> Path:
    definition = root / "definition"
    tables_dir = definition / "tables"
    tables_dir.mkdir(parents=True, exist_ok=True)
    (definition / "model.tmdl").write_text(model_text, encoding="utf-8", newline="\n")
    for filename, content in (
        tables or {"T.tmdl": "table T\n\tcolumn A\n\t\tdataType: int64\n"}
    ).items():
        (tables_dir / filename).write_text(content, encoding="utf-8", newline="\n")
    if relationships_text is not None:
        (definition / "relationships.tmdl").write_text(
            relationships_text, encoding="utf-8", newline="\n"
        )
    return root


def _invoke(*args: str) -> Result:
    return CliRunner().invoke(cli, ("column", *args))


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_column_add_data_form_renders_all_fields_in_canonical_order(tmp_path: Path) -> None:
    model = _write_model(tmp_path / "M.SemanticModel")
    result = _invoke(
        "add",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "Data Col",
        "--data-type",
        "int64",
        "--source-column",
        "Source Name",
        "--format-string",
        "#,0",
        "--display-folder",
        "Folder",
        "--description",
        "Line one\n\nLine three",
        "--summarize-by",
        "sum",
        "--sort-by-column",
        "A",
        "--is-hidden",
        "--json",
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["data"]["plan"]["changes"][0]["operation"] == (
        "add column 'Data Col' to table 'T'"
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
        "\tcolumn 'Data Col'\n"
        "\t\tdataType: int64\n"
        "\t\tsourceColumn: 'Source Name'\n"
        '\t\tformatString: "#,0"\n'
        '\t\tdisplayFolder: "Folder"\n'
        "\t\tsummarizeBy: sum\n"
        "\t\tsortByColumn: A\n"
        "\t\tisHidden\n"
    )
    assert (model / "definition" / "tables" / "T.tmdl").read_text(encoding="utf-8") == expected


def test_column_add_calculated_form_renders_expression_and_properties(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        tables={"T.tmdl": "table T\n\tcolumn A\n\t\tdataType: int64\n"},
    )
    result = _invoke(
        "add",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "Calc",
        "--expression",
        "VAR x = SUM(T[A])\nRETURN x * 2",
        "--description",
        "Calc description",
        "--format-string",
        "#,0",
        "--display-folder",
        "F",
        "--summarize-by",
        "none",
        "--sort-by-column",
        "A",
        "--is-hidden",
        "--json",
    )
    assert result.exit_code == 0, result.output
    expected = (
        "table T\n"
        "\tcolumn A\n"
        "\t\tdataType: int64\n"
        "\n"
        "\t/// Calc description\n"
        "\tcolumn Calc =\n"
        "\t\t\tVAR x = SUM(T[A])\n"
        "\t\t\tRETURN x * 2\n"
        '\t\tformatString: "#,0"\n'
        '\t\tdisplayFolder: "F"\n'
        "\t\tsummarizeBy: none\n"
        "\t\tsortByColumn: A\n"
        "\t\tisHidden\n"
    )
    assert (model / "definition" / "tables" / "T.tmdl").read_text(encoding="utf-8") == expected


def test_column_add_is_idempotent_without_touching_files(tmp_path: Path) -> None:
    model = _write_model(tmp_path / "M.SemanticModel")
    table_file = model / "definition" / "tables" / "T.tmdl"
    first = _invoke(
        "add",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "Calc",
        "--expression",
        "T[A] + 1",
        "--json",
    )
    assert first.exit_code == 0, first.output
    mtime = table_file.stat().st_mtime_ns
    after = _snapshot(model)
    again = _invoke(
        "add",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "Calc",
        "--expression",
        "T[A] + 1",
        "--json",
    )
    assert again.exit_code == 0, again.output
    payload = json.loads(again.stdout)
    assert payload["data"]["plan"]["changes"] == []
    assert payload["data"]["changed_files"] == []
    assert _snapshot(model) == after
    assert table_file.stat().st_mtime_ns == mtime


def test_column_add_reads_expression_file_from_stdin(tmp_path: Path) -> None:
    model = _write_model(tmp_path / "M.SemanticModel")
    table_file = model / "definition" / "tables" / "T.tmdl"
    stdin_result = CliRunner().invoke(
        cli,
        (
            "column",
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
        input="T[A] * 2\n",
    )
    assert stdin_result.exit_code == 0, stdin_result.output
    assert "\tcolumn FromStdin = T[A] * 2\n" in table_file.read_text(encoding="utf-8")


def test_column_add_reads_expression_file_from_disk(tmp_path: Path) -> None:
    model = _write_model(tmp_path / "M.SemanticModel")
    table_file = model / "definition" / "tables" / "T.tmdl"
    expression_file = tmp_path / "expr.dax"
    expression_file.write_text("T[A] + 3\n", encoding="utf-8", newline="\n")
    result = _invoke(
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
    assert result.exit_code == 0, result.output
    assert "\tcolumn FromFile = T[A] + 3\n" in table_file.read_text(encoding="utf-8")


def test_column_add_requires_expression_or_data_type(tmp_path: Path) -> None:
    model = _write_model(tmp_path / "M.SemanticModel")
    before = _snapshot(model)
    missing = _invoke(
        "add",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "C",
        "--json",
    )
    assert missing.exit_code == 2
    assert json.loads(missing.stdout)["error"]["code"] == "cli.usage.missing-option"
    assert _snapshot(model) == before


def test_column_add_rejects_calculated_data_column_conflict(tmp_path: Path) -> None:
    model = _write_model(tmp_path / "M.SemanticModel")
    before = _snapshot(model)
    conflict = _invoke(
        "add",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "C",
        "--expression",
        "T[A] + 1",
        "--data-type",
        "int64",
        "--json",
    )
    assert conflict.exit_code == 2
    assert json.loads(conflict.stdout)["error"]["code"] == "cli.usage.conflicting-options"
    assert _snapshot(model) == before


def test_column_add_rejects_expression_and_expression_file(tmp_path: Path) -> None:
    model = _write_model(tmp_path / "M.SemanticModel")
    before = _snapshot(model)
    expression_file = tmp_path / "expr.dax"
    expression_file.write_text("T[A] + 1\n", encoding="utf-8", newline="\n")
    expression_conflict = _invoke(
        "add",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "C",
        "--expression",
        "T[A] + 1",
        "--expression-file",
        str(expression_file),
        "--json",
    )
    assert expression_conflict.exit_code == 2
    assert json.loads(expression_conflict.stdout)["error"]["code"] == (
        "cli.usage.conflicting-options"
    )
    assert _snapshot(model) == before


@pytest.mark.parametrize(
    ("flag", "value", "extra"),
    [
        ("--data-type", "varchar", ()),
        ("--summarize-by", "median", ("--data-type", "int64")),
    ],
)
def test_column_add_rejects_invalid_enum_values(
    tmp_path: Path,
    flag: str,
    value: str,
    extra: tuple[str, ...],
) -> None:
    model = _write_model(tmp_path / "M.SemanticModel")
    before = _snapshot(model)
    result = _invoke(
        "add",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "C",
        *extra,
        flag,
        value,
        "--json",
    )
    assert result.exit_code == 2
    assert json.loads(result.stdout)["error"]["code"] == "cli.usage.invalid-value"
    assert _snapshot(model) == before


def test_column_add_missing_table_fails_closed(tmp_path: Path) -> None:
    model = _write_model(tmp_path / "M.SemanticModel")
    before = _snapshot(model)
    result = _invoke(
        "add",
        "--model",
        str(model),
        "--table",
        "Nope",
        "--name",
        "C",
        "--data-type",
        "int64",
        "--json",
    )
    assert result.exit_code == 1
    assert json.loads(result.stdout)["error"]["code"] == "table.not-found"
    assert _snapshot(model) == before


def test_column_update_adds_metadata_and_hidden_then_clears_and_noops(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        tables={
            "T.tmdl": (
                "table T\n"
                "\tcolumn A\n"
                "\t\tdataType: int64\n"
                "\n"
                "\t\t// keep comment\n"
                '\t\tannotation PBI_Foo = {"a":1}\n'
                "\n"
                "\tcolumn B\n"
                "\t\tdataType: int64\n"
            )
        },
    )
    table_file = model / "definition" / "tables" / "T.tmdl"
    args = (
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "A",
        "--description",
        "Desc line\n\nMore",
        "--format-string",
        "#,0",
        "--display-folder",
        "Folder",
        "--summarize-by",
        "sum",
        "--sort-by-column",
        "B",
        "--is-hidden",
        "--json",
    )
    result = _invoke(*args)
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["data"]["plan"]["changes"][0]["operation"] == ("update column 'A' in table 'T'")
    expected = (
        "table T\n"
        "\t/// Desc line\n"
        "\t///\n"
        "\t/// More\n"
        "\tcolumn A\n"
        "\t\tdataType: int64\n"
        '\t\tformatString: "#,0"\n'
        '\t\tdisplayFolder: "Folder"\n'
        "\t\tsummarizeBy: sum\n"
        "\t\tsortByColumn: B\n"
        "\t\tisHidden\n"
        "\n"
        "\t\t// keep comment\n"
        '\t\tannotation PBI_Foo = {"a":1}\n'
        "\n"
        "\tcolumn B\n"
        "\t\tdataType: int64\n"
    )
    assert table_file.read_text(encoding="utf-8") == expected
    mtime = table_file.stat().st_mtime_ns
    after = _snapshot(model)

    again = _invoke(*args)
    assert again.exit_code == 0, again.output
    repeat_payload = json.loads(again.stdout)
    assert repeat_payload["data"]["plan"]["changes"] == []
    assert repeat_payload["data"]["applied"] is False
    assert _snapshot(model) == after
    assert table_file.stat().st_mtime_ns == mtime

    cleared = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "A",
        "--clear",
        "description",
        "--clear",
        "format-string",
        "--no-is-hidden",
        "--json",
    )
    assert cleared.exit_code == 0, cleared.output
    expected_cleared = (
        "table T\n"
        "\tcolumn A\n"
        "\t\tdataType: int64\n"
        '\t\tdisplayFolder: "Folder"\n'
        "\t\tsummarizeBy: sum\n"
        "\t\tsortByColumn: B\n"
        "\n"
        "\t\t// keep comment\n"
        '\t\tannotation PBI_Foo = {"a":1}\n'
        "\n"
        "\tcolumn B\n"
        "\t\tdataType: int64\n"
    )
    assert table_file.read_text(encoding="utf-8") == expected_cleared


def test_column_update_preserves_existing_property_spelling_and_flag_pairs(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        tables={
            "T.tmdl": (
                "table T\n"
                "\tcolumn A\n"
                "\t\tDataType = int64\n"
                '\t\tFormatString = "0"\n'
                "\t\tisHidden: false\n"
            )
        },
    )
    table_file = model / "definition" / "tables" / "T.tmdl"
    updated = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "A",
        "--data-type",
        "int64",
        "--format-string",
        "#,0",
        "--is-hidden",
        "--json",
    )
    assert updated.exit_code == 0, updated.output
    assert table_file.read_text(encoding="utf-8") == (
        'table T\n\tcolumn A\n\t\tDataType = int64\n\t\tFormatString = "#,0"\n\t\tisHidden\n'
    )
    clear_flag = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "A",
        "--clear",
        "is-hidden",
        "--json",
    )
    assert clear_flag.exit_code == 0, clear_flag.output
    assert table_file.read_text(encoding="utf-8") == (
        'table T\n\tcolumn A\n\t\tDataType = int64\n\t\tFormatString = "#,0"\n'
    )


def test_column_update_form_changes_succeed_only_when_result_stays_valid(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        tables={
            "T.tmdl": (
                "table T\n"
                "\tcolumn A\n"
                "\t\tdataType: int64\n"
                "\t\tsourceColumn: Source\n"
                '\t\tformatString: "0"\n'
                "\n"
                "\tcolumn C = SUM(T[A])\n"
            )
        },
    )
    table_file = model / "definition" / "tables" / "T.tmdl"
    before = _snapshot(model)

    invalid_data_to_calc = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "A",
        "--expression",
        "T[A] + 1",
        "--json",
    )
    assert invalid_data_to_calc.exit_code == 1
    assert json.loads(invalid_data_to_calc.stdout)["error"]["code"] == "column.invalid-form"
    assert _snapshot(model) == before

    invalid_calc_to_data = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "C",
        "--data-type",
        "string",
        "--json",
    )
    assert invalid_calc_to_data.exit_code == 1
    assert json.loads(invalid_calc_to_data.stdout)["error"]["code"] == "column.invalid-form"
    assert _snapshot(model) == before

    invalid_clear_expression = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "C",
        "--clear",
        "expression",
        "--json",
    )
    assert invalid_clear_expression.exit_code == 1
    assert json.loads(invalid_clear_expression.stdout)["error"]["code"] == ("column.invalid-form")
    assert _snapshot(model) == before

    valid_data_to_calc = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "A",
        "--expression",
        "T[A] + 1",
        "--clear",
        "data-type",
        "--clear",
        "source-column",
        "--json",
    )
    assert valid_data_to_calc.exit_code == 0, valid_data_to_calc.output
    assert table_file.read_text(encoding="utf-8") == (
        'table T\n\tcolumn A = T[A] + 1\n\t\tformatString: "0"\n\n\tcolumn C = SUM(T[A])\n'
    )

    valid_calc_to_data = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "C",
        "--clear",
        "expression",
        "--data-type",
        "string",
        "--json",
    )
    assert valid_calc_to_data.exit_code == 0, valid_calc_to_data.output
    assert table_file.read_text(encoding="utf-8") == (
        "table T\n"
        "\tcolumn A = T[A] + 1\n"
        '\t\tformatString: "0"\n'
        "\n"
        "\tcolumn C\n"
        "\t\tdataType: string\n"
    )


@pytest.mark.parametrize(
    ("extra", "code"),
    [
        (("--clear", "owner"), "cli.usage.invalid-value"),
        (("--clear", "data-type", "--data-type", "int64"), "cli.usage.conflicting-options"),
        (("--summarize-by", "median"), "cli.usage.invalid-value"),
    ],
)
def test_column_update_rejects_invalid_options(
    tmp_path: Path,
    extra: tuple[str, ...],
    code: str,
) -> None:
    model = _write_model(tmp_path / "M.SemanticModel")
    before = _snapshot(model)
    result = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "A",
        *extra,
        "--json",
    )
    assert result.exit_code == 2
    assert json.loads(result.stdout)["error"]["code"] == code
    assert _snapshot(model) == before


@pytest.mark.parametrize(
    ("table", "name", "code"),
    [
        ("Nope", "A", "table.not-found"),
        ("T", "Nope", "column.not-found"),
    ],
)
def test_column_update_missing_targets_fail_closed(
    tmp_path: Path,
    table: str,
    name: str,
    code: str,
) -> None:
    model = _write_model(tmp_path / "M.SemanticModel")
    before = _snapshot(model)
    result = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        table,
        "--name",
        name,
        "--is-hidden",
        "--json",
    )
    assert result.exit_code == 1
    assert json.loads(result.stdout)["error"]["code"] == code
    assert _snapshot(model) == before


def test_column_update_allows_unrelated_duplicate_property_in_other_column(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        tables={
            "T.tmdl": (
                "table T\n"
                "\tcolumn A\n"
                "\t\tdataType: int64\n"
                "\n"
                "\tcolumn B\n"
                "\t\tdataType: int64\n"
                '\t\tformatString: "0"\n'
                '\t\tformatString: "0.0"\n'
            )
        },
    )
    result = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "A",
        "--format-string",
        "#,0",
        "--json",
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert any(item["id"] == "tmdl.duplicate-property" for item in payload["warnings"])
    assert (model / "definition" / "tables" / "T.tmdl").read_text(encoding="utf-8") == (
        "table T\n"
        "\tcolumn A\n"
        "\t\tdataType: int64\n"
        '\t\tformatString: "#,0"\n'
        "\n"
        "\tcolumn B\n"
        "\t\tdataType: int64\n"
        '\t\tformatString: "0"\n'
        '\t\tformatString: "0.0"\n'
    )


def test_column_update_allows_same_named_duplicate_property_in_other_table(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        model_text="model M\n\nref table T\nref table U\n",
        tables={
            "T.tmdl": "table T\n\tcolumn A\n\t\tdataType: int64\n",
            "U.tmdl": (
                "table U\n"
                "\tcolumn A\n"
                "\t\tdataType: int64\n"
                '\t\tformatString: "0"\n'
                '\t\tformatString: "0.0"\n'
            ),
        },
    )
    result = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "A",
        "--format-string",
        "#,0",
        "--json",
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert any(item["id"] == "tmdl.duplicate-property" for item in payload["warnings"])
    assert (model / "definition" / "tables" / "T.tmdl").read_text(encoding="utf-8") == (
        'table T\n\tcolumn A\n\t\tdataType: int64\n\t\tformatString: "#,0"\n'
    )
    assert (model / "definition" / "tables" / "U.tmdl").read_text(encoding="utf-8") == (
        'table U\n\tcolumn A\n\t\tdataType: int64\n\t\tformatString: "0"\n\t\tformatString: "0.0"\n'
    )


def test_column_update_enum_value_is_case_insensitive_noop(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        tables={"T.tmdl": ("table T\n\tcolumn A\n\t\tdataType: int64\n\t\tsummarizeBy: Sum\n")},
    )
    before = _snapshot(model)
    result = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "A",
        "--summarize-by",
        "sum",
        "--json",
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["data"]["plan"]["changes"] == []
    assert payload["data"]["applied"] is False
    assert _snapshot(model) == before


def test_column_delete_removes_declaration_description_and_one_blank_line(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        tables={
            "T.tmdl": (
                "table T\n"
                "\tcolumn A\n"
                "\t\tdataType: int64\n"
                "\n"
                "\t// keep comment\n"
                "\t/// Detached\n"
                "\t/// block\n"
                "\n"
                "\t/// Attached desc\n"
                "\tcolumn B\n"
                "\t\tdataType: int64\n"
                '\t\tformatString: "0"\n'
                "\n"
                "\tcolumn C\n"
                "\t\tdataType: int64\n"
            )
        },
    )
    table_file = model / "definition" / "tables" / "T.tmdl"
    result = _invoke("delete", "--model", str(model), "--table", "T", "--name", "B", "--json")
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["data"]["plan"]["changes"][0]["operation"] == (
        "delete column 'B' from table 'T'"
    )
    expected = (
        "table T\n"
        "\tcolumn A\n"
        "\t\tdataType: int64\n"
        "\n"
        "\t// keep comment\n"
        "\t/// Detached\n"
        "\t/// block\n"
        "\n"
        "\tcolumn C\n"
        "\t\tdataType: int64\n"
    )
    assert table_file.read_text(encoding="utf-8") == expected


@pytest.mark.parametrize(
    ("table", "name"),
    [
        ("T", "A"),
        ("U", "B"),
    ],
)
def test_column_delete_refuses_when_used_by_relationship_endpoint(
    tmp_path: Path,
    table: str,
    name: str,
) -> None:
    relationship_model = _write_model(
        tmp_path / "Relationship.SemanticModel",
        model_text="model M\n\nref table T\nref table U\n",
        tables={
            "T.tmdl": "table T\n\tcolumn A\n\t\tdataType: int64\n",
            "U.tmdl": "table U\n\tcolumn B\n\t\tdataType: int64\n",
        },
        relationships_text="relationship R\n\tfromColumn: T.A\n\ttoColumn: U.B\n",
    )
    before = _snapshot(relationship_model)
    relationship = _invoke(
        "delete",
        "--model",
        str(relationship_model),
        "--table",
        table,
        "--name",
        name,
        "--json",
    )
    assert relationship.exit_code == 1
    assert json.loads(relationship.stdout)["error"]["code"] == "column.in-use"
    assert _snapshot(relationship_model) == before


def test_column_delete_refuses_when_used_by_sort_by(tmp_path: Path) -> None:
    sort_model = _write_model(
        tmp_path / "Sort.SemanticModel",
        tables={
            "T.tmdl": (
                "table T\n"
                "\tcolumn A\n"
                "\t\tdataType: int64\n"
                "\n"
                "\tcolumn B\n"
                "\t\tdataType: int64\n"
                "\t\tsortByColumn: A\n"
            )
        },
    )
    before_sort = _snapshot(sort_model)
    sort_result = _invoke(
        "delete",
        "--model",
        str(sort_model),
        "--table",
        "T",
        "--name",
        "A",
        "--json",
    )
    assert sort_result.exit_code == 1
    assert json.loads(sort_result.stdout)["error"]["code"] == "column.in-use"
    assert _snapshot(sort_model) == before_sort


@pytest.mark.parametrize(
    ("table", "name", "code"),
    [
        ("Nope", "A", "table.not-found"),
        ("T", "Nope", "column.not-found"),
    ],
)
def test_column_delete_missing_targets_fail_closed(
    tmp_path: Path,
    table: str,
    name: str,
    code: str,
) -> None:
    model = _write_model(tmp_path / "M.SemanticModel")
    result = _invoke(
        "delete",
        "--model",
        str(model),
        "--table",
        table,
        "--name",
        name,
        "--json",
    )
    assert result.exit_code == 1
    assert json.loads(result.stdout)["error"]["code"] == code


def test_column_delete_dry_run_touches_nothing(tmp_path: Path) -> None:
    model = _write_model(tmp_path / "M.SemanticModel")
    before = _snapshot(model)
    dry = _invoke(
        "delete",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "A",
        "--dry-run",
        "--json",
    )
    assert dry.exit_code == 0, dry.output
    payload = json.loads(dry.stdout)
    assert payload["data"]["applied"] is False
    assert payload["data"]["changed_files"] == []
    assert _snapshot(model) == before
    assert not list(model.rglob("*.tmp"))


def test_column_update_converts_multiline_calculated_column_to_data_form(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        tables={"T.tmdl": ("table T\n\tcolumn C =\n\t\t\tVAR x = SUM(T[A])\n\t\t\tRETURN x\n")},
    )
    result = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "C",
        "--clear",
        "expression",
        "--data-type",
        "string",
        "--json",
    )
    assert result.exit_code == 0, result.output
    assert (model / "definition" / "tables" / "T.tmdl").read_text(encoding="utf-8") == (
        "table T\n\tcolumn C\n\t\tdataType: string\n"
    )


def test_column_delete_preserves_crlf_bom_and_missing_final_newline(tmp_path: Path) -> None:
    model = tmp_path / "Bytes.SemanticModel"
    definition = model / "definition"
    tables = definition / "tables"
    tables.mkdir(parents=True)
    (definition / "model.tmdl").write_bytes(b"model M\n\nref table T\n")
    table_file = tables / "T.tmdl"
    table_file.write_bytes(
        b"\xef\xbb\xbftable T\r\n\tcolumn A\r\n\t\tdataType: int64\r\n\r\n"
        b"\tcolumn B\r\n\t\tdataType: int64"
    )
    result = _invoke("delete", "--model", str(model), "--table", "T", "--name", "B", "--json")
    assert result.exit_code == 0, result.output
    assert table_file.read_bytes() == (
        b"\xef\xbb\xbftable T\r\n\tcolumn A\r\n\t\tdataType: int64\r\n\r\n"
    )
