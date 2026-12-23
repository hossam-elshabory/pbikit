"""Contract checks for the bundled Agent Skills content and examples."""

from __future__ import annotations

import json
import re
import shlex
import shutil
from importlib.resources import files
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

import click
import yaml
from click.testing import CliRunner

import pdikit
from pdikit.cli import cli
from pdikit.codes import CODE_REGISTRY, is_registered_code
from pdikit.contract import (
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
from pdikit.skills.frontmatter import parse_frontmatter
from pdikit.skills.validator import MAX_FILE_CHARS, MAX_FILE_LINES

if TYPE_CHECKING:
    from importlib.resources.abc import Traversable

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
EXPECTED_REFERENCES = {
    "pdikit": "references/contract.md",
    "pdikit-measure-authoring": "references/measure-pitfalls.md",
    "pdikit-model-editing": "references/tmdl-notes.md",
    "pdikit-model-validation": "references/remediation.md",
}
COMPATIBILITY = "Requires the pdikit CLI on PATH; operates offline on local TMDL semantic models."
ID_ALLOWED_FILES = {
    "pdikit/references/contract.md",
    "pdikit-model-validation/references/remediation.md",
}
FILE_EXTENSIONS = {".md", ".tmdl", ".py", ".json", ".yaml", ".yml", ".txt"}
SALES_MODEL = (
    Path(__file__).resolve().parents[1] / "fixtures" / "models" / "sales" / "Sales.SemanticModel"
)

_ENVELOPE_FIELD_PATHS = {
    *(f"envelope.{name}" for name in Envelope.model_fields),
    *(f"error.{name}" for name in Error.model_fields),
    *(f"diagnostic.{name}" for name in Diagnostic.model_fields),
    *(f"location.{name}" for name in Location.model_fields),
    *(f"position.{name}" for name in Position.model_fields),
    *(f"plan.{name}" for name in Plan.model_fields),
    *(f"change.{name}" for name in PlannedChange.model_fields),
    *(f"target.{name}" for name in PlanTarget.model_fields),
    *(f"file.{name}" for name in FileChangeSummary.model_fields),
    *(name for name in Envelope.model_fields),
    *(name for name in Error.model_fields),
    *(name for name in Diagnostic.model_fields),
    *(name for name in Location.model_fields),
    *(name for name in Position.model_fields),
    *(name for name in Plan.model_fields),
    *(name for name in PlannedChange.model_fields),
    *(name for name in PlanTarget.model_fields),
    *(name for name in FileChangeSummary.model_fields),
}


def _skill_directories() -> tuple[Traversable, ...]:
    root = files("pdikit.skills")
    return tuple(
        sorted(
            (child for child in root.iterdir() if child.is_dir() and child.name != "__pycache__"),
            key=lambda child: child.name,
        )
    )


def _relative_files(directory: Traversable, prefix: str = "") -> dict[str, Traversable]:
    result: dict[str, Traversable] = {}
    for child in directory.iterdir():
        relative = f"{prefix}{child.name}"
        if child.is_dir():
            result.update(_relative_files(child, prefix=f"{relative}/"))
        else:
            result[relative] = child
    return result


def _all_markdown_files() -> dict[str, str]:
    texts: dict[str, str] = {}
    for skill_dir in _skill_directories():
        for relative, resource in _relative_files(skill_dir).items():
            if relative.endswith(".md"):
                texts[f"{skill_dir.name}/{relative}"] = resource.read_text(encoding="utf-8")
    return texts


def _extract_fenced_commands(text: str) -> list[list[str]]:
    commands: list[list[str]] = []
    in_fence = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence and stripped.startswith("pdikit "):
            commands.append(shlex.split(stripped))
    return commands


def test_bundled_skills_have_exact_locked_catalogue_frontmatter_and_layout() -> None:
    directories = _skill_directories()

    assert [directory.name for directory in directories] == sorted(LOCKED_DESCRIPTIONS)
    assert pdikit.__version__ == "0.1.0"

    for directory in directories:
        name = directory.name
        files_map = _relative_files(directory)
        assert set(files_map) == {"SKILL.md", EXPECTED_REFERENCES[name]}

        text = files_map["SKILL.md"].read_text(encoding="utf-8")
        parsed = parse_frontmatter(text)
        assert parsed.issues == ()
        assert parsed.model is not None
        model = parsed.model
        assert model.name == name
        assert model.description == LOCKED_DESCRIPTIONS[name]
        assert len(model.description) <= 500
        assert model.license == "MIT"
        assert model.compatibility == COMPATIBILITY
        assert model.metadata == {
            "pdikit.skill-version": "0.1.0",
            "pdikit.min-cli-version": "0.1.0",
        }
        assert model.allowed_tools is None
        assert "allowed-tools:" not in text
        assert "disable-model-invocation" not in text
        assert '  pdikit.skill-version: "0.1.0"' in text
        assert '  pdikit.min-cli-version: "0.1.0"' in text

        raw_frontmatter = yaml.safe_load(text.split("---", maxsplit=2)[1])
        assert isinstance(raw_frontmatter, dict)
        assert set(raw_frontmatter) == {
            "name",
            "description",
            "license",
            "compatibility",
            "metadata",
        }
        assert "Triggers on:" not in model.description
        assert "Do NOT trigger" not in model.description

        reference = EXPECTED_REFERENCES[name]
        link = f"[`{reference}`]({reference})"
        matching_lines = [line for line in text.splitlines() if link in line]
        assert len(matching_lines) == 1
        assert "Read " in matching_lines[0]
        assert " when " in matching_lines[0]

        for resource in files_map.values():
            content = resource.read_text(encoding="utf-8")
            assert len(content.splitlines()) <= MAX_FILE_LINES
            assert len(content) <= MAX_FILE_CHARS


def test_bundled_skill_bodies_restrict_error_ids_to_contract_and_remediation() -> None:
    all_markdown = _all_markdown_files()
    registered_codes = tuple(spec.code for spec in CODE_REGISTRY)

    for relative, text in all_markdown.items():
        if relative in ID_ALLOWED_FILES:
            continue
        for code in registered_codes:
            assert not re.search(
                rf"(?<![A-Za-z0-9.-]){re.escape(code)}(?![A-Za-z0-9.-])",
                text,
            ), f"{relative} unexpectedly mentions error or rule id {code}"

    for relative in sorted(ID_ALLOWED_FILES):
        text = all_markdown[relative]
        for token in re.findall(r"`([^`\n]+)`", text):
            if not re.fullmatch(r"[a-z][a-z0-9-]*(?:\.[a-z][a-z0-9-]*)+", token):
                continue
            if PurePosixPath(token).suffix in FILE_EXTENSIONS:
                continue
            if token in _ENVELOPE_FIELD_PATHS:
                continue
            assert is_registered_code(token), f"{relative} has unknown id/field token {token}"


def test_documented_workflow_examples_have_commands_in_each_skill() -> None:
    commands_by_skill: dict[str, list[list[str]]] = {}
    for skill_dir in _skill_directories():
        skill_commands: list[list[str]] = []
        for relative, resource in _relative_files(skill_dir).items():
            if relative.endswith(".md"):
                skill_commands.extend(
                    _extract_fenced_commands(resource.read_text(encoding="utf-8"))
                )
        assert skill_commands, f"{skill_dir.name} has no documented pdikit examples"
        commands_by_skill[skill_dir.name] = skill_commands
    assert sum(len(items) for items in commands_by_skill.values()) >= 4


def _resolve_pdikit_command(argv: list[str]) -> None:
    assert argv[0] == "pdikit"
    remaining = argv[1:]
    command: click.Command = cli
    ctx = click.Context(cli, info_name="pdikit")
    while isinstance(command, click.Group):
        if not remaining:
            break
        name = remaining[0]
        if name.startswith("-"):
            break
        subcommand = command.get_command(ctx, name)
        assert subcommand is not None, f"unknown command path token {name!r} in {argv}"
        remaining = remaining[1:]
        ctx = click.Context(subcommand, info_name=name, parent=ctx)
        command = subcommand
    try:
        command.parse_args(ctx, remaining)
    except click.UsageError as exc:
        message = f"invalid documented command {argv}: {exc}"
        raise AssertionError(message) from exc


def test_documented_workflow_examples_resolve_against_live_click_tree() -> None:
    commands = [
        command
        for text in _all_markdown_files().values()
        for command in _extract_fenced_commands(text)
    ]

    assert commands
    for argv in commands:
        _resolve_pdikit_command(argv)


def test_documented_workflow_examples_execute_against_the_real_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    executed = 0
    for skill_dir in _skill_directories():
        skill_root = tmp_path / skill_dir.name
        skill_root.mkdir()
        shutil.copytree(SALES_MODEL, skill_root / "Sales.SemanticModel")
        monkeypatch.chdir(skill_root)
        for relative, resource in _relative_files(skill_dir).items():
            if not relative.endswith(".md"):
                continue
            for argv in _extract_fenced_commands(resource.read_text(encoding="utf-8")):
                result = CliRunner().invoke(cli, argv[1:])
                assert result.exit_code == 0, f"{skill_dir.name}/{relative}: {result.output}"
                payload = json.loads(result.stdout)
                assert payload["ok"] is True
                executed += 1
    assert executed >= 4
