"""End-to-end ``measure update`` and ``measure delete`` behavior and exact bytes."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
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


def _add_table(model: Path, filename: str, text: str) -> None:
    (model / "definition" / "tables" / filename).write_text(text, encoding="utf-8", newline="\n")


def test_measure_update_replaces_expression_and_preserves_untouched_bytes(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        (
            "table T\n"
            "\tcolumn A\n"
            "\t\tdataType: int64\n"
            "\n"
            "\t// keep comment\n"
            "\t/// Detached note\n"
            "\n"
            "\t/// Measure desc\n"
            "\tmeasure M =\n"
            "\t\t\tSUM(T[A])\n"
            '\t\tformatString: "0"\n'
            '\t\tannotation PBI_FormatHint = {"isDateTimeCustom":true}\n'
            "\n"
            "\tmeasure N = 1\n"
        ),
    )
    result = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--expression",
        "AVERAGE(T[A])",
        "--json",
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["data"]["plan"]["changes"][0]["operation"] == ("update measure 'M' in table 'T'")
    assert payload["data"]["changed_files"] == ["tables/T.tmdl"]
    expected = (
        "table T\n"
        "\tcolumn A\n"
        "\t\tdataType: int64\n"
        "\n"
        "\t// keep comment\n"
        "\t/// Detached note\n"
        "\n"
        "\t/// Measure desc\n"
        "\tmeasure M = AVERAGE(T[A])\n"
        '\t\tformatString: "0"\n'
        '\t\tannotation PBI_FormatHint = {"isDateTimeCustom":true}\n'
        "\n"
        "\tmeasure N = 1\n"
    )
    assert (model / "definition" / "tables" / "T.tmdl").read_text(encoding="utf-8") == expected


def test_measure_update_adds_canonical_properties_description_and_is_idempotent(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        (
            "table T\n"
            "\tcolumn A\n"
            "\t\tdataType: int64\n"
            "\n"
            "\tmeasure M = SUM(T[A])\n"
            '\t\tannotation PBI_FormatHint = {"isDateTimeCustom":true}\n'
        ),
    )
    table_file = model / "definition" / "tables" / "T.tmdl"
    args = (
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--format-string",
        "#,0",
        "--display-folder",
        "Folder",
        "--description",
        "Desc line\n\nMore",
        "--is-hidden",
        "--json",
    )
    result = _invoke(*args)
    assert result.exit_code == 0, result.output
    expected = (
        "table T\n"
        "\tcolumn A\n"
        "\t\tdataType: int64\n"
        "\n"
        "\t/// Desc line\n"
        "\t///\n"
        "\t/// More\n"
        "\tmeasure M = SUM(T[A])\n"
        '\t\tformatString: "#,0"\n'
        '\t\tdisplayFolder: "Folder"\n'
        "\t\tisHidden\n"
        '\t\tannotation PBI_FormatHint = {"isDateTimeCustom":true}\n'
    )
    assert table_file.read_text(encoding="utf-8") == expected
    mtime = table_file.stat().st_mtime_ns
    after = _snapshot(model)

    again = _invoke(*args)
    assert again.exit_code == 0, again.output
    payload = json.loads(again.stdout)
    assert payload["data"]["plan"] == {"changes": [], "diagnostics": []}
    assert payload["data"]["applied"] is False
    assert payload["data"]["changed_files"] == []
    assert _snapshot(model) == after
    assert table_file.stat().st_mtime_ns == mtime


def test_measure_update_clear_and_flag_unset_modify_only_targeted_lines(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        (
            "table T\n"
            "\tcolumn A\n"
            "\t\tdataType: int64\n"
            "\n"
            "\t/// Remove me\n"
            "\tmeasure M = SUM(T[A])\n"
            '\t\tformatString: "0"\n'
            '\t\tdisplayFolder: "Folder"\n'
            "\t\tisHidden\n"
            "\t\tlineageTag: keep-me\n"
        ),
    )
    result = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--clear",
        "format-string",
        "--clear",
        "description",
        "--no-is-hidden",
        "--json",
    )
    assert result.exit_code == 0, result.output
    expected = (
        "table T\n"
        "\tcolumn A\n"
        "\t\tdataType: int64\n"
        "\n"
        "\tmeasure M = SUM(T[A])\n"
        '\t\tdisplayFolder: "Folder"\n'
        "\t\tlineageTag: keep-me\n"
    )
    assert (model / "definition" / "tables" / "T.tmdl").read_text(encoding="utf-8") == expected


def test_measure_update_rejects_clear_and_set_same_field(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        (
            "table T\n"
            "\tcolumn A\n"
            "\t\tdataType: int64\n"
            "\n"
            "\tmeasure M = SUM(T[A])\n"
            '\t\tformatString: "0"\n'
        ),
    )
    table_file = model / "definition" / "tables" / "T.tmdl"
    before = table_file.read_bytes()
    result = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--clear",
        "format-string",
        "--format-string",
        "#,0",
        "--json",
    )
    assert result.exit_code == 2
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "cli.usage.conflicting-options"
    assert table_file.read_bytes() == before


def test_measure_update_missing_targets_and_unresolved_scope_fail_closed(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        ("table T\n\tcolumn A\n\t\tdataType: int64\n\n\tmeasure M = SUM(T[A])\n"),
    )
    missing_table = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "Nope",
        "--name",
        "M",
        "--format-string",
        "0",
        "--json",
    )
    assert missing_table.exit_code == 1
    assert json.loads(missing_table.stdout)["error"]["code"] == "table.not-found"

    missing_measure = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "Nope",
        "--format-string",
        "0",
        "--json",
    )
    assert missing_measure.exit_code == 1
    assert json.loads(missing_measure.stdout)["error"]["code"] == "measure.not-found"

    (model / "definition" / "tables" / "T2.tmdl").write_text(
        "table T\n\n\tmeasure M = 2\n",
        encoding="utf-8",
        newline="\n",
    )
    before = _snapshot(model)
    ambiguous = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--format-string",
        "0",
        "--json",
    )
    assert ambiguous.exit_code == 1
    payload = json.loads(ambiguous.stdout)
    assert payload["error"]["code"] == "validation.failed"
    assert "model.duplicate-child" in {item["id"] for item in payload["error"]["diagnostics"]}
    assert _snapshot(model) == before


def test_measure_update_expression_file_and_dry_run(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        ("table T\n\tcolumn A\n\t\tdataType: int64\n\n\tmeasure M = SUM(T[A])\n"),
    )
    expression_file = tmp_path / "expr.dax"
    expression_file.write_text("VAR x = SUM(T[A])\nRETURN x * 2\n", encoding="utf-8", newline="\n")
    table_file = model / "definition" / "tables" / "T.tmdl"
    before = _snapshot(model)
    dry = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--expression-file",
        str(expression_file),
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

    applied = CliRunner().invoke(
        cli,
        (
            "measure",
            "update",
            "--model",
            str(model),
            "--table",
            "T",
            "--name",
            "M",
            "--expression-file",
            "-",
            "--json",
        ),
        input="VAR x = SUM(T[A])\nRETURN x * 2\n",
    )
    assert applied.exit_code == 0, applied.output
    expected = (
        "table T\n"
        "\tcolumn A\n"
        "\t\tdataType: int64\n"
        "\n"
        "\tmeasure M =\n"
        "\t\t\tVAR x = SUM(T[A])\n"
        "\t\t\tRETURN x * 2\n"
    )
    assert table_file.read_text(encoding="utf-8") == expected


def test_measure_delete_removes_attached_description_and_adjusts_one_blank_line(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        (
            "table T\n"
            "\tcolumn A\n"
            "\t\tdataType: int64\n"
            "\n"
            "\t// keep comment\n"
            "\t/// Detached\n"
            "\t/// block\n"
            "\n"
            "\t/// Attached desc\n"
            "\tmeasure M = SUM(T[A])\n"
            '\t\tformatString: "0"\n'
            '\t\tannotation PBI_FormatHint = {"isDateTimeCustom":true}\n'
            "\n"
            "\tmeasure N = 1\n"
        ),
    )
    result = _invoke(
        "delete",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--json",
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["data"]["plan"]["changes"][0]["operation"] == (
        "delete measure 'M' from table 'T'"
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
        "\tmeasure N = 1\n"
    )
    assert (model / "definition" / "tables" / "T.tmdl").read_text(encoding="utf-8") == expected


def test_measure_delete_preserves_crlf_bom_and_missing_final_newline(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        "",
    )
    table_file = model / "definition" / "tables" / "T.tmdl"
    raw = b"\xef\xbb\xbftable T\r\n\tcolumn A\r\n\t\tdataType: int64\r\n\r\n\tmeasure M = 1"
    table_file.write_bytes(raw)
    result = _invoke(
        "delete",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--json",
    )
    assert result.exit_code == 0, result.output
    expected = b"\xef\xbb\xbftable T\r\n\tcolumn A\r\n\t\tdataType: int64\r\n\r\n"
    assert table_file.read_bytes() == expected


def test_measure_delete_missing_targets_fail_closed(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        ("table T\n\tcolumn A\n\t\tdataType: int64\n\n\tmeasure M = SUM(T[A])\n"),
    )
    before = _snapshot(model)
    missing_table = _invoke(
        "delete",
        "--model",
        str(model),
        "--table",
        "Nope",
        "--name",
        "M",
        "--json",
    )
    assert missing_table.exit_code == 1
    assert json.loads(missing_table.stdout)["error"]["code"] == "table.not-found"

    missing_measure = _invoke(
        "delete",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "Nope",
        "--json",
    )
    assert missing_measure.exit_code == 1
    assert json.loads(missing_measure.stdout)["error"]["code"] == "measure.not-found"
    assert _snapshot(model) == before


def test_measure_update_flag_pairs_set_unset_and_clear_is_hidden(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        (
            "table T\n"
            "\tcolumn A\n"
            "\t\tdataType: int64\n"
            "\n"
            "\tmeasure M = SUM(T[A])\n"
            "\t\tisHidden: false\n"
        ),
    )
    table_file = model / "definition" / "tables" / "T.tmdl"
    set_true = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--is-hidden",
        "--json",
    )
    assert set_true.exit_code == 0, set_true.output
    assert (
        (model / "definition" / "tables" / "T.tmdl")
        .read_text(encoding="utf-8")
        .endswith("\tmeasure M = SUM(T[A])\n\t\tisHidden\n")
    )

    no_op_clear_absent = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--clear",
        "display-folder",
        "--json",
    )
    assert no_op_clear_absent.exit_code == 0, no_op_clear_absent.output
    assert json.loads(no_op_clear_absent.stdout)["data"]["plan"] == {
        "changes": [],
        "diagnostics": [],
    }
    mtime = table_file.stat().st_mtime_ns
    set_false = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--no-is-hidden",
        "--json",
    )
    assert set_false.exit_code == 0, set_false.output
    assert table_file.read_text(encoding="utf-8").endswith("\tmeasure M = SUM(T[A])\n")
    assert table_file.stat().st_mtime_ns >= mtime

    add_flag = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--is-hidden",
        "--json",
    )
    assert add_flag.exit_code == 0, add_flag.output
    clear_flag = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--clear",
        "is-hidden",
        "--json",
    )
    assert clear_flag.exit_code == 0, clear_flag.output
    assert table_file.read_text(encoding="utf-8").endswith("\tmeasure M = SUM(T[A])\n")


def test_measure_update_rejects_unknown_clear_field(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        (
            "table T\n"
            "\tcolumn A\n"
            "\t\tdataType: int64\n"
            "\n"
            "\tmeasure M = SUM(T[A])\n"
            '\t\tformatString: "0"\n'
        ),
    )
    table_file = model / "definition" / "tables" / "T.tmdl"
    before = table_file.read_bytes()
    invalid = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--clear",
        "lineage-tag",
        "--json",
    )
    assert invalid.exit_code == 2
    assert json.loads(invalid.stdout)["error"]["code"] == "cli.usage.invalid-value"
    assert table_file.read_bytes() == before


def test_measure_update_rejects_clear_expression_without_writing(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        (
            "table T\n"
            "\tcolumn A\n"
            "\t\tdataType: int64\n"
            "\n"
            "\tmeasure M = SUM(T[A])\n"
            '\t\tformatString: "0"\n'
        ),
    )
    before = _snapshot(model)
    result = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--clear",
        "expression",
        "--json",
    )
    assert result.exit_code == 2
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "cli.usage.invalid-value"
    assert "measure must keep an expression" in payload["error"]["message"]
    assert "--expression" in payload["error"]["hint"]
    assert _snapshot(model) == before
    assert not list(model.rglob("*.tmp"))


def test_measure_update_expression_noop_preserves_original_form(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        (
            "table T\n"
            "\tcolumn A\n"
            "\t\tdataType: int64\n"
            "\n"
            "\tmeasure M =\n"
            "\t\t\tVAR x = SUM(T[A])\n"
            "\t\t\tRETURN x\n"
        ),
    )
    table_file = model / "definition" / "tables" / "T.tmdl"
    before = table_file.read_bytes()
    mtime = table_file.stat().st_mtime_ns
    result = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--expression",
        "VAR x = SUM(T[A])\nRETURN x",
        "--json",
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["data"]["plan"] == {"changes": [], "diagnostics": []}
    assert payload["data"]["applied"] is False
    assert table_file.read_bytes() == before
    assert table_file.stat().st_mtime_ns == mtime


def test_measure_update_preserves_property_spelling_and_equals_delimiter(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        (
            "table T\n"
            "\tcolumn A\n"
            "\t\tdataType: int64\n"
            "\n"
            "\tmeasure M = SUM(T[A])\n"
            '\t\tFormatString = "0"\n'
        ),
    )
    result = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--format-string",
        "#,0",
        "--json",
    )
    assert result.exit_code == 0, result.output
    assert (
        (model / "definition" / "tables" / "T.tmdl")
        .read_text(encoding="utf-8")
        .endswith('\tmeasure M = SUM(T[A])\n\t\tFormatString = "#,0"\n')
    )


def test_measure_delete_preserves_opaque_siblings_and_dry_run_touches_nothing(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        (
            "table T\n"
            "\tcolumn A\n"
            "\t\tdataType: int64\n"
            "\n"
            "\t/// Attached\n"
            "\tmeasure M = SUM(T[A])\n"
            "\t\tfutureFlag\n"
            '\t\tannotation PBI_Keep = {"k":1}\n'
            "\n"
            '\tannotation PBI_Table = {"table":true}\n'
        ),
    )
    table_file = model / "definition" / "tables" / "T.tmdl"
    before = _snapshot(model)
    dry = _invoke(
        "delete",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--dry-run",
        "--json",
    )
    assert dry.exit_code == 0, dry.output
    payload = json.loads(dry.stdout)
    assert payload["data"]["applied"] is False
    assert payload["data"]["changed_files"] == []
    assert _snapshot(model) == before
    assert not list(model.rglob("*.tmp"))

    applied = _invoke(
        "delete",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--json",
    )
    assert applied.exit_code == 0, applied.output
    expected = (
        'table T\n\tcolumn A\n\t\tdataType: int64\n\n\tannotation PBI_Table = {"table":true}\n'
    )
    assert table_file.read_text(encoding="utf-8") == expected


def test_measure_delete_without_final_newline_preserves_trailing_bytes(tmp_path: Path) -> None:
    model = _write_model(tmp_path / "M.SemanticModel", "")
    table_file = model / "definition" / "tables" / "T.tmdl"
    table_file.write_bytes(
        b"table T\n\tcolumn A\n\t\tdataType: int64\n\n\tmeasure M = 1\n\tmeasure N = 2"
    )
    result = _invoke(
        "delete",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--json",
    )
    assert result.exit_code == 0, result.output
    assert table_file.read_bytes() == (
        b"table T\n\tcolumn A\n\t\tdataType: int64\n\n\tmeasure N = 2"
    )


def test_measure_update_allows_unrelated_duplicate_property_in_other_measure(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        (
            "table T\n"
            "\tcolumn A\n"
            "\t\tdataType: int64\n"
            "\n"
            "\tmeasure M = SUM(T[A])\n"
            "\n"
            "\tmeasure Other = 1\n"
            '\t\tformatString: "0"\n'
            '\t\tformatString: "0.0"\n'
        ),
    )
    result = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--format-string",
        "#,0",
        "--json",
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert any(item["id"] == "tmdl.duplicate-property" for item in payload["warnings"])
    assert (
        (model / "definition" / "tables" / "T.tmdl")
        .read_text(encoding="utf-8")
        .endswith(
            '\tmeasure M = SUM(T[A])\n\t\tformatString: "#,0"\n'
            "\n"
            "\tmeasure Other = 1\n"
            '\t\tformatString: "0"\n'
            '\t\tformatString: "0.0"\n'
        )
    )


def test_measure_update_appends_property_at_eof_without_final_newline(tmp_path: Path) -> None:
    model = _write_model(tmp_path / "M.SemanticModel", "")
    table_file = model / "definition" / "tables" / "T.tmdl"
    table_file.write_bytes(b"table T\n\tcolumn A\n\t\tdataType: int64\n\n\tmeasure M = 1")
    result = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--is-hidden",
        "--json",
    )
    assert result.exit_code == 0, result.output
    assert table_file.read_bytes() == (
        b"table T\n\tcolumn A\n\t\tdataType: int64\n\n\tmeasure M = 1\n\t\tisHidden"
    )


def test_measure_update_rejects_conflicting_expression_flags(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        ("table T\n\tcolumn A\n\t\tdataType: int64\n\n\tmeasure M = 1\n"),
    )
    expression_file = tmp_path / "expr.dax"
    expression_file.write_text("2\n", encoding="utf-8", newline="\n")
    result = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--expression",
        "2",
        "--expression-file",
        str(expression_file),
        "--json",
    )
    assert result.exit_code == 2
    assert json.loads(result.stdout)["error"]["code"] == "cli.usage.conflicting-options"


def test_measure_update_edits_measure_declared_in_secondary_table_document(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        "table T\n\tcolumn A\n\t\tdataType: int64\n",
    )
    (model / "definition" / "tables" / "T2.tmdl").write_text(
        "table T\n\n\tmeasure M = 1\n",
        encoding="utf-8",
        newline="\n",
    )
    result = _invoke(
        "update",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "M",
        "--expression",
        "2",
        "--json",
    )
    assert result.exit_code == 0, result.output
    assert (model / "definition" / "tables" / "T.tmdl").read_text(encoding="utf-8") == (
        "table T\n\tcolumn A\n\t\tdataType: int64\n"
    )
    assert (model / "definition" / "tables" / "T2.tmdl").read_text(encoding="utf-8") == (
        "table T\n\n\tmeasure M = 2\n"
    )


def test_measure_delete_refuses_when_referenced(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        (
            "table T\n"
            "\tcolumn A\n"
            "\t\tdataType: int64\n"
            "\n"
            "\tmeasure Base = SUM(T[A])\n"
            "\n"
            "\tmeasure Dependent = [Base] * 2\n"
        ),
    )
    before = _snapshot(model)
    result = _invoke(
        "delete",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "Base",
        "--json",
    )
    assert result.exit_code == 1, result.output
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "measure.in-use"
    assert "Dependent" in payload["error"]["message"]
    assert "T" in payload["error"]["message"]
    assert _snapshot(model) == before
    assert not list(model.rglob("*.tmp"))


def test_measure_delete_refusal_dry_run_touches_nothing(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        (
            "table T\n"
            "\tcolumn A\n"
            "\t\tdataType: int64\n"
            "\n"
            "\tmeasure Base = SUM(T[A])\n"
            "\n"
            "\tmeasure Dependent = [Base] * 2\n"
        ),
    )
    before = _snapshot(model)
    dry = _invoke(
        "delete",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "Base",
        "--dry-run",
        "--json",
    )
    assert dry.exit_code == 1, dry.output
    assert json.loads(dry.stdout)["error"]["code"] == "measure.in-use"
    assert _snapshot(model) == before
    assert not list(model.rglob("*.tmp"))


def test_measure_delete_force_dry_run_plans_delete_without_write(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        (
            "table T\n"
            "\tcolumn A\n"
            "\t\tdataType: int64\n"
            "\n"
            "\tmeasure Base = SUM(T[A])\n"
            "\n"
            "\tmeasure Dependent = [Base] * 2\n"
        ),
    )
    before = _snapshot(model)
    dry = _invoke(
        "delete",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "Base",
        "--force",
        "--dry-run",
        "--json",
    )
    assert dry.exit_code == 0, dry.output
    dry_payload = json.loads(dry.stdout)
    assert dry_payload["data"]["applied"] is False
    assert dry_payload["data"]["changed_files"] == []
    assert dry_payload["data"]["plan"]["changes"][0]["operation"] == (
        "delete measure 'Base' from table 'T'"
    )
    assert _snapshot(model) == before


def test_measure_delete_force_apply_reports_dependent_warning(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        (
            "table T\n"
            "\tcolumn A\n"
            "\t\tdataType: int64\n"
            "\n"
            "\tmeasure Base = SUM(T[A])\n"
            "\n"
            "\tmeasure Dependent = [Base] * 2\n"
        ),
    )
    table_file = model / "definition" / "tables" / "T.tmdl"
    applied = _invoke(
        "delete",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "Base",
        "--force",
        "--json",
    )
    assert applied.exit_code == 0, applied.output
    payload = json.loads(applied.stdout)
    assert payload["data"]["applied"] is True
    assert payload["data"]["changed_files"] == ["tables/T.tmdl"]
    assert any(
        warning["id"] == "dax.reference.unknown-member-unqualified"
        for warning in payload["warnings"]
    )
    assert table_file.read_text(encoding="utf-8") == (
        "table T\n\tcolumn A\n\t\tdataType: int64\n\n\tmeasure Dependent = [Base] * 2\n"
    )


def test_measure_delete_force_preserves_crlf_bom_and_missing_final_newline(
    tmp_path: Path,
) -> None:
    model = _write_model(tmp_path / "M.SemanticModel", "")
    table_file = model / "definition" / "tables" / "T.tmdl"
    table_file.write_bytes(
        b"\xef\xbb\xbftable T\r\n\tcolumn A\r\n\t\tdataType: int64\r\n\r\n"
        b"\tmeasure Base = 1\r\n\tmeasure Dependent = [Base] * 2"
    )
    result = _invoke(
        "delete",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "Base",
        "--force",
        "--json",
    )
    assert result.exit_code == 0, result.output
    assert table_file.read_bytes() == (
        b"\xef\xbb\xbftable T\r\n\tcolumn A\r\n\t\tdataType: int64\r\n\r\n"
        b"\tmeasure Dependent = [Base] * 2"
    )


def test_measure_delete_help_documents_force() -> None:
    result = CliRunner().invoke(cli, ("measure", "delete", "--help"))
    assert result.exit_code == 0, result.output
    assert "--force" in result.stdout


def test_measure_delete_refusal_names_every_dependent_and_table(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        (
            "table T\n"
            "\tcolumn A\n"
            "\t\tdataType: int64\n"
            "\n"
            "\tmeasure Base = SUM(T[A])\n"
            "\n"
            "\tmeasure SameTable = [base] * 2\n"
        ),
    )
    _add_table(
        model,
        "U.tmdl",
        (
            "table U\n"
            "\tcolumn B\n"
            "\t\tdataType: int64\n"
            "\n"
            "\tmeasure CrossTable = 'T'[BASE] * 3\n"
            "\t\tisHidden\n"
        ),
    )
    before = _snapshot(model)
    result = _invoke(
        "delete",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "Base",
        "--json",
    )
    assert result.exit_code == 1, result.output
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "measure.in-use"
    message = payload["error"]["message"]
    assert "SameTable" in message
    assert "'T'" in message
    assert "CrossTable" in message
    assert "'U'" in message
    assert _snapshot(model) == before


def test_measure_delete_refusal_handles_unicode_quoted_and_case_insensitive_names(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        "table 'Ventes Éclair'\n\tcolumn A\n\t\tdataType: int64\n",
    )
    _add_table(
        model,
        "Ventes Éclair.tmdl",
        (
            "table 'Ventes Éclair'\n"
            "\tcolumn A\n"
            "\t\tdataType: int64\n"
            "\n"
            "\tmeasure 'Montant Éclair' = SUM('Ventes Éclair'[A])\n"
            "\t\tisHidden\n"
            "\n"
            "\tmeasure Analyse =\n"
            "\t\t\tVAR x = 'Ventes Éclair'[MONTANT ÉCLAIR]\n"
            "\t\t\tRETURN x * 2\n"
        ),
    )
    result = _invoke(
        "delete",
        "--model",
        str(model),
        "--table",
        "Ventes Éclair",
        "--name",
        "Montant Éclair",
        "--json",
    )
    assert result.exit_code == 1, result.output
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "measure.in-use"
    assert "Analyse" in payload["error"]["message"]
    assert "Ventes Éclair" in payload["error"]["message"]


def test_measure_delete_refusal_handles_partial_declaration(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        "table T\n\tcolumn A\n\t\tdataType: int64\n",
    )
    _add_table(
        model,
        "T2.tmdl",
        "table T\n\n\tmeasure Base = SUM(T[A])\n",
    )
    _add_table(
        model,
        "U.tmdl",
        "table U\n\n\tmeasure Dependent = [Base] * 2\n",
    )
    before = _snapshot(model)
    result = _invoke(
        "delete",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "Base",
        "--json",
    )
    assert result.exit_code == 1, result.output
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "measure.in-use"
    assert "Dependent" in payload["error"]["message"]
    assert "U" in payload["error"]["message"]
    assert _snapshot(model) == before


@pytest.mark.parametrize(
    "dependent_snippet",
    [
        "measure Dependent = [Base] * 2\n",
        "measure Dependent =\n\t\t\tVAR x = [Base]\n\t\t\tRETURN x * 2\n",
        "measure Dependent =\n\t\t\t```\n\t\t\t[Base] * 2\n\t\t\t```\n",
    ],
    ids=["inline", "indented", "fenced"],
)
def test_measure_delete_refusal_handles_expression_forms(
    tmp_path: Path,
    dependent_snippet: str,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        (
            "table T\n"
            "\tcolumn A\n"
            "\t\tdataType: int64\n"
            "\n"
            "\tmeasure Base = SUM(T[A])\n"
            "\n"
            "\t" + dependent_snippet
        ),
    )
    result = _invoke(
        "delete",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "Base",
        "--json",
    )
    assert result.exit_code == 1, result.output
    assert json.loads(result.stdout)["error"]["code"] == "measure.in-use"


def test_measure_delete_column_references_are_not_false_dependents(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        (
            "table T\n"
            "\tcolumn Base\n"
            "\t\tdataType: int64\n"
            "\n"
            "\tmeasure Base = SUM(T[Base])\n"
            "\n"
            "\tmeasure QualifiedColumn = SUM(T[Base])\n"
        ),
    )
    _add_table(
        model,
        "U.tmdl",
        (
            "table U\n"
            "\tcolumn Base\n"
            "\t\tdataType: int64\n"
            "\n"
            "\tmeasure UnqualifiedColumn = SUM([Base])\n"
        ),
    )
    result = _invoke(
        "delete",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "Base",
        "--json",
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["data"]["applied"] is True
    deleted = (model / "definition" / "tables" / "T.tmdl").read_text(encoding="utf-8")
    assert "measure Base" not in deleted
    assert "measure QualifiedColumn" in deleted


def test_measure_delete_self_reference_does_not_block_delete(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        ("table T\n\tcolumn A\n\t\tdataType: int64\n\n\tmeasure Base = [Base] + SUM(T[A])\n"),
    )
    table_file = model / "definition" / "tables" / "T.tmdl"
    result = _invoke(
        "delete",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "Base",
        "--json",
    )
    assert result.exit_code == 0, result.output
    assert table_file.read_text(encoding="utf-8") == (
        "table T\n\tcolumn A\n\t\tdataType: int64\n\n"
    )


def test_measure_delete_blocks_other_table_qualified_reference_without_matching_column(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        ("table T\n\tcolumn A\n\t\tdataType: int64\n\n\tmeasure Base = SUM(T[A])\n"),
    )
    _add_table(
        model,
        "U.tmdl",
        ("table U\n\tcolumn B\n\t\tdataType: int64\n\n\tmeasure Dependent = U[Base] * 2\n"),
    )
    before = _snapshot(model)
    result = _invoke(
        "delete",
        "--model",
        str(model),
        "--table",
        "T",
        "--name",
        "Base",
        "--json",
    )
    assert result.exit_code == 1, result.output
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "measure.in-use"
    assert "Dependent" in payload["error"]["message"]
    assert _snapshot(model) == before
