"""End-to-end model discovery and ``model inspect`` behavior."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner, Result

from pbikit.cli import cli

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
MODEL_DIR = FIXTURES / "models" / "sales" / "Sales.SemanticModel"
SNIPPETS_DIR = FIXTURES / "snippets" / "tmdl"
ENVELOPE_KEYS = {"schema_version", "command", "ok", "data", "warnings", "error"}
ERROR_KEYS = {"code", "message", "hint", "details", "location", "diagnostics"}
DIAGNOSTIC_KEYS = {"id", "severity", "message", "hint", "details", "location"}


@pytest.fixture
def model_copy(tmp_path: Path) -> Path:
    target = tmp_path / MODEL_DIR.name
    shutil.copytree(MODEL_DIR, target)
    return target


def _write_simple_model(root: Path, model_name: str = "Simple") -> Path:
    definition = root / "definition"
    (definition / "tables").mkdir(parents=True, exist_ok=True)
    (definition / "model.tmdl").write_bytes(
        f"model {model_name}\n\tculture: en-US\n\nref table T\n".encode()
    )
    (definition / "tables" / "T.tmdl").write_bytes(
        b"table T\n\tcolumn A\n\t\tdataType: string\n\tmeasure M = COUNTROWS(T)\n"
    )
    return root


def _invoke(*args: str) -> Result:
    return CliRunner().invoke(cli, ("model", "inspect", *args))


def test_all_three_model_option_forms_return_the_same_json_facts(model_copy: Path) -> None:
    definition_dir = model_copy / "definition"
    forms = [
        model_copy,
        definition_dir,
        definition_dir / "model.tmdl",
    ]
    payloads = []
    for path in forms:
        result = _invoke("--model", str(path), "--json")
        assert result.exit_code == 0, result.output
        payload = json.loads(result.stdout)
        assert set(payload) == ENVELOPE_KEYS
        assert payload["schema_version"] == 1
        assert payload["command"] == "model inspect"
        assert payload["ok"] is True
        assert payload["error"] is None
        assert payload["data"]["model"]["name"] == "Sales"
        payloads.append(payload)
    assert payloads[0]["data"] == payloads[1]["data"] == payloads[2]["data"]
    assert payloads[0]["warnings"] == payloads[1]["warnings"] == payloads[2]["warnings"]


def test_inspect_json_summary_exposes_documented_model_facts(model_copy: Path) -> None:
    result = _invoke("--model", str(model_copy), "--json")
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    data = payload["data"]

    assert data["model"]["name"] == "Sales"
    assert data["model"]["culture"] == "en-US"
    assert data["model"]["description"] == "Sales semantic model used by pbikit tests."
    assert data["model"]["documents"] == [
        "model.tmdl",
        "relationships.tmdl",
        "functions.tmdl",
        "tables/Sales.tmdl",
        "tables/Product.tmdl",
        "tables/Date.tmdl",
        "tables/Time Intelligence.tmdl",
        "cultures/en-US.tmdl",
        "roles/StoreRole.tmdl",
        "perspectives/SalesPerspective.tmdl",
    ]
    assert data["counts"] == {
        "tables": 4,
        "columns": 12,
        "measures": 4,
        "relationships": 2,
        "read_only_objects": 8,
        "documents": 10,
    }
    tables = {table["name"]: table for table in data["tables"]}
    assert set(tables) == {"Sales", "Product", "Date", "Time Intelligence"}
    assert tables["Sales"]["description"] == "Fact table for sales transactions."
    assert tables["Sales"]["column_count"] == 5
    assert tables["Sales"]["measure_count"] == 3
    assert tables["Sales"]["document"] == "tables/Sales.tmdl"
    assert "columns" not in tables["Sales"]
    assert "measures" not in tables["Sales"]

    relationships = data["relationships"]
    assert len(relationships) == 2
    first = relationships[0]
    assert first["from_table"] == "Sales"
    assert first["from_column"] == "ProductKey"
    assert first["to_table"] == "Product"
    assert first["to_column"] == "ProductKey"
    assert first["is_active"] is True
    assert first["cross_filtering_behavior"] == "oneDirection"
    assert first["from_cardinality"] == "many"
    assert first["to_cardinality"] == "one"
    assert first["document"] == "relationships.tmdl"
    second = relationships[1]
    assert second["from_column"] == "OrderDate"
    assert second["is_active"] is False
    assert second["description"] == "Relationship description."

    read_only = data["read_only_objects"]
    assert {item["kind"] for item in read_only} == {
        "partition",
        "hierarchy",
        "level",
        "culture",
        "role",
        "perspective",
    }
    hierarchy = next(item for item in read_only if item["kind"] == "hierarchy")
    assert hierarchy["name"] == "Date Hierarchy"
    assert hierarchy["parent_kind"] == "table"
    assert hierarchy["parent_name"] == "Date"
    assert hierarchy["document"] == "tables/Date.tmdl"
    level = next(item for item in read_only if item["kind"] == "level")
    assert level["parent_kind"] == "hierarchy"
    assert level["parent_name"] == "Date Hierarchy"

    assert data["diagnostics"]
    assert all(item["id"] == "tmdl.unknown-property" for item in data["diagnostics"])
    assert data["diagnostics"][0]["location"]["file"] == "tables/Sales.tmdl"
    assert payload["warnings"] == data["diagnostics"]
    assert set(data["diagnostics"][0]) == DIAGNOSTIC_KEYS


def test_inspect_json_summary_includes_calculation_group_table(model_copy: Path) -> None:
    result = _invoke("--model", str(model_copy), "--json")
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    tables = {table["name"]: table for table in payload["data"]["tables"]}

    time_intelligence = tables["Time Intelligence"]
    assert time_intelligence["description"] == "Time intelligence calculation group."
    assert time_intelligence["column_count"] == 1
    assert time_intelligence["measure_count"] == 0
    assert time_intelligence["document"] == "tables/Time Intelligence.tmdl"


def test_inspect_json_details_exposes_columns_measures_and_properties(
    model_copy: Path,
) -> None:
    result = _invoke("--model", str(model_copy), "--json", "--details")

    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)["data"]
    tables = {table["name"]: table for table in data["tables"]}
    sales = tables["Sales"]
    assert sales["properties"] == {
        "lineageTag": "11111111-aaaa-4aaa-8aaa-111111111111",
        "futureCompatibilityFlag": "true",
    }
    columns = {column["name"]: column for column in sales["columns"]}
    assert set(columns) == {"SalesKey", "ProductKey", "OrderDate", "Quantity", "NetPrice"}
    assert columns["SalesKey"]["data_type"] == "int64"
    assert columns["SalesKey"]["is_hidden"] is True
    assert columns["OrderDate"]["format_string"] == "yyyy-mm-dd"
    assert columns["Quantity"]["summarize_by"] == "sum"
    assert columns["SalesKey"]["is_calculated"] is False
    product = tables["Product"]
    product_columns = {column["name"]: column for column in product["columns"]}
    calculated = product_columns["Name Upper"]
    assert calculated["is_calculated"] is True
    assert calculated["expression"] == "UPPER(Product[Name])"
    assert product_columns["Name"]["source_column"] == "Product.ProductName"

    measures = {measure["name"]: measure for measure in sales["measures"]}
    assert measures["Total Sales"]["expression"] == "SUM(Sales[Quantity] * Sales[NetPrice])"
    assert measures["Total Sales"]["format_string"] == "#,0.00"
    assert measures["Total Sales"]["display_folder"] == " Revenue"
    assert measures["Total Sales"]["description"] == "Total sales revenue."
    assert measures["Revenue YTD"]["expression"] == ("TOTALYTD(\n\t[Total Sales],\n\tDate[Date]\n)")
    assert measures["Fenced Ratio"]["expression"].startswith(
        "-- comment inside fenced expression\nDIVIDE("
    )
    assert data["model"]["properties"]["culture"] == "en-US"
    assert data["model"]["properties"]["discourageImplicitMeasures"] == "true"
    role = next(item for item in data["read_only_objects"] if item["kind"] == "role")
    assert role["properties"]["modelPermission"] == "read"
    assert role["name"] == "StoreRole"
    assert role["document"] == "roles/StoreRole.tmdl"


def test_inspect_full_alias_matches_details_output(model_copy: Path) -> None:
    details = _invoke("--model", str(model_copy), "--json", "--details")
    full = _invoke("--model", str(model_copy), "--json", "--full")
    assert details.exit_code == 0
    assert full.exit_code == 0
    assert json.loads(full.stdout) == json.loads(details.stdout)


def test_inspect_json_never_emits_absolute_paths(model_copy: Path) -> None:
    result = _invoke("--model", str(model_copy), "--json")

    assert result.exit_code == 0
    assert str(model_copy) not in result.stdout
    assert str(FIXTURES) not in result.stdout
    payload = json.loads(result.stdout)
    for location in [
        *(warning["location"] for warning in payload["warnings"]),
        *(
            diagnostic["location"]
            for diagnostic in payload["data"]["diagnostics"]
            if diagnostic["location"] is not None
        ),
    ]:
        file_value = location["file"]
        assert not file_value.startswith("/")
        assert "\\" not in file_value
        assert ":" not in file_value
        assert Path(file_value).as_posix() == file_value


def test_inspect_human_summary_renders_rich_tables_and_warnings_on_stderr(
    model_copy: Path,
) -> None:
    result = _invoke("--model", str(model_copy))

    assert result.exit_code == 0, result.output
    assert "Model: Sales" in result.stdout
    assert "Culture: en-US" in result.stdout
    assert "Documents: 10" in result.stdout
    assert "Tables" in result.stdout
    assert "Relationships" in result.stdout
    assert "Read-only objects" in result.stdout
    assert "Sales" in result.stdout
    assert "Product" in result.stdout
    assert "Date" in result.stdout
    assert "Time Intelligence" in result.stdout
    assert "oneDirection" in result.stdout
    assert "Data type" not in result.stdout
    assert "\x1b[" not in result.stdout
    assert "warning[tmdl.unknown-property]" in result.stderr
    assert "at tables/Sales.tmdl:59:" in result.stderr
    assert "warning[tmdl.unknown-property]" not in result.stdout


def test_inspect_human_details_renders_columns_and_measures_tables(model_copy: Path) -> None:
    result = _invoke("--model", str(model_copy), "--details")

    assert result.exit_code == 0, result.output
    assert "Columns" in result.stdout
    assert "Measures" in result.stdout
    assert "Data type" in result.stdout
    assert "Form" in result.stdout
    assert "calculated" in result.stdout
    assert "Name Upper" in result.stdout
    assert "Total Sales" in result.stdout
    assert "SUM(Sales[Quantity] * Sales[NetPrice])" in result.stdout
    assert "Revenue YTD" in result.stdout
    assert "Read-only objects" in result.stdout
    assert "warning[tmdl.unknown-property]" in result.stderr


def test_cwd_discovery_finds_model_below_cwd_and_prunes_ignored_directories(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = tmp_path / "project"
    model = _write_simple_model(project / "Sales.SemanticModel")
    assert model.is_dir()
    for pruned in (
        project / ".hidden" / "Other.SemanticModel",
        project / "node_modules" / "Other.SemanticModel",
        project / "TMDLScripts" / "Other.SemanticModel",
        project / ".pbi" / "Other.SemanticModel",
    ):
        _write_simple_model(pruned)
    monkeypatch.chdir(project)

    result = CliRunner().invoke(cli, ("model", "inspect", "--json"))

    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["data"]["model"]["name"] == "Simple"
    assert payload["data"]["tables"][0]["name"] == "T"


@pytest.mark.parametrize("cwd_kind", ["definition", "semantic-model"])
def test_cwd_discovery_checks_cwd_itself(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    cwd_kind: str,
) -> None:
    model = _write_simple_model(tmp_path / "Model.SemanticModel")
    cwd = model / "definition" if cwd_kind == "definition" else model
    monkeypatch.chdir(cwd)

    result = CliRunner().invoke(cli, ("model", "inspect", "--json"))

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["model"]["name"] == "Simple"


def test_cwd_discovery_never_searches_above_cwd(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _write_simple_model(tmp_path / "Outer.SemanticModel")
    nested = tmp_path / "nested"
    nested.mkdir()
    monkeypatch.chdir(nested)

    result = CliRunner().invoke(cli, ("model", "inspect", "--json"))

    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "model.not-found"
    assert "--model" in payload["error"]["hint"]


def test_cwd_discovery_zero_candidates_reports_not_found(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli, ("model", "inspect", "--json"))
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert set(payload) == ENVELOPE_KEYS
    assert payload["ok"] is False
    assert payload["data"] is None
    assert set(payload["error"]) == ERROR_KEYS
    assert payload["error"]["code"] == "model.not-found"
    assert "--model" in payload["error"]["hint"]


def test_cwd_discovery_multiple_candidates_reports_ambiguous(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _write_simple_model(tmp_path / "First.SemanticModel", "First")
    _write_simple_model(tmp_path / "Second.SemanticModel", "Second")
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli, ("model", "inspect", "--json"))
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "model.ambiguous-location"
    assert "--model" in payload["error"]["hint"]


def _write_other_file(tmp: Path) -> Path:
    path = tmp / "other.tmdl"
    path.write_bytes(b"table T\n")
    return path


def _empty_dir(tmp: Path) -> Path:
    path = tmp / "not-a-model"
    path.mkdir()
    return path


@pytest.mark.parametrize(
    "make_path",
    [
        lambda tmp: tmp / "does-not-exist",
        _write_other_file,
        _empty_dir,
    ],
    ids=["missing-path", "wrong-file", "wrong-dir"],
)
def test_invalid_model_locations_report_invalid_location(
    tmp_path: Path,
    make_path: Callable[[Path], Path],
) -> None:
    path = make_path(tmp_path)
    result = _invoke("--model", str(path), "--json")
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "model.invalid-location"
    assert "--model" in payload["error"]["hint"]
    assert str(tmp_path) not in result.stdout


@pytest.mark.parametrize("case", ["semantic-model-without-definition", "definition-folder"])
def test_missing_model_definition_reports_missing_definition(
    tmp_path: Path,
    case: str,
) -> None:
    if case == "semantic-model-without-definition":
        path = tmp_path / "Empty.SemanticModel"
        path.mkdir()
        (path / "definition").mkdir()
    else:
        path = tmp_path / "definition"
        path.mkdir()
    result = _invoke("--model", str(path), "--json")
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "model.missing-definition"
    assert "--model" in payload["error"]["hint"]


@pytest.mark.parametrize(
    ("snippet", "expected_id"),
    [
        ("malformed_unclosed_quote.tmdl", "tmdl.syntax.unclosed-quote"),
        ("malformed_unclosed_fence.tmdl", "tmdl.syntax.unclosed-fence"),
        ("malformed_unclosed_expression.tmdl", "tmdl.syntax.unclosed-expression"),
        ("malformed_mixed_indentation.tmdl", "tmdl.syntax.mixed-indentation"),
        ("malformed_bad_indent.tmdl", "tmdl.syntax.bad-indent"),
        ("malformed_unclosed_text_value.tmdl", "tmdl.syntax.unclosed-quote"),
    ],
)
def test_inspect_fails_closed_on_hard_syntax_diagnostics(
    tmp_path: Path,
    snippet: str,
    expected_id: str,
) -> None:
    model = _write_simple_model(tmp_path / "Bad.SemanticModel")
    definition = model / "definition"
    (definition / "tables" / "Bad.tmdl").write_bytes((SNIPPETS_DIR / snippet).read_bytes())
    result = _invoke("--model", str(model), "--json")
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert payload["data"] is None
    assert payload["error"]["code"] == "validation.failed"
    assert payload["warnings"]
    assert all(item["severity"] == "warning" for item in payload["warnings"])
    diagnostics = payload["error"]["diagnostics"]
    assert diagnostics
    assert all(set(item) == DIAGNOSTIC_KEYS for item in diagnostics)
    matching = [item for item in diagnostics if item["id"] == expected_id]
    assert len(matching) == 1
    assert matching[0]["severity"] == "error"
    assert matching[0]["location"]["file"] == "tables/Bad.tmdl"
    assert matching[0]["location"]["start"]["line"] >= 1
    assert matching[0]["hint"]
    assert str(tmp_path) not in result.stdout

    human = _invoke("--model", str(model))
    assert human.exit_code == 1
    assert human.stdout == ""
    assert human.stderr.startswith("error[validation.failed]:")
    assert f"error[{expected_id}]:" in human.stderr


def test_inspect_fails_closed_on_unsupported_encoding(tmp_path: Path) -> None:
    model = _write_simple_model(tmp_path / "Encoding.SemanticModel")
    bad_file = model / "definition" / "tables" / "Bad.tmdl"
    bad_file.write_bytes(b"\xff\xfe" + "table Bad\n".encode("utf-16-le"))
    result = _invoke("--model", str(model), "--json")
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    diagnostics = payload["error"]["diagnostics"]
    assert [item["id"] for item in diagnostics] == ["tmdl.encoding.unsupported"]
    assert diagnostics[0]["location"]["file"] == "tables/Bad.tmdl"


def test_inspect_utf8_bom_is_accepted(tmp_path: Path) -> None:
    model = _write_simple_model(tmp_path / "Bom.SemanticModel")
    model_file = model / "definition" / "model.tmdl"
    model_file.write_bytes(b"\xef\xbb\xbf" + model_file.read_bytes())
    result = _invoke("--model", str(model), "--json")
    assert result.exit_code == 0, result.output


def test_tmdl_scripts_are_excluded_from_inspection(tmp_path: Path) -> None:
    model = _write_simple_model(tmp_path / "Scripts.SemanticModel")
    scripts = model / "definition" / "TMDLScripts"
    scripts.mkdir()
    (scripts / "createOrReplace.tmdl").write_bytes(b"not valid \xff\xfe")
    result = _invoke("--model", str(model), "--json")
    assert result.exit_code == 0, result.output
    documents = json.loads(result.stdout)["data"]["model"]["documents"]
    assert documents == ["model.tmdl", "tables/T.tmdl"]
    assert Path("TMDLScripts", "createOrReplace.tmdl").as_posix() not in documents


def test_unsafe_document_filename_fails_closed_with_diagnostic(tmp_path: Path) -> None:
    model = _write_simple_model(tmp_path / "Unsafe.SemanticModel")
    tables = model / "definition" / "tables"
    (tables / "T.tmdl").rename(tables / "t.tmdl")
    collision = tables / "t.tmdl"
    second = tables / "T.tmdl"
    if second.exists():
        pytest.skip("case-insensitive filesystem")
    second.write_bytes(b"table T2\n")
    result = _invoke("--model", str(model), "--json")
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "validation.failed"
    assert any(item["id"] == "model.unsafe-filename" for item in payload["error"]["diagnostics"])
    assert str(tmp_path) not in result.stdout
    assert collision.exists()


def test_partial_table_declarations_merge_across_documents(tmp_path: Path) -> None:
    model_dir = tmp_path / "Partial.SemanticModel"
    definition = model_dir / "definition"
    (definition / "tables").mkdir(parents=True)
    (definition / "model.tmdl").write_bytes(b"model Partial\n\tculture: en-US\n\nref table T\n")
    (definition / "tables" / "A.tmdl").write_bytes(b"table T\n\tcolumn A\n\t\tdataType: string\n")
    (definition / "tables" / "B.tmdl").write_bytes(
        b"/// Second partial declaration.\ntable T\n\tisHidden\n\tmeasure M = 1\n"
    )
    result = _invoke("--model", str(model_dir), "--json")
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)["data"]
    table = data["tables"][0]
    assert table["name"] == "T"
    assert table["is_hidden"] is True
    assert table["description"] == "Second partial declaration."
    assert table["column_count"] == 1
    assert table["measure_count"] == 1


def test_inspect_reports_unreadable_tmdl_document_as_io_read_failed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = _write_simple_model(tmp_path / "Unreadable.SemanticModel")
    table_file = model / "definition" / "tables" / "T.tmdl"
    original_read_bytes = Path.read_bytes

    def deny_read(self: Path) -> bytes:
        if self == table_file:
            msg = "permission denied"
            raise PermissionError(msg)
        return original_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", deny_read)

    result = _invoke("--model", str(model), "--json")

    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert payload["command"] == "model inspect"
    error = payload["error"]
    assert error["code"] == "io.read-failed"
    assert error["message"] == "Failed to read a TMDL document."
    assert error["hint"] == "Check file permissions and that the file exists."
    assert error["details"] == {"document": "tables/T.tmdl"}


def test_cwd_discovery_skips_unreadable_directories(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = tmp_path / "project"
    _write_simple_model(project / "Sales.SemanticModel")
    unreadable = project / "unreadable"
    unreadable.mkdir()
    original_iterdir = Path.iterdir

    def deny_iterdir(self: Path) -> Iterator[Path]:
        if self == unreadable:
            msg = "permission denied"
            raise PermissionError(msg)
        return original_iterdir(self)

    monkeypatch.setattr(Path, "iterdir", deny_iterdir)
    monkeypatch.chdir(project)

    result = CliRunner().invoke(cli, ("model", "inspect", "--json"))

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["model"]["name"] == "Simple"
