"""End-to-end ``model validate`` outcomes, ordering, and suppression."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from pbikit.cli import cli

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
VALIDATION_DIR = FIXTURES / "snippets" / "tmdl" / "validation"
SNIPPETS_DIR = FIXTURES / "snippets" / "tmdl"
SALES_MODEL_DIR = FIXTURES / "models" / "sales" / "Sales.SemanticModel"
ENVELOPE_KEYS = {"schema_version", "command", "ok", "data", "warnings", "error"}
ERROR_KEYS = {"code", "message", "hint", "details", "location", "diagnostics"}
DIAGNOSTIC_KEYS = {"id", "severity", "message", "hint", "details", "location"}
LOCATION_KEYS = {"file", "start", "end"}
POSITION_KEYS = {"line", "column", "offset"}

HARD_ERROR_CASES = (
    ("ambiguous_relationship_file", "model.ambiguous-relationship-file"),
    ("column_missing_sort_target", "column.missing-sort-target"),
    ("duplicate_child", "model.duplicate-child"),
    ("duplicate_declaration", "model.duplicate-declaration"),
    ("duplicate_property", "tmdl.duplicate-property"),
    ("duplicate_property_partial", "tmdl.duplicate-property"),
    ("duplicate_ref", "model.duplicate-ref"),
    ("measure_missing_table", "measure.missing-table"),
    ("missing_ref_target", "model.missing-ref-target"),
    ("relationship_duplicate", "relationship.duplicate"),
    ("relationship_missing_endpoint", "relationship.missing-endpoint"),
    ("unsafe_filename", "model.unsafe-filename"),
)


def _copy_case(tmp_path: Path, case: str) -> Path:
    target = tmp_path / f"{case}.SemanticModel"
    shutil.copytree(VALIDATION_DIR / case, target)
    return target


def _invoke(*args: str) -> Result:
    return CliRunner().invoke(cli, ("model", "validate", *args))


def test_clean_model_validates_cleanly_and_exits_zero(tmp_path: Path) -> None:
    model = _copy_case(tmp_path, "clean")
    result = _invoke("--model", str(model), "--json")
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert set(payload) == ENVELOPE_KEYS
    assert payload["schema_version"] == 1
    assert payload["command"] == "model validate"
    assert payload["ok"] is True
    assert payload["data"] == {"valid": True, "error_count": 0, "warning_count": 0}
    assert payload["warnings"] == []
    assert payload["error"] is None
    assert str(tmp_path) not in result.stdout


def test_warnings_only_model_validates_and_exits_zero(tmp_path: Path) -> None:
    model = _copy_case(tmp_path, "warnings_only")
    result = _invoke("--model", str(model), "--json")
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["data"] == {"valid": True, "error_count": 0, "warning_count": 4}
    assert payload["error"] is None
    warnings = payload["warnings"]
    assert [item["id"] for item in warnings] == [
        "model.dangling-ref",
        "measure.empty-expression",
        "model.orphan-file",
        "table.no-columns",
    ]
    assert all(item["severity"] == "warning" for item in warnings)
    assert all(set(item) == DIAGNOSTIC_KEYS for item in warnings)
    assert warnings[0]["location"]["file"] == "model.tmdl"
    assert warnings[1]["location"]["file"] == "tables/T.tmdl"
    assert warnings[2]["location"]["file"] == "tables/Orphan.tmdl"
    assert warnings[3]["location"]["file"] == "tables/Orphan.tmdl"
    assert str(tmp_path) not in result.stdout


def test_warnings_only_human_output_keeps_results_on_stdout_and_warnings_on_stderr(
    tmp_path: Path,
) -> None:
    model = _copy_case(tmp_path, "warnings_only")
    result = _invoke("--model", str(model))
    assert result.exit_code == 0, result.output
    assert result.stdout.strip() == "Validation passed: 0 errors, 4 warnings."
    assert "\x1b[" not in result.stdout
    assert "warning[model.dangling-ref]:" in result.stderr
    assert "warning[measure.empty-expression]:" in result.stderr
    assert "warning[model.orphan-file]:" in result.stderr
    assert "warning[table.no-columns]:" in result.stderr
    assert "warning[" not in result.stdout


def test_hard_errors_exit_one_with_validation_failed_and_full_diagnostics(
    tmp_path: Path,
) -> None:
    model = _copy_case(tmp_path, "multiple_errors")
    result = _invoke("--model", str(model), "--json")
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert set(payload) == ENVELOPE_KEYS
    assert payload["ok"] is False
    assert payload["data"] is None
    assert payload["warnings"] == []
    error = payload["error"]
    assert set(error) == ERROR_KEYS
    assert error["code"] == "validation.failed"
    assert error["message"] == "Validation failed with 2 errors."
    assert error["hint"] == "Fix the errors and run 'pbikit model validate' again."
    assert error["location"] is None
    assert error["details"] is None
    diagnostics = error["diagnostics"]
    assert [item["id"] for item in diagnostics] == [
        "model.duplicate-ref",
        "tmdl.duplicate-property",
    ]
    assert [item["location"]["file"] for item in diagnostics] == [
        "model.tmdl",
        "tables/T.tmdl",
    ]
    for item in diagnostics:
        assert set(item) == DIAGNOSTIC_KEYS
        assert item["severity"] == "error"
        assert item["hint"]
        location = item["location"]
        assert set(location) == LOCATION_KEYS
        assert set(location["start"]) == POSITION_KEYS
        assert set(location["end"]) == POSITION_KEYS
    assert str(tmp_path) not in result.stdout


def test_single_hard_error_uses_singular_summary(tmp_path: Path) -> None:
    model = _copy_case(tmp_path, "duplicate_property")
    result = _invoke("--model", str(model), "--json")
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["message"] == "Validation failed with 1 error."
    diagnostics = payload["error"]["diagnostics"]
    assert [item["id"] for item in diagnostics] == ["tmdl.duplicate-property"]
    details = diagnostics[0]["details"]
    assert details["first_file"] == "tables/T.tmdl"
    assert details["first_start_line"] == 4
    assert details["first_start_column"] == 3
    assert diagnostics[0]["location"]["file"] == "tables/T.tmdl"
    assert diagnostics[0]["location"]["start"]["line"] == 5


def test_hard_error_human_output_lists_nested_diagnostics_on_stderr(tmp_path: Path) -> None:
    model = _copy_case(tmp_path, "multiple_errors")
    result = _invoke("--model", str(model))
    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr.startswith("error[validation.failed]: Validation failed with 2 errors.")
    assert "error[model.duplicate-ref]:" in result.stderr
    assert "error[tmdl.duplicate-property]:" in result.stderr
    assert "at model.tmdl:4:1" in result.stderr
    assert "at tables/T.tmdl:5:3" in result.stderr


@pytest.mark.parametrize(
    ("case", "expected_id"), HARD_ERROR_CASES, ids=[c[0] for c in HARD_ERROR_CASES]
)
def test_every_hard_error_fixture_exits_one_under_validation_failed(
    tmp_path: Path,
    case: str,
    expected_id: str,
) -> None:
    model = _copy_case(tmp_path, case)
    result = _invoke("--model", str(model), "--json")
    assert result.exit_code == 1, result.output
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert payload["data"] is None
    assert payload["error"]["code"] == "validation.failed"
    ids = [item["id"] for item in payload["error"]["diagnostics"]]
    assert expected_id in ids
    assert all(item["severity"] == "error" for item in payload["error"]["diagnostics"])


def test_syntax_errors_suppress_semantic_checks_in_the_affected_scope(tmp_path: Path) -> None:
    model = tmp_path / "Scope.SemanticModel"
    definition = model / "definition"
    tables = definition / "tables"
    tables.mkdir(parents=True)
    (definition / "model.tmdl").write_text(
        "model Scope\n\nref table T\nref table Bad\n",
        encoding="utf-8",
        newline="\n",
    )
    shutil.copytree(VALIDATION_DIR / "duplicate_property" / "tables", tables, dirs_exist_ok=True)
    (tables / "Bad.tmdl").write_bytes((SNIPPETS_DIR / "malformed_unclosed_quote.tmdl").read_bytes())
    result = _invoke("--model", str(model), "--json")
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    error = payload["error"]
    assert error["code"] == "validation.failed"
    assert [item["id"] for item in error["diagnostics"]] == [
        "tmdl.duplicate-property",
        "tmdl.syntax.unclosed-quote",
    ]
    assert all(item["severity"] == "error" for item in error["diagnostics"])
    assert all(item["severity"] == "warning" for item in payload["warnings"])
    assert "model.dangling-ref" not in {item["id"] for item in payload["warnings"]}
    assert "tmdl.document-comment" in {item["id"] for item in payload["warnings"]}


def test_realistic_sales_model_validates_without_hard_errors(tmp_path: Path) -> None:
    model = tmp_path / SALES_MODEL_DIR.name
    shutil.copytree(SALES_MODEL_DIR, model)
    result = _invoke("--model", str(model), "--json")
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["data"] == {"valid": True, "error_count": 0, "warning_count": 1}
    assert [item["id"] for item in payload["warnings"]] == ["tmdl.unknown-property"]
    assert str(tmp_path) not in result.stdout


SYNTAX_CASES = (
    ("malformed_unclosed_quote.tmdl", "tmdl.syntax.unclosed-quote"),
    ("malformed_unclosed_fence.tmdl", "tmdl.syntax.unclosed-fence"),
    ("malformed_unclosed_expression.tmdl", "tmdl.syntax.unclosed-expression"),
    ("malformed_mixed_indentation.tmdl", "tmdl.syntax.mixed-indentation"),
    ("malformed_bad_indent.tmdl", "tmdl.syntax.bad-indent"),
    ("malformed_unclosed_text_value.tmdl", "tmdl.syntax.unclosed-quote"),
    ("malformed_unsupported_encoding.tmdl", "tmdl.encoding.unsupported"),
)


@pytest.mark.parametrize(
    ("snippet", "expected_id"),
    SYNTAX_CASES,
    ids=[case[0] for case in SYNTAX_CASES],
)
def test_every_hard_syntax_and_encoding_fixture_exits_one(
    tmp_path: Path,
    snippet: str,
    expected_id: str,
) -> None:
    model = tmp_path / "Syntax.SemanticModel"
    tables = model / "definition" / "tables"
    tables.mkdir(parents=True)
    (model / "definition" / "model.tmdl").write_text(
        "model Syntax\n", encoding="utf-8", newline="\n"
    )
    (tables / "Bad.tmdl").write_bytes((SNIPPETS_DIR / snippet).read_bytes())
    result = _invoke("--model", str(model), "--json")
    assert result.exit_code == 1, result.output
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "validation.failed"
    diagnostics = payload["error"]["diagnostics"]
    assert [item["id"] for item in diagnostics] == [expected_id]
    assert diagnostics[0]["severity"] == "error"
    assert diagnostics[0]["location"]["file"] == "tables/Bad.tmdl"
