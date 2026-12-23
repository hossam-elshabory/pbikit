"""``pdikit skills list`` and ``pdikit skills validate`` commands."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import click
from rich.table import Table as RichTable

from pdikit.cli.base import PdikitCommand
from pdikit.cli.render import (
    envelope_success,
    format_envelope_json,
    pluralize,
    render_rich,
)
from pdikit.contract import Diagnostic
from pdikit.errors import PdikitError
from pdikit.skills import (
    SkillIssue,
    SkillMetadata,
    SkillValidationError,
    SkillValidationReport,
    list_bundled_skills,
    validate_bundled_skills,
    validate_external_skills,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pydantic import JsonValue

__all__ = [
    "build_skills_list_payload",
    "build_skills_validate_payload",
    "render_skills_list_human",
    "skills_list_command",
    "skills_validate_command",
]

_LIST_COMMAND = "skills list"
_VALIDATE_COMMAND = "skills validate"


def build_skills_list_payload(skills: Sequence[SkillMetadata]) -> dict[str, JsonValue]:
    """Build the deterministic JSON payload for ``skills list``."""
    return {
        "skills": [
            {
                "name": skill.name,
                "description": skill.description,
                "version": skill.skill_version,
                "min_cli_version": skill.min_cli_version,
            }
            for skill in skills
        ]
    }


def build_skills_validate_payload(report: SkillValidationReport) -> dict[str, JsonValue]:
    """Build the deterministic JSON payload for ``skills validate``."""
    return {
        "valid": not report.issues,
        "skill_count": len(report.validated),
        "skills": list(report.validated),
    }


def render_skills_list_human(skills: Sequence[SkillMetadata]) -> str:
    """Render a Rich table of bundled skill names, versions, and descriptions."""
    table = RichTable(title="Bundled skills")
    table.add_column("Name")
    table.add_column("Version")
    table.add_column("Description")
    for skill in skills:
        table.add_row(
            skill.name,
            skill.skill_version or "",
            skill.description,
        )
    return render_rich((table,))


def _issue_message(issue: SkillIssue) -> str:
    location = f"{issue.skill}: {issue.path}"
    if issue.field is not None:
        location = f"{location} ({issue.field})"
    return f"{location}: {issue.message}"


def _raise_validation_failure(report: SkillValidationReport) -> None:
    if not report.issues:
        return
    diagnostics = tuple(
        Diagnostic(
            id="skills.validation-failed",
            severity="error",
            message=_issue_message(issue),
            hint=issue.hint,
            details={
                "skill": issue.skill,
                "path": issue.path,
                "field": issue.field,
            },
        )
        for issue in report.issues
    )
    count = len(report.issues)
    noun = pluralize(count, "issue", "issues")
    raise PdikitError(
        code="skills.validation-failed",
        message=f"Skill validation failed with {count} {noun}.",
        hint="Fix the reported skill issues and run 'pdikit skills validate' again.",
        details={"issue_count": count},
        diagnostics=diagnostics,
    )


def _display_supplied_path(path: Path) -> str:
    if path.is_absolute():
        try:
            return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
        except OSError, ValueError:
            return path.name or "."
    if path == Path():
        try:
            return path.resolve().name or "."
        except OSError:
            return "."
    return path.as_posix()


def _skills_list(*, json_output: bool) -> None:
    report = validate_bundled_skills()
    _raise_validation_failure(report)
    try:
        skills = list_bundled_skills()
    except SkillValidationError as exc:
        _raise_validation_failure(exc.report)
        return
    if json_output:
        envelope = envelope_success(_LIST_COMMAND, build_skills_list_payload(skills))
        click.echo(format_envelope_json(envelope))
        return
    click.echo(render_skills_list_human(skills).rstrip("\n"))


def _skills_validate(paths: Sequence[Path], *, json_output: bool) -> None:
    report = validate_bundled_skills() if not paths else validate_external_skills(paths)
    _raise_validation_failure(report)
    if json_output:
        envelope = envelope_success(_VALIDATE_COMMAND, build_skills_validate_payload(report))
        click.echo(format_envelope_json(envelope))
        return
    labels = tuple(_display_supplied_path(path) for path in paths) if paths else report.validated
    for name in labels:
        click.echo(f"Valid skill: {name}")
    count = len(report.validated)
    noun = pluralize(count, "skill", "skills")
    click.echo(f"Skill validation passed: {count} {noun}.")


@click.command(
    name="list",
    cls=PdikitCommand,
    help="List bundled Agent Skills.",
)
@click.option("--json", "json_output", is_flag=True, help="Emit a JSON envelope on stdout.")
def skills_list_command(*, json_output: bool) -> None:
    """Run ``pdikit skills list``."""
    _skills_list(json_output=json_output)


@click.command(
    name="validate",
    cls=PdikitCommand,
    help="Validate bundled or external Agent Skills.",
)
@click.argument("paths", nargs=-1, type=click.Path(path_type=Path, readable=False))
@click.option("--json", "json_output", is_flag=True, help="Emit a JSON envelope on stdout.")
def skills_validate_command(paths: tuple[Path, ...], *, json_output: bool) -> None:
    """Run ``pdikit skills validate``."""
    _skills_validate(paths, json_output=json_output)
