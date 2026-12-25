"""End-to-end real-world model workflow: BOM, CRLF, unicode, and quoted names."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from click.testing import CliRunner, Result

from pbikit.cli import cli

if TYPE_CHECKING:
    from pathlib import Path

RELATIONSHIP_ID = "11111111-1111-4111-8111-111111111111"


def _invoke(*args: str) -> Result:
    return CliRunner().invoke(cli, args)


def _write_real_world_model(root: Path) -> dict[str, bytes]:
    definition = root / "definition"
    tables = definition / "tables"
    tables.mkdir(parents=True)
    model_text = (
        "/// Modèle de test with unicode.\n"
        "model 'Édge Model'\n"
        "\n"
        "\tculture: en-GB\n"
        "\n"
        "ref table 'Sales (USD)'\n"
        "ref table 'Dim.Customer'\n"
        "ref table 'It''s Data'\n"
    )
    (definition / "model.tmdl").write_bytes(
        b"\xef\xbb\xbf" + model_text.replace("\n", "\r\n").encode("utf-8")
    )
    customer_text = (
        "/// Customer dimension.\n"
        "table 'Dim.Customer'\n"
        "\n"
        "\tcolumn 'ID.No'\n"
        "\t\tdataType: int64\n"
        "\t\tisKey\n"
        "\n"
        "\tcolumn Name\n"
        "\t\tdataType: string\n"
        "\n"
        "\tmeasure 'Customer Count' = COUNTROWS('Dim.Customer')\n"
    )
    (tables / "Dim.Customer.tmdl").write_bytes(customer_text.replace("\n", "\r\n").encode("utf-8"))
    other_text = (
        "table 'It''s Data'\n"
        "\n"
        "\tcolumn Key\n"
        "\t\tdataType: int64\n"
        "\n"
        "\tcolumn Label\n"
        "\t\tdataType: string\n"
    )
    (tables / "It's Data.tmdl").write_bytes(other_text.replace("\n", "\r\n").encode("utf-8"))
    sales_text = (
        "/// Sales fact table.\n"
        "table 'Sales (USD)'\n"
        "\n"
        "\tcolumn CustomerKey\n"
        "\t\tdataType: int64\n"
        "\n"
        "\tcolumn 'Amount €'\n"
        "\t\tdataType: double\n"
        '\t\tformatString: "#,##0.00 €"\n'
        "\t\tsummarizeBy: sum\n"
        "\n"
        "\tmeasure 'Total €' = SUM('Sales (USD)'[Amount €])\n"
        '\t\tformatString: "#,##0.00 €"\n'
        "\n"
        "\tmeasure 'Multiline Fenced' = ```\n"
        "\t\tVAR __subtotal = SUM('Sales (USD)'[Amount €])\n"
        "\t\tRETURN\n"
        "\t\t\tDIVIDE(__subtotal, COUNTROWS('Sales (USD)'))\n"
        "\t\t```\n"
    )
    (tables / "Sales (USD).tmdl").write_bytes(
        b"\xef\xbb\xbf" + sales_text.replace("\n", "\r\n").encode("utf-8")
    )
    relationships_text = (
        "/// Sales to customer.\n"
        f"relationship {RELATIONSHIP_ID}\n"
        "\tfromColumn: 'Sales (USD)'.CustomerKey\n"
        "\ttoColumn: 'Dim.Customer'.'ID.No'\n"
    )
    (definition / "relationships.tmdl").write_bytes(
        relationships_text.replace("\n", "\r\n").encode("utf-8")
    )
    return {
        path.relative_to(definition).as_posix(): path.read_bytes()
        for path in sorted(definition.rglob("*.tmdl"))
    }


def _assert_crlf_with_bom(data: bytes) -> None:
    assert data.startswith(b"\xef\xbb\xbf")
    _assert_crlf(data)


def _assert_crlf(data: bytes) -> None:
    assert b"\r\n" in data
    assert data.count(b"\n") == data.count(b"\r\n")


def test_real_world_unicode_quoted_model_crud_preserves_bytes_and_validates(
    tmp_path: Path,
) -> None:
    model = tmp_path / "Edge.SemanticModel"
    original = _write_real_world_model(model)
    definition = model / "definition"

    inspected = _invoke("model", "inspect", "--model", str(model), "--json")
    assert inspected.exit_code == 0, inspected.output
    facts = json.loads(inspected.stdout)["data"]
    assert facts["model"]["name"] == "Édge Model"
    assert {table["name"] for table in facts["tables"]} == {
        "Sales (USD)",
        "Dim.Customer",
        "It's Data",
    }
    assert facts["counts"]["relationships"] == 1

    added = _invoke(
        "measure",
        "add",
        "--model",
        str(model),
        "--table",
        "Sales (USD)",
        "--name",
        "Marge €",
        "--expression",
        "VAR total = 1\nRETURN total + 1",
        "--format-string",
        "0.0%",
        "--display-folder",
        "Résumé/Profit",
        "--description",
        "Marge calculée.\nDeuxième ligne.",
        "--json",
    )
    assert added.exit_code == 0, added.output
    assert json.loads(added.stdout)["data"]["changed_files"] == ["tables/Sales (USD).tmdl"]
    sales_bytes = (definition / "tables" / "Sales (USD).tmdl").read_bytes()
    _assert_crlf_with_bom(sales_bytes)
    assert "measure 'Marge €' =".encode() in sales_bytes
    assert "/// Deuxième ligne.".encode() in sales_bytes
    untouched = (
        "model.tmdl",
        "relationships.tmdl",
        "tables/Dim.Customer.tmdl",
        "tables/It's Data.tmdl",
    )
    for name in untouched:
        assert (definition / name).read_bytes() == original[name]

    updated = _invoke(
        "measure",
        "update",
        "--model",
        str(model),
        "--table",
        "Sales (USD)",
        "--name",
        "Multiline Fenced",
        "--format-string",
        "0.00%",
        "--json",
    )
    assert updated.exit_code == 0, updated.output
    sales_after_update = (definition / "tables" / "Sales (USD).tmdl").read_bytes()
    _assert_crlf_with_bom(sales_after_update)
    assert (
        b"\t\tVAR __subtotal = SUM('Sales (USD)'[Amount \xe2\x82\xac])\r\n"
        b"\t\tRETURN\r\n"
        b"\t\t\tDIVIDE(__subtotal, COUNTROWS('Sales (USD)'))\r\n"
        b"\t\t```\r\n"
    ) in sales_after_update

    relationship = _invoke(
        "relationship",
        "add",
        "--model",
        str(model),
        "--from-table",
        "It's Data",
        "--from-column",
        "Key",
        "--to-table",
        "Sales (USD)",
        "--to-column",
        "CustomerKey",
        "--cross-filtering-behavior",
        "bothDirections",
        "--json",
    )
    assert relationship.exit_code == 0, relationship.output
    relationship_bytes = (definition / "relationships.tmdl").read_bytes()
    _assert_crlf(relationship_bytes)
    assert b"\tfromColumn: 'It''s Data'.Key\r\n" in relationship_bytes
    assert b"\ttoColumn: 'Sales (USD)'.CustomerKey\r\n" in relationship_bytes

    column = _invoke(
        "column",
        "add",
        "--model",
        str(model),
        "--table",
        "Dim.Customer",
        "--name",
        "Segment",
        "--data-type",
        "string",
        "--sort-by-column",
        "Name",
        "--json",
    )
    assert column.exit_code == 0, column.output
    assert "\t\tsortByColumn: Name\n" in (definition / "tables" / "Dim.Customer.tmdl").read_text(
        encoding="utf-8"
    )

    validated = _invoke("model", "validate", "--model", str(model), "--json")
    assert validated.exit_code == 0, validated.output
    assert json.loads(validated.stdout)["data"] == {
        "valid": True,
        "error_count": 0,
        "warning_count": 0,
    }

    deleted_relationship = _invoke(
        "relationship",
        "delete",
        "--model",
        str(model),
        "--from-table",
        "It's Data",
        "--from-column",
        "Key",
        "--to-table",
        "Sales (USD)",
        "--to-column",
        "CustomerKey",
        "--json",
    )
    assert deleted_relationship.exit_code == 0, deleted_relationship.output
    deleted_column = _invoke(
        "column",
        "delete",
        "--model",
        str(model),
        "--table",
        "Dim.Customer",
        "--name",
        "Segment",
        "--json",
    )
    assert deleted_column.exit_code == 0, deleted_column.output
    deleted_measure = _invoke(
        "measure",
        "delete",
        "--model",
        str(model),
        "--table",
        "Sales (USD)",
        "--name",
        "Marge €",
        "--json",
    )
    assert deleted_measure.exit_code == 0, deleted_measure.output

    assert (definition / "model.tmdl").read_bytes() == original["model.tmdl"]
    relationships_after = (definition / "relationships.tmdl").read_bytes()
    _assert_crlf(relationships_after)
    assert relationships_after.rstrip(b"\r\n") == original["relationships.tmdl"].rstrip(b"\r\n")
    revalidated = _invoke("model", "validate", "--model", str(model), "--json")
    assert revalidated.exit_code == 0, revalidated.output
    assert json.loads(revalidated.stdout)["data"]["valid"] is True
