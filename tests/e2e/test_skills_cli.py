"""End-to-end behavior for the bundled skills commands."""

from __future__ import annotations

import json
import socket
from typing import TYPE_CHECKING

from click.testing import CliRunner

from pdikit.cli import cli

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

LOCKED_DESCRIPTIONS = {
    "pdikit": (
        "Author a local Power BI TMDL semantic model with the pdikit CLI: locate and inspect "
        "the model, plan edits, apply, and validate. Routes to the measure-authoring, "
        "model-editing, and model-validation skills and states the shared dry-run, JSON, and "
        "exit-code contract."
    ),
    "pdikit-measure-authoring": (
        "Add, update, or delete DAX measures in a pdikit semantic model: author expressions, "
        "format strings, descriptions, and display folders, then validate measure references."
    ),
    "pdikit-model-editing": (
        "Add, update, or delete tables, columns, and relationships in a pdikit semantic model, "
        "including data types, sort-by columns, cardinality, and model.tmdl ref synchronization."
    ),
    "pdikit-model-validation": (
        "Validate a pdikit semantic model, interpret TMDL and DAX diagnostics, fix hard errors "
        "and advisory warnings, and confirm a clean validation result."
    ),
}


def _write_skill(
    root: Path,
    *,
    frontmatter_name: str | None = None,
    body: str = "# Skill\n\nRead [notes](references/notes.md) when details are needed.\n",
    reference: str = "# Notes\n",
) -> Path:
    root.mkdir(parents=True)
    name = frontmatter_name if frontmatter_name is not None else root.name
    (root / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: Valid skill description.\nlicense: MIT\n---\n{body}",
        encoding="utf-8",
    )
    (root / "references").mkdir()
    (root / "references" / "notes.md").write_text(reference, encoding="utf-8")
    return root


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_skills_list_json_returns_four_bundled_skills_in_name_order() -> None:
    result = CliRunner().invoke(cli, ("skills", "list", "--json"))

    assert result.exit_code == 0, result.output
    assert result.stderr == ""
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["command"] == "skills list"
    skills = payload["data"]["skills"]
    assert [skill["name"] for skill in skills] == sorted(LOCKED_DESCRIPTIONS)
    assert {skill["name"]: skill["description"] for skill in skills} == LOCKED_DESCRIPTIONS
    assert all(skill["version"] == "0.1.0" for skill in skills)
    assert all(skill["min_cli_version"] == "0.1.0" for skill in skills)


def test_skills_list_human_renders_deterministic_rich_table() -> None:
    result = CliRunner().invoke(
        cli,
        (
            "skills",
            "list",
        ),
    )

    assert result.exit_code == 0, result.output
    assert result.stderr == ""
    assert "\x1b[" not in result.stdout
    positions = [result.stdout.index(name) for name in sorted(LOCKED_DESCRIPTIONS)]
    assert positions == sorted(positions)
    for description in LOCKED_DESCRIPTIONS.values():
        assert description in result.stdout
    assert "Bundled skills" in result.stdout


def test_skills_validate_bundled_json_passes() -> None:
    result = CliRunner().invoke(cli, ("skills", "validate", "--json"))

    assert result.exit_code == 0, result.output
    assert result.stderr == ""
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["command"] == "skills validate"
    assert payload["data"] == {
        "valid": True,
        "skill_count": 4,
        "skills": sorted(LOCKED_DESCRIPTIONS),
    }


def test_skills_validate_bundled_human_passes() -> None:
    result = CliRunner().invoke(
        cli,
        (
            "skills",
            "validate",
        ),
    )

    assert result.exit_code == 0, result.output
    assert result.stderr == ""
    for name in sorted(LOCKED_DESCRIPTIONS):
        assert f"Valid skill: {name}" in result.stdout
    assert "Skill validation passed: 4 skills." in result.stdout


def test_skills_validate_external_valid_path_json_and_human(tmp_path: Path) -> None:
    skill = _write_skill(tmp_path / "demo-skill")
    before = _snapshot(skill)

    json_result = CliRunner().invoke(cli, ("skills", "validate", str(skill), "--json"))
    human_result = CliRunner().invoke(cli, ("skills", "validate", str(skill)))

    assert json_result.exit_code == 0, json_result.output
    assert json_result.stderr == ""
    payload = json.loads(json_result.stdout)
    assert payload["ok"] is True
    assert payload["data"] == {
        "valid": True,
        "skill_count": 1,
        "skills": ["demo-skill"],
    }
    assert str(tmp_path) not in json_result.stdout
    assert human_result.exit_code == 0, human_result.output
    assert "Valid skill: demo-skill" in human_result.stdout
    assert "Skill validation passed: 1 skill." in human_result.stdout
    assert _snapshot(skill) == before


def test_skills_validate_invalid_external_path_json_fails_with_structured_diagnostics(
    tmp_path: Path,
) -> None:
    skill = _write_skill(
        tmp_path / "invalid-skill",
        frontmatter_name="wrong-name",
        body="See [missing](references/missing.md).\n",
    )
    before = _snapshot(skill)

    result = CliRunner().invoke(cli, ("skills", "validate", str(skill), "--json"))

    assert result.exit_code == 1
    assert result.stderr == ""
    assert str(tmp_path) not in result.stdout
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert payload["command"] == "skills validate"
    assert payload["data"] is None
    error = payload["error"]
    assert error["code"] == "skills.validation-failed"
    assert "Skill validation failed" in error["message"]
    assert error["hint"] == "Fix the reported skill issues and run 'pdikit skills validate' again."
    assert error["details"]["issue_count"] == len(error["diagnostics"])
    assert len(error["diagnostics"]) >= 2
    for diagnostic in error["diagnostics"]:
        assert diagnostic["id"] == "skills.validation-failed"
        assert diagnostic["severity"] == "error"
        assert diagnostic["hint"]
        assert set(diagnostic["details"]) == {"skill", "path", "field"}
    messages = "\n".join(diagnostic["message"] for diagnostic in error["diagnostics"])
    assert "must match directory name" in messages
    assert "does not resolve to a file" in messages
    assert _snapshot(skill) == before


def test_skills_validate_invalid_external_path_human_prints_diagnostics_to_stderr(
    tmp_path: Path,
) -> None:
    skill = _write_skill(tmp_path / "invalid-skill", frontmatter_name="wrong-name")

    result = CliRunner().invoke(cli, ("skills", "validate", str(skill)))

    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr.startswith("error[skills.validation-failed]: ")
    assert "hint: Fix the reported skill issues and run 'pdikit skills validate' again." in (
        result.stderr
    )
    assert "error[skills.validation-failed]: invalid-skill: SKILL.md (name):" in result.stderr


def test_skills_validate_multiple_paths_reports_only_invalid_skill(tmp_path: Path) -> None:
    valid = _write_skill(tmp_path / "valid-skill")
    invalid = _write_skill(tmp_path / "invalid-skill", frontmatter_name="wrong-name")

    result = CliRunner().invoke(
        cli,
        ("skills", "validate", str(valid), str(invalid), "--json"),
    )

    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    diagnostics = payload["error"]["diagnostics"]
    assert diagnostics
    assert {item["details"]["skill"] for item in diagnostics} == {"invalid-skill"}


def test_skills_validate_missing_external_path_fails_with_validation_code(
    tmp_path: Path,
) -> None:
    missing = tmp_path / "missing"

    result = CliRunner().invoke(cli, ("skills", "validate", str(missing), "--json"))

    assert result.exit_code == 1
    assert str(tmp_path) not in result.stdout
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "skills.validation-failed"
    assert payload["error"]["diagnostics"][0]["details"]["skill"] == "missing"
    assert "is not a directory" in payload["error"]["diagnostics"][0]["message"]


def test_skills_commands_are_offline_and_do_not_require_network(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    skill = _write_skill(tmp_path / "demo-skill")

    def _block_network(*_args: object, **_kwargs: object) -> None:
        message = "skills commands must not use the network"
        raise AssertionError(message)

    monkeypatch.setattr(socket, "socket", _block_network)

    list_result = CliRunner().invoke(cli, ("skills", "list", "--json"))
    validate_bundled = CliRunner().invoke(cli, ("skills", "validate", "--json"))
    validate_external = CliRunner().invoke(
        cli,
        ("skills", "validate", str(skill), "--json"),
    )

    assert list_result.exit_code == 0, list_result.output
    assert validate_bundled.exit_code == 0, validate_bundled.output
    assert validate_external.exit_code == 0, validate_external.output
