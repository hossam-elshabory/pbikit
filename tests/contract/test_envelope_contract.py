"""Golden contract tests for the schema_version 1 JSON boundary models."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from pbikit.cli.render import envelope_failure, envelope_success
from pbikit.contract import (
    Diagnostic,
    Envelope,
    Error,
    FileChangeSummary,
    Location,
    Plan,
    PlannedChange,
    PlanTarget,
    Position,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "golden"

LOCATION = Location(
    file="tables/Sales.tmdl",
    start=Position(line=12, column=3, offset=184),
    end=Position(line=12, column=22, offset=203),
)

WARNING = Diagnostic(
    id="measure.empty-expression",
    severity="warning",
    message="Measure 'Margin' has an empty expression.",
    hint="Add a DAX expression to the measure.",
    location=LOCATION,
)

ERROR_DIAGNOSTIC = Diagnostic(
    id="measure.missing-table",
    severity="error",
    message="Measure 'Orphan' references missing table 'Gone'.",
    hint="Move the measure under an existing table.",
    details={"table": "Gone"},
    location=Location(
        file="tables/Orphan.tmdl",
        start=Position(line=4, column=1, offset=45),
        end=Position(line=4, column=18, offset=62),
    ),
)


def _golden(name: str) -> dict[str, object]:
    parsed = json.loads((GOLDEN_DIR / name).read_text(encoding="utf-8"))
    assert isinstance(parsed, dict)
    result: dict[str, object] = {}
    for key, value in parsed.items():
        assert isinstance(key, str)
        result[key] = value
    return result


def test_success_envelope_matches_golden() -> None:
    envelope = envelope_success(
        "measure list",
        {
            "table": "Sales",
            "measures": [{"name": "Total Sales", "expression": "SUM(Sales[Amount])"}],
        },
    )

    assert envelope.model_dump(mode="json") == _golden("envelope_success.json")
    assert list(envelope.model_dump(mode="json")) == [
        "schema_version",
        "command",
        "ok",
        "data",
        "warnings",
        "error",
    ]


def test_dry_run_envelope_with_plan_matches_golden() -> None:
    plan = Plan(
        changes=[
            PlannedChange(
                operation="add measure 'Total Sales' to table 'Sales'",
                target=PlanTarget(kind="measure", name="Total Sales", table="Sales"),
                files=[
                    FileChangeSummary(
                        path="tables/Sales.tmdl",
                        summary="Insert measure 'Total Sales'",
                    )
                ],
                before="1 measure in tables/Sales.tmdl",
                after="2 measures in tables/Sales.tmdl",
            )
        ]
    )
    envelope = envelope_success(
        "measure add",
        {"plan": plan, "applied": False, "changed_files": []},
    )

    assert envelope.model_dump(mode="json") == _golden("envelope_dry_run.json")


def test_validation_failure_envelope_matches_golden() -> None:
    error = Error(
        code="validation.failed",
        message="Validation failed with 1 error.",
        hint="Fix the errors and run 'pbikit model validate' again.",
        diagnostics=[ERROR_DIAGNOSTIC],
    )
    envelope = envelope_failure("model validate", error, warnings=[WARNING])

    assert envelope.model_dump(mode="json") == _golden("envelope_validation_failure.json")


def test_direct_error_keeps_six_complete_keys_with_null_diagnostics() -> None:
    error = Error(
        code="cli.usage.unknown-command",
        message="No such command 'nope'.",
        hint="Run 'pbikit --help' to see available commands.",
    )
    envelope = envelope_failure(None, error)

    assert envelope.model_dump(mode="json") == _golden("envelope_usage_error.json")
    assert list(envelope.model_dump(mode="json")["error"]) == [
        "code",
        "message",
        "hint",
        "details",
        "location",
        "diagnostics",
    ]


def test_internal_error_envelope_matches_golden() -> None:
    error = Error(
        code="internal.unexpected-error",
        message="An unexpected internal error occurred.",
        hint="Re-run with --log-level debug to inspect stderr logs.",
    )
    envelope = envelope_failure("measure add", error)

    assert envelope.model_dump(mode="json") == _golden("envelope_internal_error.json")


def test_always_present_envelope_keys_are_schema_version_1() -> None:
    assert list(GOLDEN_DIR.glob("*.json"))
    for path in sorted(GOLDEN_DIR.glob("*.json")):
        data = _golden(path.name)
        assert set(data) == {
            "schema_version",
            "command",
            "ok",
            "data",
            "warnings",
            "error",
        }
        assert data["schema_version"] == 1


def test_diagnostic_and_location_shapes_are_complete() -> None:
    dumped = WARNING.model_dump(mode="json")
    assert list(dumped) == [
        "id",
        "severity",
        "message",
        "hint",
        "details",
        "location",
    ]
    assert dumped["details"] is None
    assert dumped["location"] == {
        "file": "tables/Sales.tmdl",
        "start": {"line": 12, "column": 3, "offset": 184},
        "end": {"line": 12, "column": 22, "offset": 203},
    }

    minimal = Diagnostic(
        id="table.no-columns",
        severity="warning",
        message="Table 'Empty' has no columns.",
    )
    assert minimal.model_dump(mode="json") == {
        "id": "table.no-columns",
        "severity": "warning",
        "message": "Table 'Empty' has no columns.",
        "hint": None,
        "details": None,
        "location": None,
    }


def test_unknown_codes_and_rule_ids_are_rejected() -> None:
    with pytest.raises(ValidationError):
        Error(code="not.a-code", message="x")
    with pytest.raises(ValidationError):
        Diagnostic(id="not.a-rule", severity="warning", message="x")


def test_absolute_location_paths_are_rejected() -> None:
    with pytest.raises(ValidationError):
        Location(
            file="/abs/model/tables/Sales.tmdl",
            start=Position(line=1, column=1, offset=0),
            end=Position(line=1, column=2, offset=1),
        )
    with pytest.raises(ValidationError):
        Location(
            file="C:\\model\\tables\\Sales.tmdl",
            start=Position(line=1, column=1, offset=0),
            end=Position(line=1, column=2, offset=1),
        )


def test_envelope_invariants_are_enforced() -> None:
    with pytest.raises(ValidationError):
        Envelope(
            command="measure list",
            ok=True,
            data={},
            error=Error(code="model.not-found", message="x"),
        )
    with pytest.raises(ValidationError):
        Envelope(command="measure list", ok=False, data={}, error=None)
    with pytest.raises(ValidationError):
        Envelope(
            command="measure list",
            ok=True,
            data={},
            warnings=[ERROR_DIAGNOSTIC],
        )
    with pytest.raises(ValidationError):
        Envelope.model_validate(
            {"schema_version": 2, "command": "measure list", "ok": True, "data": {}}
        )


def _json_fences(markdown: str) -> list[str]:
    blocks: list[str] = []
    lines = markdown.splitlines()
    index = 0
    while index < len(lines):
        stripped = lines[index].strip()
        if stripped.startswith(("```", "~~~")):
            fence = stripped[:3]
            info = stripped[3:].strip().lower()
            index += 1
            body: list[str] = []
            while index < len(lines) and not lines[index].strip().startswith(fence):
                body.append(lines[index])
                index += 1
            if info == "json":
                blocks.append("\n".join(body))
        index += 1
    return blocks


def test_readme_envelope_example_validates_against_the_contract_model() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    envelopes: list[dict[str, object]] = []
    for block in _json_fences(readme):
        parsed = json.loads(block)
        if isinstance(parsed, dict) and {"command", "ok", "error"} <= set(parsed):
            envelopes.append(parsed)

    assert envelopes, "README must show a JSON envelope example"
    for parsed in envelopes:
        envelope = Envelope.model_validate(parsed)
        dumped = envelope.model_dump(mode="json")
        assert dumped["schema_version"] == 1
        assert list(dumped) == [
            "schema_version",
            "command",
            "ok",
            "data",
            "warnings",
            "error",
        ]


def test_empty_plan_serializes_with_no_changes() -> None:
    assert Plan().model_dump(mode="json") == {"changes": [], "diagnostics": []}
