"""End-to-end table CRUD, ref synchronization, and fail-closed safety."""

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
    model_text: str = "model M\n\nref table A\n",
    tables: dict[str, str] | None = None,
    relationships_text: str | None = None,
) -> Path:
    definition = root / "definition"
    tables_dir = definition / "tables"
    tables_dir.mkdir(parents=True, exist_ok=True)
    (definition / "model.tmdl").write_text(model_text, encoding="utf-8", newline="\n")
    for filename, content in (
        tables or {"A.tmdl": "table A\n\tcolumn A\n\t\tdataType: int64\n"}
    ).items():
        (tables_dir / filename).write_text(content, encoding="utf-8", newline="\n")
    if relationships_text is not None:
        (definition / "relationships.tmdl").write_text(
            relationships_text, encoding="utf-8", newline="\n"
        )
    return root


def _invoke(*args: str) -> Result:
    return CliRunner().invoke(cli, ("table", *args))


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_table_add_creates_document_and_inserts_ref_adjacent_to_same_kind(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        model_text="model M\n\nref table A\n\nref role R\n",
        tables={"A.tmdl": "table A\n\tcolumn A\n\t\tdataType: int64\n"},
    )
    result = _invoke(
        "add",
        "--model",
        str(model),
        "--name",
        "New Table",
        "--description",
        "Line one\n\nLine three",
        "--json",
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["data"]["plan"]["changes"][0]["operation"] == "add table 'New Table'"
    assert payload["data"]["changed_files"] == ["model.tmdl", "tables/New Table.tmdl"]
    assert (model / "definition" / "model.tmdl").read_text(encoding="utf-8") == (
        "model M\n\nref table A\nref table 'New Table'\n\nref role R\n"
    )
    assert (model / "definition" / "tables" / "New Table.tmdl").read_text(encoding="utf-8") == (
        "/// Line one\n///\n/// Line three\ntable 'New Table'\n"
    )


def test_table_add_appends_new_ref_group_when_model_has_no_ref_sections(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        model_text="model M\n\tculture: en-US\n",
        tables={},
    )
    result = _invoke("add", "--model", str(model), "--name", "T", "--json")
    assert result.exit_code == 0, result.output
    assert (model / "definition" / "model.tmdl").read_text(encoding="utf-8") == (
        "model M\n\tculture: en-US\n\nref table T\n"
    )
    assert (model / "definition" / "tables" / "T.tmdl").read_text(encoding="utf-8") == ("table T\n")


def test_table_add_appends_table_group_after_other_ref_groups(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        model_text="model M\n\nref role R\n",
        tables={},
    )
    result = _invoke("add", "--model", str(model), "--name", "T", "--json")
    assert result.exit_code == 0, result.output
    assert (model / "definition" / "model.tmdl").read_text(encoding="utf-8") == (
        "model M\n\nref role R\n\nref table T\n"
    )


@pytest.mark.parametrize(
    "name",
    [
        "Bad/Name",
        "Bad\\Name",
        "..",
        ".",
        "Bad:Name",
        "Bad<Name",
        "Bad>Name",
        'Bad"Name',
        "Bad|Name",
        "Bad?Name",
        "Bad*Name",
        "CON",
        "con.txt",
        "nul",
        "LPT1",
        "Trailing.",
        "Trailing ",
        "Line\nBreak",
        "Tab\tName",
    ],
)
def test_table_add_rejects_unsafe_filenames_without_writing(tmp_path: Path, name: str) -> None:
    model = _write_model(tmp_path / "M.SemanticModel")
    before = _snapshot(model)
    result = _invoke("add", "--model", str(model), "--name", name, "--json")
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "validation.failed"
    assert any(item["id"] == "model.unsafe-filename" for item in payload["error"]["diagnostics"])
    assert _snapshot(model) == before


def test_table_add_refuses_existing_table_orphan_target_and_case_collision(
    tmp_path: Path,
) -> None:
    existing = _write_model(tmp_path / "Existing.SemanticModel")
    before = _snapshot(existing)
    duplicate = _invoke("add", "--model", str(existing), "--name", "A", "--json")
    assert duplicate.exit_code == 1
    payload = json.loads(duplicate.stdout)
    assert payload["error"]["code"] == "validation.failed"
    assert any(
        item["id"] == "model.duplicate-declaration" for item in payload["error"]["diagnostics"]
    )
    assert _snapshot(existing) == before

    orphan = _write_model(
        tmp_path / "Orphan.SemanticModel",
        model_text="model M\n",
        tables={"Orphan.tmdl": "table Other\n"},
    )
    before_orphan = _snapshot(orphan)
    orphan_result = _invoke("add", "--model", str(orphan), "--name", "Orphan", "--json")
    assert orphan_result.exit_code == 1
    orphan_payload = json.loads(orphan_result.stdout)
    assert orphan_payload["error"]["code"] == "validation.failed"
    assert any(item["id"] == "model.orphan-file" for item in orphan_payload["error"]["diagnostics"])
    assert _snapshot(orphan) == before_orphan

    collision = _write_model(
        tmp_path / "Collision.SemanticModel",
        model_text="model M\n",
        tables={"Sales.tmdl": "table Other\n"},
    )
    before_collision = _snapshot(collision)
    collision_result = _invoke(
        "add",
        "--model",
        str(collision),
        "--name",
        "sales",
        "--json",
    )
    assert collision_result.exit_code == 1
    collision_payload = json.loads(collision_result.stdout)
    assert collision_payload["error"]["code"] == "validation.failed"
    assert any(
        item["id"] == "model.unsafe-filename" for item in collision_payload["error"]["diagnostics"]
    )
    assert _snapshot(collision) == before_collision


def test_table_update_adds_description_and_hidden_then_clears_and_noops(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        model_text="model M\n\nref table T\n",
        tables={
            "T.tmdl": (
                "table T\n\n\t// keep\n\tlineageTag: abc\n\n\tcolumn A\n\t\tdataType: int64\n"
            )
        },
    )
    table_file = model / "definition" / "tables" / "T.tmdl"
    args = (
        "update",
        "--model",
        str(model),
        "--name",
        "T",
        "--description",
        "Desc line\n\nMore",
        "--is-hidden",
        "--json",
    )
    result = _invoke(*args)
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["data"]["plan"]["changes"][0]["operation"] == "update table 'T'"
    expected = (
        "/// Desc line\n"
        "///\n"
        "/// More\n"
        "table T\n"
        "\n"
        "\t// keep\n"
        "\tlineageTag: abc\n"
        "\tisHidden\n"
        "\n"
        "\tcolumn A\n"
        "\t\tdataType: int64\n"
    )
    assert table_file.read_text(encoding="utf-8") == expected
    mtime = table_file.stat().st_mtime_ns
    after = _snapshot(model)

    again = _invoke(*args)
    assert again.exit_code == 0, again.output
    payload = json.loads(again.stdout)
    assert payload["data"]["plan"]["changes"] == []
    assert payload["data"]["applied"] is False
    assert payload["data"]["changed_files"] == []
    assert _snapshot(model) == after
    assert table_file.stat().st_mtime_ns == mtime

    cleared = _invoke(
        "update",
        "--model",
        str(model),
        "--name",
        "T",
        "--clear",
        "description",
        "--no-is-hidden",
        "--json",
    )
    assert cleared.exit_code == 0, cleared.output
    expected_cleared = (
        "table T\n\n\t// keep\n\tlineageTag: abc\n\n\tcolumn A\n\t\tdataType: int64\n"
    )
    assert table_file.read_text(encoding="utf-8") == expected_cleared


def test_table_update_rejects_unknown_clear_and_conflicts(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        model_text="model M\n\nref table A\n",
    )
    before = _snapshot(model)
    unknown = _invoke(
        "update",
        "--model",
        str(model),
        "--name",
        "A",
        "--clear",
        "owner",
        "--json",
    )
    assert unknown.exit_code == 2
    assert json.loads(unknown.stdout)["error"]["code"] == "cli.usage.invalid-value"
    conflict = _invoke(
        "update",
        "--model",
        str(model),
        "--name",
        "A",
        "--clear",
        "description",
        "--description",
        "x",
        "--json",
    )
    assert conflict.exit_code == 2
    assert json.loads(conflict.stdout)["error"]["code"] == ("cli.usage.conflicting-options")
    assert _snapshot(model) == before


def test_table_delete_removes_file_and_ref_and_adjusts_grouping(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        model_text="model M\n\nref table T\nref table U\n\nref role R\n",
        tables={
            "T.tmdl": "table T\n\tcolumn A\n\t\tdataType: int64\n",
            "U.tmdl": "table U\n\tcolumn B\n\t\tdataType: int64\n",
        },
    )
    table_file = model / "definition" / "tables" / "T.tmdl"
    result = _invoke("delete", "--model", str(model), "--name", "T", "--json")
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["data"]["plan"]["changes"][0]["operation"] == "delete table 'T'"
    assert payload["data"]["changed_files"] == ["model.tmdl", "tables/T.tmdl"]
    assert not table_file.exists()
    assert (model / "definition" / "model.tmdl").read_text(encoding="utf-8") == (
        "model M\n\nref table U\n\nref role R\n"
    )
    assert (model / "definition" / "tables" / "U.tmdl").read_text(encoding="utf-8") == (
        "table U\n\tcolumn B\n\t\tdataType: int64\n"
    )


@pytest.mark.parametrize(
    ("model_text", "expected_model"),
    [
        ("model M\n\nref table T\n\nref role R\n", "model M\n\nref role R\n"),
        ("model M\n\nref role R\n\nref table T\n", "model M\n\nref role R\n"),
        ("model M\n\nref table T\n", "model M\n"),
    ],
)
def test_table_delete_removes_blank_line_when_ref_group_empties(
    tmp_path: Path,
    model_text: str,
    expected_model: str,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        model_text=model_text,
        tables={"T.tmdl": "table T\n\tcolumn A\n\t\tdataType: int64\n"},
    )
    result = _invoke("delete", "--model", str(model), "--name", "T", "--json")
    assert result.exit_code == 0, result.output
    assert (model / "definition" / "model.tmdl").read_text(encoding="utf-8") == expected_model


def test_table_delete_fails_closed_when_in_use_by_relationship_sort_or_dax(
    tmp_path: Path,
) -> None:
    relationship_model = _write_model(
        tmp_path / "Relationship.SemanticModel",
        model_text="model M\n\nref table T\nref table U\n",
        tables={
            "T.tmdl": "table T\n\tcolumn A\n\t\tdataType: int64\n",
            "U.tmdl": "table U\n\tcolumn B\n\t\tdataType: int64\n",
        },
        relationships_text=("relationship R\n\tfromColumn: T.A\n\ttoColumn: U.B\n"),
    )
    before = _snapshot(relationship_model)
    rel_result = _invoke(
        "delete",
        "--model",
        str(relationship_model),
        "--name",
        "T",
        "--json",
    )
    assert rel_result.exit_code == 1
    assert json.loads(rel_result.stdout)["error"]["code"] == "table.in-use"
    assert _snapshot(relationship_model) == before

    sort_model = _write_model(
        tmp_path / "Sort.SemanticModel",
        model_text="model M\n\nref table T\nref table U\n",
        tables={
            "T.tmdl": "table T\n\tcolumn A\n\t\tdataType: int64\n",
            "U.tmdl": ("table U\n\tcolumn B\n\t\tdataType: int64\n\t\tsortByColumn: T.A\n"),
        },
    )
    before_sort = _snapshot(sort_model)
    sort_result = _invoke("delete", "--model", str(sort_model), "--name", "T", "--json")
    assert sort_result.exit_code == 1
    assert json.loads(sort_result.stdout)["error"]["code"] == "table.in-use"
    assert _snapshot(sort_model) == before_sort

    dax_model = _write_model(
        tmp_path / "Dax.SemanticModel",
        model_text="model M\n\nref table T\nref table U\n",
        tables={
            "T.tmdl": "table T\n\tcolumn A\n\t\tdataType: int64\n",
            "U.tmdl": ("table U\n\tcolumn B\n\t\tdataType: int64\n\n\tmeasure Total = SUM(T[A])\n"),
        },
    )
    before_dax = _snapshot(dax_model)
    dax_result = _invoke("delete", "--model", str(dax_model), "--name", "T", "--json")
    assert dax_result.exit_code == 1
    assert json.loads(dax_result.stdout)["error"]["code"] == "table.in-use"
    assert _snapshot(dax_model) == before_dax


def test_table_delete_missing_table_and_dry_run_touch_nothing(tmp_path: Path) -> None:
    model = _write_model(tmp_path / "M.SemanticModel")
    before = _snapshot(model)
    missing = _invoke("delete", "--model", str(model), "--name", "Nope", "--json")
    assert missing.exit_code == 1
    assert json.loads(missing.stdout)["error"]["code"] == "table.not-found"
    dry = _invoke(
        "delete",
        "--model",
        str(model),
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
    assert not list(model.rglob(".*pbikit*"))


def test_table_add_and_delete_preserve_model_bom_crlf_and_final_newline_state(
    tmp_path: Path,
) -> None:
    model = tmp_path / "Bytes.SemanticModel"
    definition = model / "definition"
    tables = definition / "tables"
    tables.mkdir(parents=True)
    model_file = definition / "model.tmdl"
    model_file.write_bytes(b"\xef\xbb\xbfmodel M\r\n\r\nref table A\r\n\r\nref role R\r\n")
    (tables / "A.tmdl").write_bytes(b"\xef\xbb\xbftable A\r\n\tcolumn A\r\n\t\tdataType: int64\r\n")
    added = _invoke("add", "--model", str(model), "--name", "B", "--json")
    assert added.exit_code == 0, added.output
    assert model_file.read_bytes() == (
        b"\xef\xbb\xbfmodel M\r\n\r\nref table A\r\nref table B\r\n\r\nref role R\r\n"
    )
    assert (tables / "B.tmdl").read_bytes() == b"table B\n"
    deleted = _invoke("delete", "--model", str(model), "--name", "A", "--json")
    assert deleted.exit_code == 0, deleted.output
    assert model_file.read_bytes() == (
        b"\xef\xbb\xbfmodel M\r\n\r\nref table B\r\n\r\nref role R\r\n"
    )
    assert not (tables / "A.tmdl").exists()


def test_table_update_preserves_crlf_bom_and_no_final_newline(tmp_path: Path) -> None:
    model = tmp_path / "BytesUpdate.SemanticModel"
    definition = model / "definition"
    tables = definition / "tables"
    tables.mkdir(parents=True)
    (definition / "model.tmdl").write_bytes(b"model M\n\nref table T\n")
    table_file = tables / "T.tmdl"
    table_file.write_bytes(b"\xef\xbb\xbftable T\r\n\tcolumn A\r\n\t\tdataType: int64")
    result = _invoke(
        "update",
        "--model",
        str(model),
        "--name",
        "T",
        "--description",
        "Desc",
        "--is-hidden",
        "--json",
    )
    assert result.exit_code == 0, result.output
    assert table_file.read_bytes() == (
        b"\xef\xbb\xbf/// Desc\r\ntable T\r\n\tisHidden\r\n\tcolumn A\r\n\t\tdataType: int64"
    )
