"""End-to-end relationship CRUD by endpoints, option updates, and safety."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner, Result

from pbikit.cli import cli

if TYPE_CHECKING:
    from pathlib import Path

UUID_V4 = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
RELATIONSHIP_ID = "11111111-1111-4111-8111-111111111111"


def _write_model(
    root: Path,
    *,
    model_text: str = "model M\n\nref table T\nref table U\n",
    tables: dict[str, str] | None = None,
    relationships_text: str | None = None,
    legacy_relationships_text: str | None = None,
) -> Path:
    definition = root / "definition"
    tables_dir = definition / "tables"
    tables_dir.mkdir(parents=True, exist_ok=True)
    (definition / "model.tmdl").write_text(model_text, encoding="utf-8", newline="\n")
    for filename, content in (
        tables
        or {
            "T.tmdl": "table T\n\tcolumn A\n\t\tdataType: int64\n",
            "U.tmdl": "table U\n\tcolumn B\n\t\tdataType: int64\n",
        }
    ).items():
        (tables_dir / filename).write_text(content, encoding="utf-8", newline="\n")
    if relationships_text is not None:
        (definition / "relationships.tmdl").write_text(
            relationships_text, encoding="utf-8", newline="\n"
        )
    if legacy_relationships_text is not None:
        (definition / "relationship.tmdl").write_text(
            legacy_relationships_text,
            encoding="utf-8",
            newline="\n",
        )
    return root


def _invoke(*args: str) -> Result:
    return CliRunner().invoke(cli, ("relationship", *args))


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _endpoints_args(
    *,
    from_table: str = "T",
    from_column: str = "A",
    to_table: str = "U",
    to_column: str = "B",
) -> tuple[str, ...]:
    return (
        "--from-table",
        from_table,
        "--from-column",
        from_column,
        "--to-table",
        to_table,
        "--to-column",
        to_column,
    )


def test_relationship_add_creates_new_file_with_uuid_and_canonical_options(
    tmp_path: Path,
) -> None:
    model = _write_model(tmp_path / "M.SemanticModel")
    result = _invoke(
        "add",
        "--model",
        str(model),
        *_endpoints_args(),
        "--from-cardinality",
        "one",
        "--to-cardinality",
        "many",
        "--cross-filtering-behavior",
        "bothDirections",
        "--no-is-active",
        "--json",
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["data"]["changed_files"] == ["relationships.tmdl"]
    assert payload["data"]["applied"] is True
    relationship_file = model / "definition" / "relationships.tmdl"
    text = relationship_file.read_text(encoding="utf-8")
    identifier = UUID_V4.search(text)
    assert identifier is not None
    expected = (
        f"relationship {identifier.group(0)}\n"
        "\tfromColumn: T.A\n"
        "\ttoColumn: U.B\n"
        "\tisActive: false\n"
        "\tcrossFilteringBehavior: bothDirections\n"
        "\tfromCardinality: one\n"
        "\ttoCardinality: many\n"
    )
    assert text == expected


def test_relationship_add_omits_default_options_and_quotes_endpoint_segments(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        tables={
            "T.tmdl": "table T\n\tcolumn 'Account ID'\n\t\tdataType: int64\n",
            "U.tmdl": 'table U\n\tcolumn "Col\'on"\n\t\tdataType: string\n',
        },
    )
    result = _invoke(
        "add",
        "--model",
        str(model),
        *_endpoints_args(from_column="Account ID", to_column="Col'on"),
        "--from-cardinality",
        "many",
        "--to-cardinality",
        "one",
        "--cross-filtering-behavior",
        "oneDirection",
        "--is-active",
        "--json",
    )
    assert result.exit_code == 0, result.output
    text = (model / "definition" / "relationships.tmdl").read_text(encoding="utf-8")
    identifier = UUID_V4.search(text)
    assert identifier is not None
    assert text == (
        f"relationship {identifier.group(0)}\n"
        "\tfromColumn: T.'Account ID'\n"
        "\ttoColumn: U.'Col''on'\n"
    )


def test_relationship_add_appends_to_existing_canonical_file_preserving_bytes(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        relationships_text=(
            f"/// Existing.\n"
            f"relationship {RELATIONSHIP_ID}\n"
            "\tfromColumn: T.A\n"
            "\ttoColumn: U.B\n"
            "\tcrossFilteringBehavior: bothDirections\n"
        ),
    )
    relationship_file = model / "definition" / "relationships.tmdl"
    result = _invoke(
        "add",
        "--model",
        str(model),
        *_endpoints_args(from_table="U", from_column="B", to_table="T", to_column="A"),
        "--json",
    )
    assert result.exit_code == 0, result.output
    text = relationship_file.read_text(encoding="utf-8")
    new_identifier = next(
        match for match in UUID_V4.finditer(text) if match.group(0) != RELATIONSHIP_ID
    )
    assert text == (
        f"/// Existing.\n"
        f"relationship {RELATIONSHIP_ID}\n"
        "\tfromColumn: T.A\n"
        "\ttoColumn: U.B\n"
        "\tcrossFilteringBehavior: bothDirections\n"
        "\n"
        f"relationship {new_identifier.group(0)}\n"
        "\tfromColumn: U.B\n"
        "\ttoColumn: T.A\n"
    )


def test_relationship_add_edits_legacy_relationship_file(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        legacy_relationships_text=(
            f"relationship {RELATIONSHIP_ID}\n\tfromColumn: U.B\n\ttoColumn: T.A\n"
        ),
    )
    result = _invoke(
        "add",
        "--model",
        str(model),
        *_endpoints_args(),
        "--no-is-active",
        "--json",
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["data"]["changed_files"] == ["relationship.tmdl"]
    assert not (model / "definition" / "relationships.tmdl").exists()
    text = (model / "definition" / "relationship.tmdl").read_text(encoding="utf-8")
    new_identifier = next(
        match for match in UUID_V4.finditer(text) if match.group(0) != RELATIONSHIP_ID
    )
    assert text == (
        f"relationship {RELATIONSHIP_ID}\n"
        "\tfromColumn: U.B\n"
        "\ttoColumn: T.A\n"
        "\n"
        f"relationship {new_identifier.group(0)}\n"
        "\tfromColumn: T.A\n"
        "\ttoColumn: U.B\n"
        "\tisActive: false\n"
    )


def test_relationship_add_fails_hard_when_both_relationship_files_exist(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        relationships_text="",
        legacy_relationships_text="",
    )
    before = _snapshot(model)
    result = _invoke(
        "add",
        "--model",
        str(model),
        *_endpoints_args(),
        "--json",
    )
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "validation.failed"
    assert any(
        item["id"] == "model.ambiguous-relationship-file"
        for item in payload["error"]["diagnostics"]
    )
    assert _snapshot(model) == before


def test_relationship_add_rejects_duplicate_ordered_endpoint_pair(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        relationships_text=(
            f"relationship {RELATIONSHIP_ID}\n\tfromColumn: T.A\n\ttoColumn: U.B\n"
        ),
    )
    before = _snapshot(model)
    result = _invoke(
        "add",
        "--model",
        str(model),
        *_endpoints_args(from_table="t", from_column="a", to_table="u", to_column="b"),
        "--json",
    )
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "validation.failed"
    assert any(item["id"] == "relationship.duplicate" for item in payload["error"]["diagnostics"])
    assert _snapshot(model) == before


@pytest.mark.parametrize(
    ("table", "column", "code"),
    [
        ("Nope", "A", "table.not-found"),
        ("T", "Missing", "column.not-found"),
    ],
)
def test_relationship_add_missing_endpoint_fails_closed(
    tmp_path: Path,
    table: str,
    column: str,
    code: str,
) -> None:
    model = _write_model(tmp_path / "M.SemanticModel")
    before = _snapshot(model)
    result = _invoke(
        "add",
        "--model",
        str(model),
        *_endpoints_args(from_table=table, from_column=column),
        "--json",
    )
    assert result.exit_code == 1
    assert json.loads(result.stdout)["error"]["code"] == code
    assert _snapshot(model) == before


def test_relationship_add_rejects_invalid_options(tmp_path: Path) -> None:
    model = _write_model(tmp_path / "M.SemanticModel")
    before = _snapshot(model)
    result = _invoke(
        "add",
        "--model",
        str(model),
        *_endpoints_args(),
        "--from-cardinality",
        "lots",
        "--json",
    )
    assert result.exit_code == 2
    assert json.loads(result.stdout)["error"]["code"] == "cli.usage.invalid-value"
    assert _snapshot(model) == before


def test_relationship_update_edits_clears_and_preserves_identifier_and_endpoints(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        relationships_text=(
            "/// Keep description.\n"
            f"relationship {RELATIONSHIP_ID}\n"
            "\tfromColumn: T.A\n"
            "\ttoColumn: U.B\n"
            "\tisActive: false\n"
            "\tcrossFilteringBehavior: oneDirection\n"
            "\tfromCardinality: many\n"
            "\ttoCardinality: one\n"
        ),
    )
    relationship_file = model / "definition" / "relationships.tmdl"
    update_args = (
        "update",
        "--model",
        str(model),
        *_endpoints_args(from_table="t", from_column="a", to_table="u", to_column="b"),
        "--from-cardinality",
        "one",
        "--to-cardinality",
        "many",
        "--cross-filtering-behavior",
        "bothDirections",
        "--is-active",
        "--json",
    )
    result = _invoke(*update_args)
    assert result.exit_code == 0, result.output
    expected = (
        "/// Keep description.\n"
        f"relationship {RELATIONSHIP_ID}\n"
        "\tfromColumn: T.A\n"
        "\ttoColumn: U.B\n"
        "\tcrossFilteringBehavior: bothDirections\n"
        "\tfromCardinality: one\n"
        "\ttoCardinality: many\n"
    )
    assert relationship_file.read_text(encoding="utf-8") == expected
    mtime = relationship_file.stat().st_mtime_ns
    after = _snapshot(model)

    again = _invoke(*update_args)
    assert again.exit_code == 0, again.output
    payload = json.loads(again.stdout)
    assert payload["data"]["plan"]["changes"] == []
    assert payload["data"]["applied"] is False
    assert _snapshot(model) == after
    assert relationship_file.stat().st_mtime_ns == mtime

    cleared = _invoke(
        "update",
        "--model",
        str(model),
        *_endpoints_args(),
        "--clear",
        "from-cardinality",
        "--clear",
        "to-cardinality",
        "--no-is-active",
        "--json",
    )
    assert cleared.exit_code == 0, cleared.output
    assert relationship_file.read_text(encoding="utf-8") == (
        "/// Keep description.\n"
        f"relationship {RELATIONSHIP_ID}\n"
        "\tfromColumn: T.A\n"
        "\ttoColumn: U.B\n"
        "\tcrossFilteringBehavior: bothDirections\n"
        "\tisActive: false\n"
    )


def test_relationship_update_preserves_legacy_spelling_and_adds_missing_option(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        legacy_relationships_text=(
            f"relationship {RELATIONSHIP_ID}\n"
            "\tfromColumn: T.A\n"
            "\ttoColumn: U.B\n"
            "\tFromCardinality = many\n"
        ),
    )
    result = _invoke(
        "update",
        "--model",
        str(model),
        *_endpoints_args(),
        "--from-cardinality",
        "many",
        "--to-cardinality",
        "many",
        "--no-is-active",
        "--json",
    )
    assert result.exit_code == 0, result.output
    assert (model / "definition" / "relationship.tmdl").read_text(encoding="utf-8") == (
        f"relationship {RELATIONSHIP_ID}\n"
        "\tfromColumn: T.A\n"
        "\ttoColumn: U.B\n"
        "\tFromCardinality = many\n"
        "\tisActive: false\n"
        "\ttoCardinality: many\n"
    )


def test_relationship_update_rejects_invalid_clear_and_conflicts(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        relationships_text=(
            f"relationship {RELATIONSHIP_ID}\n\tfromColumn: T.A\n\ttoColumn: U.B\n"
        ),
    )
    before = _snapshot(model)
    unknown = _invoke(
        "update",
        "--model",
        str(model),
        *_endpoints_args(),
        "--clear",
        "description",
        "--json",
    )
    assert unknown.exit_code == 2
    assert json.loads(unknown.stdout)["error"]["code"] == "cli.usage.invalid-value"
    conflict = _invoke(
        "update",
        "--model",
        str(model),
        *_endpoints_args(),
        "--clear",
        "is-active",
        "--no-is-active",
        "--json",
    )
    assert conflict.exit_code == 2
    assert json.loads(conflict.stdout)["error"]["code"] == "cli.usage.conflicting-options"
    assert _snapshot(model) == before


@pytest.mark.parametrize(
    ("relationships", "code"),
    [
        (
            f"relationship {RELATIONSHIP_ID}\n\tfromColumn: T.C\n\ttoColumn: U.B\n",
            "relationship.not-found",
        ),
        (
            f"relationship {RELATIONSHIP_ID}\n\tfromColumn: U.B\n\ttoColumn: T.A\n",
            "relationship.not-found",
        ),
        (
            (
                f"relationship {RELATIONSHIP_ID}\n\tfromColumn: T.A\n\ttoColumn: U.B\n\n"
                "relationship 22222222-2222-4222-8222-222222222222\n"
                "\tfromColumn: T.A\n\ttoColumn: U.B\n"
            ),
            "relationship.ambiguous",
        ),
    ],
)
def test_relationship_update_missing_or_ambiguous_endpoints_fail_closed(
    tmp_path: Path,
    relationships: str,
    code: str,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        relationships_text=relationships,
    )
    before = _snapshot(model)
    result = _invoke(
        "update",
        "--model",
        str(model),
        *_endpoints_args(),
        "--is-active",
        "--json",
    )
    assert result.exit_code == 1
    assert json.loads(result.stdout)["error"]["code"] == code
    assert _snapshot(model) == before


def test_relationship_delete_removes_span_description_and_blank_line_only(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        relationships_text=(
            f"relationship {RELATIONSHIP_ID}\n"
            "\tfromColumn: T.A\n"
            "\ttoColumn: U.B\n"
            "\n"
            "/// Remove me\n"
            "relationship 22222222-2222-4222-8222-222222222222\n"
            "\tfromColumn: U.B\n"
            "\ttoColumn: T.A\n"
            "\n"
            "// keep\n"
            "relationship 33333333-3333-4333-8333-333333333333\n"
            "\tfromColumn: T.A\n"
            "\ttoColumn: U.B\n"
            "\textraProperty: keep\n"
        ),
    )
    relationship_file = model / "definition" / "relationships.tmdl"
    result = _invoke(
        "delete",
        "--model",
        str(model),
        *_endpoints_args(from_table="U", from_column="B", to_table="T", to_column="A"),
        "--json",
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["data"]["changed_files"] == ["relationships.tmdl"]
    text = relationship_file.read_text(encoding="utf-8")
    assert "/// Remove me" not in text
    assert "22222222-2222-4222-8222-222222222222" not in text
    assert f"relationship {RELATIONSHIP_ID}" in text
    assert "// keep" in text
    assert "relationship 33333333-3333-4333-8333-333333333333" in text
    assert "extraProperty: keep" in text
    assert "\n\n\n" not in text


def test_relationship_delete_missing_or_ambiguous_fails_and_dry_run_is_noop(
    tmp_path: Path,
) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        relationships_text=(
            f"/// Note\nrelationship {RELATIONSHIP_ID}\n\tfromColumn: T.A\n\ttoColumn: U.B\n"
        ),
    )
    before = _snapshot(model)
    dry = _invoke(
        "delete",
        "--model",
        str(model),
        *_endpoints_args(),
        "--dry-run",
        "--json",
    )
    assert dry.exit_code == 0, dry.output
    dry_payload = json.loads(dry.stdout)
    assert dry_payload["data"]["applied"] is False
    assert dry_payload["data"]["changed_files"] == []
    assert _snapshot(model) == before
    assert not list(model.rglob("*.tmp"))

    missing = _invoke(
        "delete",
        "--model",
        str(model),
        *_endpoints_args(from_table="U", from_column="B", to_table="T", to_column="A"),
        "--json",
    )
    assert missing.exit_code == 1
    assert json.loads(missing.stdout)["error"]["code"] == "relationship.not-found"
    assert _snapshot(model) == before


def test_added_relationship_blocks_table_and_column_delete(tmp_path: Path) -> None:
    model = _write_model(tmp_path / "M.SemanticModel")
    added = _invoke(
        "add",
        "--model",
        str(model),
        *_endpoints_args(),
        "--json",
    )
    assert added.exit_code == 0, added.output
    before = _snapshot(model)
    column_delete = CliRunner().invoke(
        cli,
        (
            "column",
            "delete",
            "--model",
            str(model),
            "--table",
            "T",
            "--name",
            "A",
            "--json",
        ),
    )
    assert column_delete.exit_code == 1
    assert json.loads(column_delete.stdout)["error"]["code"] == "column.in-use"
    table_delete = CliRunner().invoke(
        cli,
        ("table", "delete", "--model", str(model), "--name", "U", "--json"),
    )
    assert table_delete.exit_code == 1
    assert json.loads(table_delete.stdout)["error"]["code"] == "table.in-use"
    assert _snapshot(model) == before


def test_relationship_update_and_delete_preserve_crlf_bom_and_missing_final_newline(
    tmp_path: Path,
) -> None:
    model = tmp_path / "Bytes.SemanticModel"
    definition = model / "definition"
    tables = definition / "tables"
    tables.mkdir(parents=True)
    (definition / "model.tmdl").write_bytes(b"model M\n\nref table T\nref table U\n")
    (tables / "T.tmdl").write_bytes(b"table T\n\tcolumn A\n\t\tdataType: int64\n")
    (tables / "U.tmdl").write_bytes(b"table U\n\tcolumn B\n\t\tdataType: int64\n")
    relationship_file = definition / "relationships.tmdl"
    relationship_file.write_bytes(
        b"\xef\xbb\xbfrelationship " + RELATIONSHIP_ID.encode() + b"\r\n"
        b"\tfromColumn: T.A\r\n"
        b"\ttoColumn: U.B"
    )
    updated = _invoke(
        "update",
        "--model",
        str(model),
        *_endpoints_args(),
        "--from-cardinality",
        "one",
        "--json",
    )
    assert updated.exit_code == 0, updated.output
    assert relationship_file.read_bytes() == (
        b"\xef\xbb\xbfrelationship " + RELATIONSHIP_ID.encode() + b"\r\n"
        b"\tfromColumn: T.A\r\n"
        b"\ttoColumn: U.B\r\n"
        b"\tfromCardinality: one"
    )
    deleted = _invoke(
        "delete",
        "--model",
        str(model),
        *_endpoints_args(),
        "--json",
    )
    assert deleted.exit_code == 0, deleted.output
    assert relationship_file.read_bytes() == b"\xef\xbb\xbf"


def test_relationship_add_appends_to_existing_crlf_bom_file_preserving_bytes(
    tmp_path: Path,
) -> None:
    model = tmp_path / "Bytes.SemanticModel"
    definition = model / "definition"
    tables = definition / "tables"
    tables.mkdir(parents=True)
    (definition / "model.tmdl").write_bytes(b"model M\n\nref table T\nref table U\n")
    (tables / "T.tmdl").write_bytes(b"table T\n\tcolumn A\n\t\tdataType: int64\n")
    (tables / "U.tmdl").write_bytes(b"table U\n\tcolumn B\n\t\tdataType: int64\n")
    relationship_file = definition / "relationships.tmdl"
    relationship_file.write_bytes(
        b"\xef\xbb\xbfrelationship " + RELATIONSHIP_ID.encode() + b"\r\n"
        b"\tfromColumn: T.A\r\n"
        b"\ttoColumn: U.B"
    )
    result = _invoke(
        "add",
        "--model",
        str(model),
        *_endpoints_args(from_table="U", from_column="B", to_table="T", to_column="A"),
        "--no-is-active",
        "--json",
    )
    assert result.exit_code == 0, result.output
    data = relationship_file.read_bytes()
    assert data.startswith(b"\xef\xbb\xbf")
    assert b"\r\n" in data
    assert b"\n" not in data.replace(b"\r\n", b"")
    text = data[3:].decode("utf-8")
    new_identifier = next(
        match for match in UUID_V4.finditer(text) if match.group(0) != RELATIONSHIP_ID
    )
    assert data == (
        b"\xef\xbb\xbfrelationship " + RELATIONSHIP_ID.encode() + b"\r\n"
        b"\tfromColumn: T.A\r\n"
        b"\ttoColumn: U.B\r\n"
        b"\r\n" + f"relationship {new_identifier.group(0)}\r\n".encode() + b"\tfromColumn: U.B\r\n"
        b"\ttoColumn: T.A\r\n"
        b"\tisActive: false"
    )


@pytest.mark.parametrize("verb", ["update", "delete"])
def test_relationship_update_and_delete_fail_when_both_files_exist(
    tmp_path: Path,
    verb: str,
) -> None:
    relationships = f"relationship {RELATIONSHIP_ID}\n\tfromColumn: T.A\n\ttoColumn: U.B\n"
    model = _write_model(
        tmp_path / "M.SemanticModel",
        relationships_text=relationships,
        legacy_relationships_text=relationships,
    )
    before = _snapshot(model)
    extra = ("--is-active",) if verb == "update" else ()
    result = _invoke(
        verb,
        "--model",
        str(model),
        *_endpoints_args(),
        *extra,
        "--json",
    )
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "validation.failed"
    assert any(
        item["id"] == "model.ambiguous-relationship-file"
        for item in payload["error"]["diagnostics"]
    )
    assert _snapshot(model) == before


def test_relationship_delete_edits_legacy_relationship_file(tmp_path: Path) -> None:
    model = _write_model(
        tmp_path / "M.SemanticModel",
        legacy_relationships_text=(
            f"relationship {RELATIONSHIP_ID}\n\tfromColumn: T.A\n\ttoColumn: U.B\n"
        ),
    )
    result = _invoke(
        "delete",
        "--model",
        str(model),
        *_endpoints_args(),
        "--json",
    )
    assert result.exit_code == 0, result.output
    assert (model / "definition" / "relationship.tmdl").read_text(encoding="utf-8") == ""
    assert not (model / "definition" / "relationships.tmdl").exists()


def test_relationship_add_dry_run_touches_nothing(tmp_path: Path) -> None:
    model = _write_model(tmp_path / "M.SemanticModel")
    before = _snapshot(model)
    result = _invoke(
        "add",
        "--model",
        str(model),
        *_endpoints_args(),
        "--dry-run",
        "--json",
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["data"]["applied"] is False
    assert payload["data"]["changed_files"] == []
    assert _snapshot(model) == before
    assert not list(model.rglob("*.tmp"))
