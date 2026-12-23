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
import pytest
import yaml
from click.testing import CliRunner

import pdikit
from pdikit.cli import cli
from pdikit.cli.mutation_output import MUTATION_PAYLOAD_KEYS
from pdikit.cli.validate import build_validate_payload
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
from pdikit.skills import MAX_FILE_CHARS, MAX_FILE_LINES, parse_frontmatter

if TYPE_CHECKING:
    from importlib.resources.abc import Traversable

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
VERSION = pdikit.__version__

_ENVELOPE_MODELS = {
    "envelope": Envelope,
    "error": Error,
    "diagnostic": Diagnostic,
    "location": Location,
    "position": Position,
    "plan": Plan,
    "change": PlannedChange,
    "target": PlanTarget,
    "file": FileChangeSummary,
}
_PAYLOAD_FIELD_PATHS = {
    *(f"data.{field}" for field in build_validate_payload(0)),
    *(f"data.{field}" for field in MUTATION_PAYLOAD_KEYS),
    *(f"data.plan.{field}" for field in Plan.model_fields),
}
_ENVELOPE_FIELD_PATHS = {
    path
    for prefix, model in _ENVELOPE_MODELS.items()
    for field_name in model.model_fields
    for path in (field_name, f"{prefix}.{field_name}")
} | _PAYLOAD_FIELD_PATHS

_DOTTED_TOKEN = re.compile(r"[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_-]*)+")
_INLINE_CODE_SPAN = re.compile(r"`([^`]+)`", re.DOTALL)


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


def _strip_fenced_code(text: str) -> str:
    lines: list[str] = []
    fence: str | None = None
    for line in text.splitlines():
        stripped = line.lstrip()
        if fence is None:
            if stripped.startswith(("```", "~~~")):
                fence = stripped[:3]
                continue
            lines.append(line)
        elif stripped.startswith(fence):
            fence = None
    return "\n".join(lines)


def _extract_fenced_commands(text: str) -> list[list[str]]:
    commands: list[list[str]] = []
    in_fence = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence and stripped.startswith("pdikit "):
            commands.append(shlex.split(stripped))
    return commands


def _extract_inline_commands(text: str) -> list[list[str]]:
    commands: list[list[str]] = []
    without_fences = _strip_fenced_code(text)
    for match in _INLINE_CODE_SPAN.finditer(without_fences):
        normalized = " ".join(match.group(1).split())
        if normalized != "pdikit" and not normalized.startswith("pdikit "):
            continue
        commands.append(shlex.split(normalized))
    return commands


def test_bundled_skill_directories_match_locked_catalogue(
    locked_descriptions: dict[str, str],
) -> None:
    directories = _skill_directories()

    assert [directory.name for directory in directories] == sorted(locked_descriptions)


def test_bundled_skill_layout_contains_only_expected_markdown_files() -> None:
    for directory in _skill_directories():
        name = directory.name
        files_map = _relative_files(directory)
        assert set(files_map) == {"SKILL.md", EXPECTED_REFERENCES[name]}


def test_bundled_skill_frontmatter_matches_locked_contract(
    locked_descriptions: dict[str, str],
) -> None:
    for directory in _skill_directories():
        name = directory.name
        text = _relative_files(directory)["SKILL.md"].read_text(encoding="utf-8")
        parsed = parse_frontmatter(text)
        assert parsed.issues == ()
        assert parsed.model is not None
        model = parsed.model
        assert model.name == name
        assert model.description == locked_descriptions[name]
        assert len(model.description) <= 500
        assert model.license == "MIT"
        assert model.compatibility == COMPATIBILITY
        assert model.metadata == {
            "pdikit.skill-version": VERSION,
            "pdikit.min-cli-version": VERSION,
        }
        assert model.allowed_tools is None


def test_bundled_skill_frontmatter_uses_only_spec_keys_and_quoted_versions() -> None:
    for directory in _skill_directories():
        text = _relative_files(directory)["SKILL.md"].read_text(encoding="utf-8")
        assert "allowed-tools:" not in text
        assert "disable-model-invocation" not in text
        assert f'  pdikit.skill-version: "{VERSION}"' in text
        assert f'  pdikit.min-cli-version: "{VERSION}"' in text
        raw_frontmatter = yaml.safe_load(text.split("---", maxsplit=2)[1])
        assert isinstance(raw_frontmatter, dict)
        assert set(raw_frontmatter) == {
            "name",
            "description",
            "license",
            "compatibility",
            "metadata",
        }


def test_bundled_descriptions_avoid_keyword_dump_patterns(
    locked_descriptions: dict[str, str],
) -> None:
    for description in locked_descriptions.values():
        assert "Triggers on:" not in description
        assert "Do NOT trigger" not in description


def test_bundled_skill_links_reference_file_once_with_guidance() -> None:
    for directory in _skill_directories():
        name = directory.name
        text = _relative_files(directory)["SKILL.md"].read_text(encoding="utf-8")
        reference = EXPECTED_REFERENCES[name]
        link = f"[`{reference}`]({reference})"
        matching_lines = [line for line in text.splitlines() if link in line]
        assert len(matching_lines) == 1
        assert "Read " in matching_lines[0]
        assert " when " in matching_lines[0]


def test_bundled_skill_files_fit_line_and_character_budgets() -> None:
    for directory in _skill_directories():
        for resource in _relative_files(directory).values():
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


def test_skill_docs_reference_only_known_codes_and_json_fields() -> None:
    for relative, text in _all_markdown_files().items():
        for token in re.findall(r"`([^`\n]+)`", text):
            if not _DOTTED_TOKEN.fullmatch(token):
                continue
            if PurePosixPath(token).suffix in FILE_EXTENSIONS:
                continue
            if token in _ENVELOPE_FIELD_PATHS or is_registered_code(token):
                continue
            message = f"{relative} has unknown id/field token {token}"
            raise AssertionError(message)


def test_contract_reference_documents_mutation_and_validation_payload_fields() -> None:
    text = _all_markdown_files()["pdikit/references/contract.md"]

    for field in (
        "data.plan",
        "data.applied",
        "data.changed_files",
        "data.valid",
        "data.error_count",
        "data.warning_count",
        "plan.changes",
        "plan.diagnostics",
    ):
        assert f"`{field}`" in text


def test_each_bundled_skill_documents_fenced_workflow_examples() -> None:
    for skill_dir in _skill_directories():
        skill_commands: list[list[str]] = []
        for relative, resource in _relative_files(skill_dir).items():
            if relative.endswith(".md"):
                skill_commands.extend(
                    _extract_fenced_commands(resource.read_text(encoding="utf-8"))
                )
        assert skill_commands, f"{skill_dir.name} has no documented pdikit examples"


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
    except click.exceptions.Exit as exc:
        if exc.exit_code != 0:
            message = f"documented command exited with {exc.exit_code}: {argv}"
            raise AssertionError(message) from exc


def test_documented_fenced_commands_resolve_against_live_click_tree() -> None:
    commands = [
        command
        for text in _all_markdown_files().values()
        for command in _extract_fenced_commands(text)
    ]

    assert commands
    for argv in commands:
        _resolve_pdikit_command(argv)


def test_documented_inline_commands_resolve_against_live_click_tree() -> None:
    commands = [
        command
        for text in _all_markdown_files().values()
        for command in _extract_inline_commands(text)
    ]

    assert commands
    assert ["pdikit", "model", "inspect", "--details", "--json"] in commands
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


_COMMAND_GROUPS = frozenset({"model", "measure", "table", "column", "relationship", "skills"})


def _is_bare_command_token(normalized: str) -> bool:
    tokens = normalized.split()
    return len(tokens) >= 2 and tokens[0] in _COMMAND_GROUPS


def _command_problems(relative: str, text: str) -> list[str]:
    problems: list[str] = []
    for argv in (*_extract_fenced_commands(text), *_extract_inline_commands(text)):
        try:
            _resolve_pdikit_command(argv)
        except AssertionError as exc:
            problems.append(f"{relative}: {exc}")
    for token in re.findall(r"`([^`\n]+)`", text):
        normalized = " ".join(token.split())
        if not _is_bare_command_token(normalized):
            continue
        try:
            _resolve_pdikit_command(["pdikit", *shlex.split(normalized)])
        except AssertionError as exc:
            problems.append(f"{relative}: {exc}")
    return problems


def _field_problems(relative: str, text: str) -> list[str]:
    problems: list[str] = []
    for token in re.findall(r"`([^`\n]+)`", text):
        if not _DOTTED_TOKEN.fullmatch(token):
            continue
        if PurePosixPath(token).suffix in FILE_EXTENSIONS:
            continue
        if token in _ENVELOPE_FIELD_PATHS or is_registered_code(token):
            continue
        problems.append(f"{relative}: unknown id/field token {token}")
    return problems


def _forbidden_code_problems(relative: str, text: str, codes: tuple[str, ...]) -> list[str]:
    if relative in ID_ALLOWED_FILES:
        return []
    return [
        f"{relative}: forbidden error id {code}"
        for code in codes
        if re.search(rf"(?<![A-Za-z0-9.-]){re.escape(code)}(?![A-Za-z0-9.-])", text)
    ]


def _contract_sync_problems(markdown: dict[str, str]) -> list[str]:
    """Return every command, code, or field drift found in skill Markdown."""
    registered_codes = tuple(spec.code for spec in CODE_REGISTRY)
    problems: list[str] = []
    for relative, text in markdown.items():
        problems.extend(_command_problems(relative, text))
        problems.extend(_field_problems(relative, text))
        problems.extend(_forbidden_code_problems(relative, text, registered_codes))
    return problems


def test_contract_sync_checker_reports_no_problems_for_bundled_skills() -> None:
    assert _contract_sync_problems(_all_markdown_files()) == []


@pytest.mark.parametrize(
    ("relative", "addition", "expected_fragment"),
    [
        (
            "pdikit/SKILL.md",
            "\n\n```bash\npdikit measure frobnicate --json\n```\n",
            "unknown command path token 'frobnicate'",
        ),
        (
            "pdikit/SKILL.md",
            "\n\nRun `pdikit model inspect --bogus`.\n",
            "invalid documented command ['pdikit', 'model', 'inspect', '--bogus']",
        ),
        (
            "pdikit-measure-authoring/SKILL.md",
            "\n\nRun `measure frobnicate`.\n",
            "unknown command path token 'frobnicate'",
        ),
        (
            "pdikit/SKILL.md",
            "\n\nUse `validation.not-real`.\n",
            "unknown id/field token validation.not-real",
        ),
        (
            "pdikit/SKILL.md",
            "\n\nRead `data.not_a_field`.\n",
            "unknown id/field token data.not_a_field",
        ),
        (
            "pdikit-model-editing/SKILL.md",
            "\n\nHandle `model.missing-definition`.\n",
            "forbidden error id model.missing-definition",
        ),
    ],
)
def test_contract_sync_checker_detects_deliberate_drift(
    relative: str,
    addition: str,
    expected_fragment: str,
) -> None:
    markdown = _all_markdown_files()
    markdown[relative] = f"{markdown[relative]}{addition}"

    problems = _contract_sync_problems(markdown)

    assert any(expected_fragment in problem for problem in problems), problems
