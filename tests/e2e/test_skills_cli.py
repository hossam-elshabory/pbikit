"""End-to-end behavior for the bundled skills commands."""

from __future__ import annotations

import json
import socket
import sys
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner

import pbikit
import pbikit.cli.skills as skills_cli_module
from pbikit.cli import cli
from pbikit.cli.skills import build_skills_validate_payload
from pbikit.skills import SkillIssue, SkillValidationError, SkillValidationReport

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

VERSION = pbikit.__version__


def _frontmatter(name: str, *, description: str = "Valid skill description.") -> str:
    return f"---\nname: {name}\ndescription: {description}\nlicense: MIT\n---\n"


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_skills_list_json_returns_four_bundled_skills_in_name_order(
    locked_descriptions: dict[str, str],
) -> None:
    result = CliRunner().invoke(cli, ("skills", "list", "--json"))

    assert result.exit_code == 0, result.output
    assert result.stderr == ""
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["command"] == "skills list"
    skills = payload["data"]["skills"]
    assert [skill["name"] for skill in skills] == sorted(locked_descriptions)
    assert {skill["name"]: skill["description"] for skill in skills} == locked_descriptions
    assert all(skill["version"] == VERSION for skill in skills)
    assert all(skill["min_cli_version"] == VERSION for skill in skills)


def test_skills_list_human_renders_deterministic_rich_table(
    locked_descriptions: dict[str, str],
) -> None:
    result = CliRunner().invoke(cli, ("skills", "list"))

    assert result.exit_code == 0, result.output
    assert result.stderr == ""
    assert "\x1b[" not in result.stdout
    positions = [result.stdout.index(name) for name in sorted(locked_descriptions)]
    assert positions == sorted(positions)
    for description in locked_descriptions.values():
        assert description in result.stdout
    assert "Bundled skills" in result.stdout


def test_skills_list_surfaces_bundled_listing_failure_as_validation_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clean_report = SkillValidationReport(validated=("pbikit",))
    failure = SkillValidationReport(
        issues=(
            SkillIssue(
                skill="pbikit",
                path="SKILL.md",
                message="SKILL.md could not be parsed.",
                hint="Fix the bundled skill frontmatter.",
            ),
        )
    )

    def _raise_failure() -> tuple[()]:
        raise SkillValidationError(failure)

    monkeypatch.setattr(skills_cli_module, "validate_bundled_skills", lambda: clean_report)
    monkeypatch.setattr(skills_cli_module, "list_bundled_skills", _raise_failure)

    result = CliRunner().invoke(cli, ("skills", "list", "--json"))

    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "skills.validation-failed"
    assert payload["error"]["diagnostics"][0]["details"]["skill"] == "pbikit"


def test_skills_validate_bundled_json_passes(locked_descriptions: dict[str, str]) -> None:
    result = CliRunner().invoke(cli, ("skills", "validate", "--json"))

    assert result.exit_code == 0, result.output
    assert result.stderr == ""
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["command"] == "skills validate"
    assert payload["data"] == {
        "valid": True,
        "skill_count": 4,
        "skills": sorted(locked_descriptions),
    }


def test_build_skills_validate_payload_derives_valid_from_report() -> None:
    report = SkillValidationReport(
        validated=("valid-skill",),
        issues=(SkillIssue(skill="broken-skill", path="SKILL.md", message="Broken."),),
    )

    payload = build_skills_validate_payload(report)

    assert payload == {
        "valid": False,
        "skill_count": 1,
        "skills": ["valid-skill"],
    }


def test_skills_validate_bundled_human_passes(locked_descriptions: dict[str, str]) -> None:
    result = CliRunner().invoke(cli, ("skills", "validate"))

    assert result.exit_code == 0, result.output
    assert result.stderr == ""
    for name in sorted(locked_descriptions):
        assert f"Valid skill: {name}" in result.stdout
    assert "Skill validation passed: 4 skills." in result.stdout


def test_skills_validate_external_valid_path_json(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    skill = write_skill(tmp_path / "demo-skill")

    result = CliRunner().invoke(cli, ("skills", "validate", str(skill), "--json"))

    assert result.exit_code == 0, result.output
    assert result.stderr == ""
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["data"] == {
        "valid": True,
        "skill_count": 1,
        "skills": ["demo-skill"],
    }
    assert str(tmp_path) not in result.stdout


def test_skills_validate_external_valid_path_human(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    skill = write_skill(tmp_path / "demo-skill")

    result = CliRunner().invoke(cli, ("skills", "validate", str(skill)))

    assert result.exit_code == 0, result.output
    assert "Valid skill: demo-skill" in result.stdout
    assert "Skill validation passed: 1 skill." in result.stdout
    assert str(tmp_path) not in result.stdout


def test_skills_validate_external_valid_path_does_not_modify_files(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    skill = write_skill(tmp_path / "demo-skill")
    before = _snapshot(skill)

    result = CliRunner().invoke(cli, ("skills", "validate", str(skill), "--json"))

    assert result.exit_code == 0, result.output
    assert _snapshot(skill) == before


def test_skills_validate_dot_path_external_json_passes(
    tmp_path: Path,
    write_skill: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    skill = write_skill(tmp_path / "demo-skill")
    monkeypatch.chdir(skill)

    result = CliRunner().invoke(cli, ("skills", "validate", ".", "--json"))

    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["data"]["skills"] == ["demo-skill"]
    assert str(tmp_path) not in result.stdout


def test_skills_validate_relative_external_path_human_identifies_supplied_path(
    tmp_path: Path,
    write_skill: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    write_skill(tmp_path / "nested" / "demo-skill")
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(cli, ("skills", "validate", "nested/demo-skill"))

    assert result.exit_code == 0, result.output
    assert "Valid skill: nested/demo-skill" in result.stdout
    assert str(tmp_path) not in result.stdout


def test_skills_validate_invalid_external_path_json_fails_with_structured_diagnostics(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    skill = write_skill(
        tmp_path / "invalid-skill",
        frontmatter=_frontmatter("wrong-name"),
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
    assert error["message"] == "Skill validation failed with 2 issues."
    assert error["hint"] == "Fix the reported skill issues and run 'pbikit skills validate' again."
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
    write_skill: Callable[..., Path],
) -> None:
    skill = write_skill(tmp_path / "invalid-skill", frontmatter=_frontmatter("wrong-name"))

    result = CliRunner().invoke(cli, ("skills", "validate", str(skill)))

    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr.startswith("error[skills.validation-failed]: ")
    assert "hint: Fix the reported skill issues and run 'pbikit skills validate' again." in (
        result.stderr
    )
    assert "error[skills.validation-failed]: invalid-skill: SKILL.md (name):" in result.stderr


def test_skills_validate_multiple_paths_reports_only_invalid_skill(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    valid = write_skill(tmp_path / "valid-skill")
    invalid = write_skill(tmp_path / "invalid-skill", frontmatter=_frontmatter("wrong-name"))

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


@pytest.mark.skipif(sys.platform == "win32", reason="chmod does not remove read access on Windows")
def test_skills_validate_unreadable_external_path_fails_with_validation_code(
    tmp_path: Path,
    write_skill: Callable[..., Path],
) -> None:
    skill = write_skill(tmp_path / "demo-skill")
    skill.chmod(0)
    try:
        result = CliRunner().invoke(cli, ("skills", "validate", str(skill), "--json"))
    finally:
        skill.chmod(0o755)

    assert result.exit_code == 1
    assert str(tmp_path) not in result.stdout
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "skills.validation-failed"
    assert "could not be read" in payload["error"]["diagnostics"][0]["message"].lower()


def test_skills_commands_are_offline_and_do_not_require_network(
    tmp_path: Path,
    write_skill: Callable[..., Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    skill = write_skill(tmp_path / "demo-skill")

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
