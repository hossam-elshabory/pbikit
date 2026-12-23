"""Offline validation for bundled and external Agent Skills directories."""

from __future__ import annotations

import re
from contextlib import contextmanager
from dataclasses import dataclass
from importlib.resources import as_file, files
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from pdikit import __version__
from pdikit.skills.frontmatter import SkillFrontmatter, parse_frontmatter

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence

__all__ = [
    "BUNDLED_COMPATIBILITY",
    "BUNDLED_LICENSE",
    "MAX_FILE_CHARS",
    "MAX_FILE_LINES",
    "SkillIssue",
    "SkillMetadata",
    "SkillValidationReport",
    "list_bundled_skills",
    "validate_bundled_skills",
    "validate_external_skills",
    "validate_skill_directory",
]

BUNDLED_LICENSE = "MIT"
BUNDLED_COMPATIBILITY = (
    "Requires the pdikit CLI on PATH; operates offline on local TMDL semantic models."
)
MAX_FILE_LINES = 500
MAX_FILE_CHARS = 20_000
_BUNDLED_DESCRIPTION_LIMIT = 500
_SKILL_VERSION_KEY = "pdikit.skill-version"
_MIN_CLI_VERSION_KEY = "pdikit.min-cli-version"
_SKILL_FILE = "SKILL.md"
_REFERENCES_DIR = "references"
_ONE_LEVEL_PARTS = 2

_MD_LINK = re.compile(r"!?\[[^\]]*\]\(\s*(?P<target><[^>]+>|[^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\s*\)")
_MD_REFERENCE_DEFINITION = re.compile(r"^\s*\[[^\]]+\]:\s*(?P<target>\S+)", re.MULTILINE)
_INLINE_CODE = re.compile(r"`([^`\n]+)`")
_BARE_SKILL_PATH = re.compile(
    r"(?<![A-Za-z0-9_./-])"
    r"(?P<target>(?:\.{1,2}/)*(?:references|scripts|assets)/[A-Za-z0-9._/-]+)"
)
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_WINDOWS_DRIVE = re.compile(r"^[A-Za-z]:")


@dataclass(frozen=True, slots=True)
class SkillIssue:
    """One actionable validation failure in a skill directory."""

    skill: str
    path: str
    message: str
    hint: str | None = None
    field: str | None = None


@dataclass(frozen=True, slots=True)
class SkillMetadata:
    """The frontmatter metadata exposed by ``pdikit skills list``."""

    name: str
    description: str
    skill_version: str | None
    min_cli_version: str | None


@dataclass(frozen=True, slots=True)
class SkillValidationReport:
    """The deterministic result of validating one or more skill directories."""

    validated: tuple[str, ...] = ()
    issues: tuple[SkillIssue, ...] = ()


@contextmanager
def _bundled_skills_root() -> Generator[Path]:
    with as_file(files("pdikit.skills")) as resource:
        yield Path(resource)


def _is_ignored_directory(path: Path) -> bool:
    return path.name == "__pycache__" or path.name.startswith(".")


def _bundled_skill_directories(root: Path) -> tuple[Path, ...]:
    return tuple(
        sorted(
            (
                child
                for child in root.iterdir()
                if child.is_dir() and not _is_ignored_directory(child)
            ),
            key=lambda child: child.name,
        )
    )


def _sort_issues(issues: Sequence[SkillIssue]) -> tuple[SkillIssue, ...]:
    return tuple(
        sorted(
            issues,
            key=lambda issue: (issue.skill, issue.path, issue.field or "", issue.message),
        )
    )


def _read_text(path: Path) -> tuple[str | None, str | None]:
    try:
        return path.read_text(encoding="utf-8"), None
    except UnicodeDecodeError:
        return None, "File must be valid UTF-8 text."
    except OSError:
        return None, "File could not be read."


def _check_budget(
    skill: str,
    relative_path: str,
    text: str,
) -> list[SkillIssue]:
    issues: list[SkillIssue] = []
    line_count = len(text.splitlines())
    char_count = len(text)
    if line_count > MAX_FILE_LINES:
        issues.append(
            SkillIssue(
                skill=skill,
                path=relative_path,
                message=(
                    f"{relative_path} has {line_count} lines; the budget is {MAX_FILE_LINES} lines."
                ),
                hint="Move branch-specific detail into a focused references/*.md file.",
            )
        )
    if char_count > MAX_FILE_CHARS:
        issues.append(
            SkillIssue(
                skill=skill,
                path=relative_path,
                message=(
                    f"{relative_path} has {char_count} characters; the budget is "
                    f"{MAX_FILE_CHARS} characters."
                ),
                hint="Shorten the file and move branch-specific detail into a reference file.",
            )
        )
    return issues


def _bundled_layout_issue(
    skill: str,
    relative: str,
    parts: tuple[str, ...],
    entry: Path,
) -> SkillIssue | None:
    if relative == _SKILL_FILE and entry.is_file():
        return None
    if relative == _REFERENCES_DIR and entry.is_dir():
        return None
    if (
        len(parts) == _ONE_LEVEL_PARTS
        and parts[0] == _REFERENCES_DIR
        and entry.is_file()
        and parts[1].endswith(".md")
    ):
        return None
    if entry.is_dir():
        message = (
            f"Bundled skill contains unsupported directory '{relative}'; "
            "bundled v1 skills ship only SKILL.md and references/*.md."
        )
    elif len(parts) >= _ONE_LEVEL_PARTS and parts[0] == _REFERENCES_DIR:
        if len(parts) > _ONE_LEVEL_PARTS:
            message = f"Reference '{relative}' is nested more than one level below references/."
        else:
            message = f"Bundled reference '{relative}' must be a Markdown (.md) file."
    else:
        message = (
            f"Bundled skill contains unsupported file '{relative}'; "
            "bundled v1 skills ship only SKILL.md and references/*.md."
        )
    return SkillIssue(
        skill=skill,
        path=relative,
        message=message,
        hint="Keep bundled skills Markdown-only: SKILL.md plus references/*.md.",
    )


def _external_layout_issue(
    skill: str,
    relative: str,
    parts: tuple[str, ...],
    entry: Path,
) -> SkillIssue | None:
    if not parts or parts[0] != _REFERENCES_DIR:
        return None
    if relative == _REFERENCES_DIR and not entry.is_dir():
        return SkillIssue(
            skill=skill,
            path=relative,
            message="'references' must be a directory of Markdown files.",
            hint="Move the file into a references/ directory or remove it.",
        )
    if entry.is_file() and len(parts) > _ONE_LEVEL_PARTS:
        return SkillIssue(
            skill=skill,
            path=relative,
            message=(f"Reference '{relative}' is nested more than one level below references/."),
            hint="Keep reference files one directory level below the skill root.",
        )
    return None


def _layout_issues(
    root: Path, skill: str, *, bundled: bool
) -> tuple[list[SkillIssue], tuple[Path, ...]]:
    issues: list[SkillIssue] = []
    entries = tuple(sorted(root.rglob("*"), key=lambda item: item.as_posix()))
    for entry in entries:
        relative = entry.relative_to(root).as_posix()
        parts = PurePosixPath(relative).parts
        issue = (
            _bundled_layout_issue(skill, relative, parts, entry)
            if bundled
            else _external_layout_issue(skill, relative, parts, entry)
        )
        if issue is not None:
            issues.append(issue)
    return issues, entries


def _validate_frontmatter_values(
    model: SkillFrontmatter,
    skill: str,
    directory_name: str,
    *,
    bundled: bool,
    package_version: str | None,
) -> list[SkillIssue]:
    issues: list[SkillIssue] = []
    if model.name != directory_name:
        issues.append(
            SkillIssue(
                skill=skill,
                path=_SKILL_FILE,
                field="name",
                message=(
                    f"Frontmatter name '{model.name}' must match directory name '{directory_name}'."
                ),
                hint="Rename the directory or update the name field to match it.",
            )
        )
    if bundled:
        if len(model.description) > _BUNDLED_DESCRIPTION_LIMIT:
            issues.append(
                SkillIssue(
                    skill=skill,
                    path=_SKILL_FILE,
                    field="description",
                    message=(
                        f"Bundled skill description must be at most "
                        f"{_BUNDLED_DESCRIPTION_LIMIT} characters "
                        f"(found {len(model.description)})."
                    ),
                    hint="Prune the description while keeping the distinct trigger branches.",
                )
            )
        if model.license != BUNDLED_LICENSE:
            issues.append(
                SkillIssue(
                    skill=skill,
                    path=_SKILL_FILE,
                    field="license",
                    message=f"Bundled skill license must be '{BUNDLED_LICENSE}'.",
                    hint="Set license to MIT.",
                )
            )
        if model.compatibility != BUNDLED_COMPATIBILITY:
            issues.append(
                SkillIssue(
                    skill=skill,
                    path=_SKILL_FILE,
                    field="compatibility",
                    message="Bundled skill compatibility does not match the locked value.",
                    hint=f"Set compatibility to: {BUNDLED_COMPATIBILITY}",
                )
            )
        if model.allowed_tools is not None:
            issues.append(
                SkillIssue(
                    skill=skill,
                    path=_SKILL_FILE,
                    field="allowed-tools",
                    message="Bundled skills must not set allowed-tools.",
                    hint="Remove the allowed-tools field.",
                )
            )
        issues.extend(
            _version_metadata_issues(
                model,
                skill,
                package_version=package_version or __version__,
            )
        )
    return issues


def _version_metadata_issues(
    model: SkillFrontmatter,
    skill: str,
    *,
    package_version: str,
) -> list[SkillIssue]:
    issues: list[SkillIssue] = []
    metadata = model.metadata or {}
    expected = {
        _SKILL_VERSION_KEY: package_version,
        _MIN_CLI_VERSION_KEY: package_version,
    }
    for key, package_value in expected.items():
        value = metadata.get(key)
        field = f"metadata.{key}"
        if value is None:
            issues.append(
                SkillIssue(
                    skill=skill,
                    path=_SKILL_FILE,
                    field=field,
                    message=f"Bundled skill metadata must include '{key}'.",
                    hint=f'Set metadata.{key} to "{package_value}" as a quoted string.',
                )
            )
        elif value != package_value:
            issues.append(
                SkillIssue(
                    skill=skill,
                    path=_SKILL_FILE,
                    field=field,
                    message=(
                        f"Bundled skill metadata '{key}' is '{value}', but package "
                        f"version is '{package_value}'."
                    ),
                    hint=f'Set metadata.{key} to "{package_value}".',
                )
            )
    return issues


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


def _clean_target(raw: str) -> str | None:
    target = raw.strip()
    if target.startswith("<") and target.endswith(">"):
        target = target[1:-1].strip()
    target = target.split("#", maxsplit=1)[0].strip()
    if not target or target.startswith("#") or _SCHEME.match(target):
        return None
    return target


def _looks_like_inline_path(value: str) -> bool:
    if _SCHEME.match(value):
        return False
    if value.startswith(("references/", "scripts/", "assets/", "./", "../")):
        return True
    return value in {"references", "scripts", "assets"}


def _extract_link_targets(text: str) -> tuple[str, ...]:
    without_fences = _strip_fenced_code(text)
    raw_targets: list[str] = []
    raw_targets.extend(match.group("target") for match in _MD_LINK.finditer(without_fences))
    raw_targets.extend(
        match.group("target") for match in _MD_REFERENCE_DEFINITION.finditer(without_fences)
    )
    for match in _INLINE_CODE.finditer(without_fences):
        token = match.group(1).strip()
        if _looks_like_inline_path(token):
            raw_targets.append(token)
    raw_targets.extend(match.group("target") for match in _BARE_SKILL_PATH.finditer(without_fences))
    targets: list[str] = []
    seen: set[str] = set()
    for raw in raw_targets:
        cleaned = _clean_target(raw)
        if cleaned is None or cleaned in seen:
            continue
        seen.add(cleaned)
        targets.append(cleaned)
    return tuple(targets)


def _validate_target(
    *,
    root: Path,
    skill: str,
    source_path: str,
    target: str,
) -> tuple[list[SkillIssue], str | None]:
    issues: list[SkillIssue] = []
    if target.startswith(("/", "\\")) or _WINDOWS_DRIVE.match(target) or "\\" in target:
        issues.append(
            SkillIssue(
                skill=skill,
                path=source_path,
                message=(
                    f"Reference '{target}' must be a relative POSIX path inside the skill root."
                ),
                hint="Use a relative path such as references/example.md.",
            )
        )
        return issues, None
    path = PurePosixPath(target)
    parts = path.parts
    if not parts:
        return issues, None
    if ".." in parts:
        issues.append(
            SkillIssue(
                skill=skill,
                path=source_path,
                message=f"Reference '{target}' must not contain '..' path segments.",
                hint="Point to a file inside the skill root without escaping it.",
            )
        )
        return issues, None
    normalized = "/".join(part for part in parts if part not in {".", ""})
    if len(parts) > _ONE_LEVEL_PARTS:
        issues.append(
            SkillIssue(
                skill=skill,
                path=source_path,
                message=(
                    f"Reference '{target}' must be at most one directory level below the "
                    "skill root."
                ),
                hint="Keep references in references/*.md or another top-level support directory.",
            )
        )
    candidate = root.joinpath(*parts)
    try:
        resolved_candidate = candidate.resolve()
        resolved_root = root.resolve()
        inside_root = resolved_candidate.is_relative_to(resolved_root)
    except OSError:
        inside_root = False
    if not inside_root:
        issues.append(
            SkillIssue(
                skill=skill,
                path=source_path,
                message=f"Reference '{target}' escapes the skill root.",
                hint="Point to a file inside the skill directory.",
            )
        )
        return issues, normalized
    if not candidate.is_file():
        issues.append(
            SkillIssue(
                skill=skill,
                path=source_path,
                message=f"Reference '{target}' does not resolve to a file in the skill root.",
                hint="Fix the pointer or add the missing referenced file.",
            )
        )
    return issues, normalized


def _validate_markdown_links(
    root: Path,
    skill: str,
    markdown_files: dict[str, str],
) -> tuple[list[SkillIssue], set[str]]:
    issues: list[SkillIssue] = []
    skill_md_targets: set[str] = set()
    for source_path, text in markdown_files.items():
        link_text = text
        for target in _extract_link_targets(link_text):
            target_issues, normalized = _validate_target(
                root=root,
                skill=skill,
                source_path=source_path,
                target=target,
            )
            issues.extend(target_issues)
            if (
                source_path == _SKILL_FILE
                and normalized is not None
                and normalized.startswith(f"{_REFERENCES_DIR}/")
            ):
                skill_md_targets.add(normalized)
    return issues, skill_md_targets


def _missing_skill_file_issues(root: Path, skill: str) -> list[SkillIssue]:
    case_matches = [
        entry.name
        for entry in root.iterdir()
        if entry.is_file() and entry.name.casefold() == _SKILL_FILE.casefold()
    ]
    if case_matches:
        actual = min(case_matches)
        return [
            SkillIssue(
                skill=skill,
                path=actual,
                message=(
                    f"Skill entry file must be named exactly '{_SKILL_FILE}', not '{actual}'."
                ),
                hint=f"Rename '{actual}' to '{_SKILL_FILE}'.",
            )
        ]
    return [
        SkillIssue(
            skill=skill,
            path=_SKILL_FILE,
            message=f"Skill directory is missing '{_SKILL_FILE}' at its root.",
            hint="Add a SKILL.md with YAML frontmatter and Markdown instructions.",
        )
    ]


def _skill_file_issues(
    skill_file: Path,
    skill: str,
    directory_name: str,
    *,
    bundled: bool,
    package_version: str | None,
) -> tuple[list[SkillIssue], str | None]:
    skill_text, read_error = _read_text(skill_file)
    if skill_text is None:
        return [
            SkillIssue(
                skill=skill,
                path=_SKILL_FILE,
                message=read_error or "SKILL.md could not be read.",
                hint="Save SKILL.md as UTF-8 text.",
            )
        ], None
    issues = _check_budget(skill, _SKILL_FILE, skill_text)
    parsed = parse_frontmatter(skill_text)
    issues.extend(
        SkillIssue(
            skill=skill,
            path=_SKILL_FILE,
            field=frontmatter_issue.field,
            message=frontmatter_issue.message,
            hint=frontmatter_issue.hint,
        )
        for frontmatter_issue in parsed.issues
    )
    if parsed.model is not None:
        issues.extend(
            _validate_frontmatter_values(
                parsed.model,
                skill,
                directory_name,
                bundled=bundled,
                package_version=package_version,
            )
        )
    return issues, parsed.body


def _read_reference_files(
    root: Path,
    skill: str,
    entries: tuple[Path, ...],
) -> tuple[list[SkillIssue], dict[str, str], list[str]]:
    issues: list[SkillIssue] = []
    markdown_files: dict[str, str] = {}
    reference_files: list[str] = []
    for entry in entries:
        if not entry.is_file():
            continue
        relative = entry.relative_to(root).as_posix()
        parts = PurePosixPath(relative).parts
        if not parts or parts[0] != _REFERENCES_DIR or len(parts) < _ONE_LEVEL_PARTS:
            continue
        reference_files.append(relative)
        if not relative.endswith(".md"):
            continue
        text, reference_error = _read_text(entry)
        if text is None:
            issues.append(
                SkillIssue(
                    skill=skill,
                    path=relative,
                    message=reference_error or "Reference file could not be read.",
                    hint="Save reference files as UTF-8 Markdown.",
                )
            )
            continue
        markdown_files[relative] = text
        issues.extend(_check_budget(skill, relative, text))
    return issues, markdown_files, reference_files


def _orphan_reference_issues(
    skill: str,
    reference_files: list[str],
    pointed_references: set[str],
) -> list[SkillIssue]:
    return [
        SkillIssue(
            skill=skill,
            path=reference,
            message=f"Reference file '{reference}' is not linked from SKILL.md.",
            hint="Link it from SKILL.md with a sentence naming when to load the reference.",
        )
        for reference in sorted(reference_files)
        if reference not in pointed_references
    ]


def validate_skill_directory(
    root: Path,
    *,
    bundled: bool = False,
    package_version: str | None = None,
) -> tuple[SkillIssue, ...]:
    """Validate one skill directory and return its sorted issues."""
    skill = root.name or "."
    issues, entries = _layout_issues(root, skill, bundled=bundled)
    skill_file = root / _SKILL_FILE
    if not skill_file.is_file():
        issues.extend(_missing_skill_file_issues(root, skill))
        return _sort_issues(issues)
    file_issues, body = _skill_file_issues(
        skill_file,
        skill,
        root.name,
        bundled=bundled,
        package_version=package_version,
    )
    issues.extend(file_issues)
    if body is None:
        return _sort_issues(issues)
    reference_issues, reference_markdown, reference_files = _read_reference_files(
        root,
        skill,
        entries,
    )
    issues.extend(reference_issues)
    markdown_files: dict[str, str] = {_SKILL_FILE: body, **reference_markdown}
    link_issues, pointed_references = _validate_markdown_links(root, skill, markdown_files)
    issues.extend(link_issues)
    issues.extend(_orphan_reference_issues(skill, reference_files, pointed_references))
    return _sort_issues(issues)


def list_bundled_skills() -> tuple[SkillMetadata, ...]:
    """Return metadata for every bundled skill in deterministic name order."""
    with _bundled_skills_root() as root:
        skills: list[SkillMetadata] = []
        for directory in _bundled_skill_directories(root):
            skill_file = directory / _SKILL_FILE
            text, _ = _read_text(skill_file)
            if text is None:
                continue
            parsed = parse_frontmatter(text)
            if parsed.model is None:
                continue
            metadata = parsed.model.metadata or {}
            skills.append(
                SkillMetadata(
                    name=parsed.model.name,
                    description=parsed.model.description,
                    skill_version=metadata.get(_SKILL_VERSION_KEY),
                    min_cli_version=metadata.get(_MIN_CLI_VERSION_KEY),
                )
            )
        return tuple(sorted(skills, key=lambda skill: skill.name))


def validate_bundled_skills(package_version: str = __version__) -> SkillValidationReport:
    """Validate all bundled skill directories with package version matching."""
    issues: list[SkillIssue] = []
    validated: list[str] = []
    with _bundled_skills_root() as root:
        for directory in _bundled_skill_directories(root):
            directory_issues = validate_skill_directory(
                directory,
                bundled=True,
                package_version=package_version,
            )
            issues.extend(directory_issues)
            if not directory_issues:
                validated.append(directory.name)
    return SkillValidationReport(
        validated=tuple(sorted(validated)),
        issues=_sort_issues(issues),
    )


def validate_external_skills(paths: Sequence[Path]) -> SkillValidationReport:
    """Validate explicitly supplied external skill directories."""
    issues: list[SkillIssue] = []
    validated: list[str] = []
    for path in paths:
        display = path.name or "."
        if not path.exists() or not path.is_dir():
            issues.append(
                SkillIssue(
                    skill=display,
                    path=".",
                    message=f"Skill path '{display}' is not a directory.",
                    hint="Pass a skill directory containing SKILL.md.",
                )
            )
            continue
        directory_issues = validate_skill_directory(path, bundled=False)
        issues.extend(directory_issues)
        if not directory_issues:
            validated.append(display)
    return SkillValidationReport(
        validated=tuple(validated),
        issues=_sort_issues(issues),
    )
