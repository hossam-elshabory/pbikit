"""Offline validation for bundled and external Agent Skills directories."""

from __future__ import annotations

import re
from contextlib import contextmanager
from dataclasses import dataclass
from importlib.resources import as_file, files
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Literal

from pbikit import FALLBACK_VERSION, __version__
from pbikit.skills.frontmatter import SkillFrontmatter, parse_frontmatter

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence

__all__ = [
    "BUNDLED_COMPATIBILITY",
    "BUNDLED_DESCRIPTION_LIMIT",
    "BUNDLED_LICENSE",
    "BUNDLED_SKILL_NAMES",
    "EXTERNAL_SKILL_SCOPE",
    "MAX_FILE_BYTES",
    "MAX_FILE_CHARS",
    "MAX_FILE_LINES",
    "SkillIssue",
    "SkillMetadata",
    "SkillScope",
    "SkillValidationError",
    "SkillValidationReport",
    "bundled_skill_scope",
    "list_bundled_skills",
    "validate_bundled_skills",
    "validate_external_skills",
    "validate_skill_directory",
]

BUNDLED_LICENSE = "MIT"
BUNDLED_COMPATIBILITY = (
    "Requires the pbikit CLI on PATH; operates offline on local TMDL semantic models."
)
BUNDLED_SKILL_NAMES: tuple[str, ...] = (
    "pbikit",
    "pbikit-measure-authoring",
    "pbikit-model-editing",
    "pbikit-model-validation",
)
MAX_FILE_LINES = 500
MAX_FILE_CHARS = 20_000
# The character budget cannot exceed this many bytes in UTF-8; oversized files fail
# on stat before their contents are read.
MAX_FILE_BYTES = MAX_FILE_CHARS * 4
BUNDLED_DESCRIPTION_LIMIT = 500
_SKILL_VERSION_KEY = "pbikit.skill-version"
_MIN_CLI_VERSION_KEY = "pbikit.min-cli-version"
_SKILL_FILE = "SKILL.md"
_REFERENCES_DIR = "references"
_SUPPORT_DIRECTORIES = frozenset({"references", "scripts", "assets"})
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
class SkillScope:
    """Whether a skill directory is bundled or supplied externally."""

    kind: Literal["bundled", "external"]
    package_version: str = ""

    def __post_init__(self) -> None:
        if self.kind == "bundled" and not self.package_version:
            msg = "bundled skill scope requires a package version"
            raise ValueError(msg)
        if self.kind == "external" and self.package_version:
            msg = "external skill scope must not set a package version"
            raise ValueError(msg)


EXTERNAL_SKILL_SCOPE = SkillScope(kind="external")


def bundled_skill_scope(package_version: str) -> SkillScope:
    """Build a bundled scope that enforces package-version metadata."""
    return SkillScope(kind="bundled", package_version=package_version)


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
    """The frontmatter metadata exposed by ``pbikit skills list``."""

    name: str
    description: str
    skill_version: str | None
    min_cli_version: str | None


@dataclass(frozen=True, slots=True)
class SkillValidationReport:
    """The deterministic result of validating one or more skill directories."""

    validated: tuple[str, ...] = ()
    issues: tuple[SkillIssue, ...] = ()


class SkillValidationError(Exception):
    """A fail-closed bundled skill discovery failure carrying its report."""

    def __init__(self, report: SkillValidationReport) -> None:
        super().__init__("Bundled skills could not be loaded.")
        self.report = report


@dataclass(frozen=True, slots=True)
class _ValidationContext:
    root: Path
    skill: str
    directory_name: str
    scope: SkillScope

    def issue(
        self,
        path: str,
        message: str,
        *,
        field: str | None = None,
        hint: str | None = None,
    ) -> SkillIssue:
        return SkillIssue(
            skill=self.skill,
            path=path,
            message=message,
            hint=hint,
            field=field,
        )


@dataclass(frozen=True, slots=True)
class _ReadResult:
    text: str | None
    failure: Literal["io", "encoding", "size"] | None = None
    byte_size: int | None = None


@contextmanager
def _bundled_skills_root() -> Generator[Path]:
    with as_file(files("pbikit.skills")) as resource:
        yield Path(resource)


def _resolved_directory_name(root: Path) -> str:
    try:
        resolved_name = root.resolve().name
    except OSError:
        resolved_name = ""
    return resolved_name or root.name or "."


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


def _read_text(path: Path) -> _ReadResult:
    try:
        byte_size = path.stat().st_size
    except OSError:
        return _ReadResult(None, "io")
    if byte_size > MAX_FILE_BYTES:
        return _ReadResult(None, "size", byte_size)
    try:
        return _ReadResult(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError:
        return _ReadResult(None, "encoding")
    except OSError:
        return _ReadResult(None, "io")


def _read_failure_issue(
    ctx: _ValidationContext,
    relative_path: str,
    result: _ReadResult,
    *,
    reference: bool = False,
) -> SkillIssue:
    if result.failure == "encoding":
        message = "File must be valid UTF-8 text."
        hint = (
            "Save reference files as UTF-8 text." if reference else "Save SKILL.md as UTF-8 text."
        )
    elif result.failure == "size":
        message = (
            f"{relative_path} has {result.byte_size} bytes; the budget is {MAX_FILE_BYTES} bytes."
        )
        hint = (
            "Shorten the file to fit within the 500-line and "
            f"{MAX_FILE_CHARS}-character budget before validating again."
        )
    else:
        message = "File could not be read."
        hint = (
            "Check that the reference file is readable and try again."
            if reference
            else "Check that SKILL.md is readable and try again."
        )
    return ctx.issue(relative_path, message, hint=hint)


def _check_budget(
    ctx: _ValidationContext,
    relative_path: str,
    text: str,
) -> list[SkillIssue]:
    issues: list[SkillIssue] = []
    line_count = len(text.splitlines())
    char_count = len(text)
    if line_count > MAX_FILE_LINES:
        issues.append(
            ctx.issue(
                relative_path,
                f"{relative_path} has {line_count} lines; the budget is {MAX_FILE_LINES} lines.",
                hint="Move branch-specific detail into a focused references/*.md file.",
            )
        )
    if char_count > MAX_FILE_CHARS:
        issues.append(
            ctx.issue(
                relative_path,
                f"{relative_path} has {char_count} characters; the budget is "
                f"{MAX_FILE_CHARS} characters.",
                hint="Shorten the file and move branch-specific detail into a reference file.",
            )
        )
    return issues


def _bundled_layout_issue(
    ctx: _ValidationContext,
    relative: str,
    parts: tuple[str, ...],
    *,
    is_dir: bool,
    is_file: bool,
) -> SkillIssue | None:
    if relative == _SKILL_FILE and is_file:
        return None
    if relative == _REFERENCES_DIR and is_dir:
        return None
    if (
        len(parts) == _ONE_LEVEL_PARTS
        and parts[0] == _REFERENCES_DIR
        and is_file
        and parts[1].endswith(".md")
    ):
        return None
    if is_dir:
        message = (
            f"Bundled skill contains unsupported directory '{relative}'; "
            "bundled skills ship only SKILL.md and references/*.md."
        )
    elif len(parts) >= _ONE_LEVEL_PARTS and parts[0] == _REFERENCES_DIR:
        if len(parts) > _ONE_LEVEL_PARTS:
            message = f"Reference '{relative}' is nested more than one level below references/."
        else:
            message = f"Bundled reference '{relative}' must be a Markdown (.md) file."
    else:
        message = (
            f"Bundled skill contains unsupported file '{relative}'; "
            "bundled skills ship only SKILL.md and references/*.md."
        )
    return ctx.issue(
        relative,
        message,
        hint="Keep bundled skills Markdown-only: SKILL.md plus references/*.md.",
    )


def _external_layout_issue(
    ctx: _ValidationContext,
    relative: str,
    parts: tuple[str, ...],
    *,
    is_dir: bool,
    is_file: bool,
) -> SkillIssue | None:
    if not parts or parts[0] != _REFERENCES_DIR:
        return None
    if relative == _REFERENCES_DIR and not is_dir:
        return ctx.issue(
            relative,
            "'references' must be a directory of Markdown files.",
            hint="Move the file into a references/ directory or remove it.",
        )
    if is_file and len(parts) > _ONE_LEVEL_PARTS:
        return ctx.issue(
            relative,
            f"Reference '{relative}' is nested more than one level below references/.",
            hint="Keep reference files one directory level below the skill root.",
        )
    return None


def _collect_entries(root: Path) -> tuple[Path, ...]:
    return tuple(sorted(root.rglob("*"), key=lambda item: item.as_posix()))


def _layout_issues(
    ctx: _ValidationContext,
    entries: tuple[Path, ...],
) -> list[SkillIssue]:
    issues: list[SkillIssue] = []
    for entry in entries:
        relative = entry.relative_to(ctx.root).as_posix()
        parts = PurePosixPath(relative).parts
        try:
            is_dir = entry.is_dir()
            is_file = entry.is_file()
        except OSError:
            issues.append(
                ctx.issue(
                    relative,
                    "Entry could not be inspected.",
                    hint="Check permissions inside the skill directory and try again.",
                )
            )
            continue
        issue = _layout_issue(ctx, relative, parts, is_dir=is_dir, is_file=is_file)
        if issue is not None:
            issues.append(issue)
    return issues


def _layout_issue(
    ctx: _ValidationContext,
    relative: str,
    parts: tuple[str, ...],
    *,
    is_dir: bool,
    is_file: bool,
) -> SkillIssue | None:
    match ctx.scope.kind:
        case "bundled":
            return _bundled_layout_issue(
                ctx,
                relative,
                parts,
                is_dir=is_dir,
                is_file=is_file,
            )
        case "external":
            return _external_layout_issue(
                ctx,
                relative,
                parts,
                is_dir=is_dir,
                is_file=is_file,
            )


def _validate_frontmatter_values(
    ctx: _ValidationContext,
    model: SkillFrontmatter,
) -> list[SkillIssue]:
    issues: list[SkillIssue] = []
    if model.name != ctx.directory_name:
        issues.append(
            ctx.issue(
                _SKILL_FILE,
                f"Frontmatter name '{model.name}' must match directory name "
                f"'{ctx.directory_name}'.",
                field="name",
                hint="Rename the directory or update the name field to match it.",
            )
        )
    match ctx.scope.kind:
        case "bundled":
            issues.extend(_bundled_frontmatter_issues(ctx, model))
        case "external":
            pass
    return issues


def _bundled_frontmatter_issues(
    ctx: _ValidationContext,
    model: SkillFrontmatter,
) -> list[SkillIssue]:
    issues: list[SkillIssue] = []
    if len(model.description) > BUNDLED_DESCRIPTION_LIMIT:
        issues.append(
            ctx.issue(
                _SKILL_FILE,
                f"Bundled skill description must be at most "
                f"{BUNDLED_DESCRIPTION_LIMIT} characters "
                f"(found {len(model.description)}).",
                field="description",
                hint="Prune the description while keeping the distinct trigger branches.",
            )
        )
    if model.license != BUNDLED_LICENSE:
        issues.append(
            ctx.issue(
                _SKILL_FILE,
                f"Bundled skill license must be '{BUNDLED_LICENSE}'.",
                field="license",
                hint="Set license to MIT.",
            )
        )
    if model.compatibility != BUNDLED_COMPATIBILITY:
        issues.append(
            ctx.issue(
                _SKILL_FILE,
                "Bundled skill compatibility does not match the locked value.",
                field="compatibility",
                hint=f"Set compatibility to: {BUNDLED_COMPATIBILITY}",
            )
        )
    if model.allowed_tools is not None:
        issues.append(
            ctx.issue(
                _SKILL_FILE,
                "Bundled skills must not set allowed-tools.",
                field="allowed-tools",
                hint="Remove the allowed-tools field.",
            )
        )
    issues.extend(_version_metadata_issues(ctx, model))
    return issues


def _version_metadata_issues(
    ctx: _ValidationContext,
    model: SkillFrontmatter,
) -> list[SkillIssue]:
    issues: list[SkillIssue] = []
    metadata = model.metadata or {}
    package_version = ctx.scope.package_version
    expected = {
        _SKILL_VERSION_KEY: package_version,
        _MIN_CLI_VERSION_KEY: package_version,
    }
    for key, package_value in expected.items():
        value = metadata.get(key)
        field = f"metadata.{key}"
        if value is None:
            issues.append(
                ctx.issue(
                    _SKILL_FILE,
                    f"Bundled skill metadata must include '{key}'.",
                    field=field,
                    hint=f'Set metadata.{key} to "{package_value}" as a quoted string.',
                )
            )
        elif package_version != FALLBACK_VERSION and value != package_value:
            issues.append(
                ctx.issue(
                    _SKILL_FILE,
                    f"Bundled skill metadata '{key}' is '{value}', but package "
                    f"version is '{package_value}'.",
                    field=field,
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
    return value in _SUPPORT_DIRECTORIES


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


def _is_directory_mention(target: str, normalized: str) -> bool:
    return target.endswith("/") or normalized in _SUPPORT_DIRECTORIES


def _check_candidate_target(
    ctx: _ValidationContext,
    *,
    source_path: str,
    target: str,
    normalized: str,
    candidate: Path,
) -> list[SkillIssue]:
    issues: list[SkillIssue] = []
    try:
        resolved_candidate = candidate.resolve()
        resolved_root = ctx.root.resolve()
        inside_root = resolved_candidate.is_relative_to(resolved_root)
    except OSError:
        return [
            ctx.issue(
                source_path,
                f"Reference '{target}' could not be resolved.",
                hint="Check path spelling and permissions inside the skill directory.",
            )
        ]
    if not inside_root:
        return [
            ctx.issue(
                source_path,
                f"Reference '{target}' escapes the skill root.",
                hint="Point to a file inside the skill directory.",
            )
        ]
    try:
        is_dir = candidate.is_dir()
        is_file = candidate.is_file()
    except OSError:
        return [
            ctx.issue(
                source_path,
                f"Reference '{target}' could not be read.",
                hint="Check path spelling and permissions inside the skill directory.",
            )
        ]
    if is_dir:
        if not _is_directory_mention(target, normalized):
            issues.append(
                ctx.issue(
                    source_path,
                    f"Reference '{target}' must point to a file, not a directory.",
                    hint="Use a file path such as references/example.md.",
                )
            )
        return issues
    if not is_file:
        issues.append(
            ctx.issue(
                source_path,
                f"Reference '{target}' does not resolve to a file or directory in the skill root.",
                hint="Fix the pointer or add the missing referenced file.",
            )
        )
    return issues


def _validate_target(
    ctx: _ValidationContext,
    source_path: str,
    target: str,
) -> tuple[list[SkillIssue], str | None]:
    issues: list[SkillIssue] = []
    if target.startswith(("/", "\\")) or _WINDOWS_DRIVE.match(target) or "\\" in target:
        issues.append(
            ctx.issue(
                source_path,
                f"Reference '{target}' must be a relative POSIX path inside the skill root.",
                hint="Use a relative path such as references/example.md.",
            )
        )
        return issues, None
    parts = PurePosixPath(target).parts
    if not parts:
        return issues, None
    if ".." in parts:
        issues.append(
            ctx.issue(
                source_path,
                f"Reference '{target}' must not contain '..' path segments.",
                hint="Point to a file inside the skill root without escaping it.",
            )
        )
        return issues, None
    normalized = "/".join(part for part in parts if part not in {".", ""})
    if len(parts) > _ONE_LEVEL_PARTS:
        issues.append(
            ctx.issue(
                source_path,
                f"Reference '{target}' must be at most one directory level below the skill root.",
                hint="Keep references in references/*.md or another top-level support directory.",
            )
        )
    issues.extend(
        _check_candidate_target(
            ctx,
            source_path=source_path,
            target=target,
            normalized=normalized,
            candidate=ctx.root.joinpath(*parts),
        )
    )
    return issues, normalized


def _validate_markdown_links(
    ctx: _ValidationContext,
    markdown_files: dict[str, str],
) -> tuple[list[SkillIssue], set[str]]:
    issues: list[SkillIssue] = []
    skill_md_targets: set[str] = set()
    for source_path, text in markdown_files.items():
        for target in _extract_link_targets(text):
            target_issues, normalized = _validate_target(ctx, source_path, target)
            issues.extend(target_issues)
            if (
                source_path == _SKILL_FILE
                and normalized is not None
                and normalized.startswith(f"{_REFERENCES_DIR}/")
            ):
                skill_md_targets.add(normalized)
    return issues, skill_md_targets


def _missing_skill_file_issues(ctx: _ValidationContext) -> list[SkillIssue]:
    try:
        entries = tuple(ctx.root.iterdir())
    except OSError:
        return [
            ctx.issue(
                ".",
                "Skill directory could not be read.",
                hint="Check that the skill directory is readable and try again.",
            )
        ]
    case_matches: list[str] = []
    for entry in entries:
        if entry.name.casefold() != _SKILL_FILE.casefold():
            continue
        try:
            is_file = entry.is_file()
        except OSError:
            is_file = False
        if is_file:
            case_matches.append(entry.name)
    if case_matches:
        actual = min(case_matches)
        return [
            ctx.issue(
                actual,
                f"Skill entry file must be named exactly '{_SKILL_FILE}', not '{actual}'.",
                hint=f"Rename '{actual}' to '{_SKILL_FILE}'.",
            )
        ]
    return [
        ctx.issue(
            _SKILL_FILE,
            f"Skill directory is missing '{_SKILL_FILE}' at its root.",
            hint="Add a SKILL.md with YAML frontmatter and Markdown instructions.",
        )
    ]


def _skill_file_issues(
    ctx: _ValidationContext,
    skill_file: Path,
) -> tuple[list[SkillIssue], str | None]:
    read_result = _read_text(skill_file)
    if read_result.text is None:
        return [_read_failure_issue(ctx, _SKILL_FILE, read_result)], None
    skill_text = read_result.text
    issues = _check_budget(ctx, _SKILL_FILE, skill_text)
    parsed = parse_frontmatter(skill_text)
    issues.extend(
        ctx.issue(
            _SKILL_FILE,
            frontmatter_issue.message,
            field=frontmatter_issue.field,
            hint=frontmatter_issue.hint,
        )
        for frontmatter_issue in parsed.issues
    )
    if parsed.model is not None:
        issues.extend(_validate_frontmatter_values(ctx, parsed.model))
    return issues, parsed.body


def _read_reference_files(
    ctx: _ValidationContext,
    entries: tuple[Path, ...],
) -> tuple[list[SkillIssue], dict[str, str], list[str]]:
    issues: list[SkillIssue] = []
    markdown_files: dict[str, str] = {}
    reference_files: list[str] = []
    try:
        resolved_root = ctx.root.resolve()
    except OSError:
        issues.append(
            ctx.issue(
                ".",
                "Skill directory could not be resolved.",
                hint="Check that the skill directory is readable and try again.",
            )
        )
        return issues, markdown_files, reference_files
    for entry in entries:
        relative = entry.relative_to(ctx.root).as_posix()
        parts = PurePosixPath(relative).parts
        if not parts or parts[0] != _REFERENCES_DIR or len(parts) < _ONE_LEVEL_PARTS:
            continue
        try:
            is_file = entry.is_file()
        except OSError:
            issues.append(
                ctx.issue(
                    relative,
                    "Reference file could not be inspected.",
                    hint="Check permissions inside the references directory and try again.",
                )
            )
            continue
        if not is_file:
            continue
        reference_files.append(relative)
        try:
            inside_root = entry.resolve().is_relative_to(resolved_root)
        except OSError:
            issues.append(
                ctx.issue(
                    relative,
                    f"Reference file '{relative}' could not be resolved.",
                    hint="Check permissions inside the references directory and try again.",
                )
            )
            continue
        if not inside_root:
            issues.append(
                ctx.issue(
                    relative,
                    f"Reference file '{relative}' escapes the skill root.",
                    hint="Move the reference file inside the skill directory.",
                )
            )
            continue
        read_result = _read_text(entry)
        if read_result.text is None:
            issues.append(_read_failure_issue(ctx, relative, read_result, reference=True))
            continue
        issues.extend(_check_budget(ctx, relative, read_result.text))
        if relative.endswith(".md"):
            markdown_files[relative] = read_result.text
    return issues, markdown_files, reference_files


def _orphan_reference_issues(
    ctx: _ValidationContext,
    reference_files: list[str],
    pointed_references: set[str],
) -> list[SkillIssue]:
    return [
        ctx.issue(
            reference,
            f"Reference file '{reference}' is not linked from SKILL.md.",
            hint="Link it from SKILL.md with a sentence naming when to load the reference.",
        )
        for reference in sorted(reference_files)
        if reference not in pointed_references
    ]


def validate_skill_directory(
    root: Path,
    *,
    scope: SkillScope = EXTERNAL_SKILL_SCOPE,
) -> tuple[SkillIssue, ...]:
    """Validate one skill directory and return its sorted issues."""
    directory_name = _resolved_directory_name(root)
    ctx = _ValidationContext(
        root=root,
        skill=directory_name,
        directory_name=directory_name,
        scope=scope,
    )
    try:
        entries = _collect_entries(root)
    except OSError:
        return (
            ctx.issue(
                ".",
                "Skill directory could not be read.",
                hint="Check that the skill directory is readable and try again.",
            ),
        )
    issues = _layout_issues(ctx, entries)
    skill_file = root / _SKILL_FILE
    try:
        has_skill_file = skill_file.is_file()
    except OSError:
        has_skill_file = False
    if not has_skill_file:
        issues.extend(_missing_skill_file_issues(ctx))
        return _sort_issues(issues)
    file_issues, body = _skill_file_issues(ctx, skill_file)
    issues.extend(file_issues)
    if body is None:
        return _sort_issues(issues)
    reference_issues, reference_markdown, reference_files = _read_reference_files(ctx, entries)
    issues.extend(reference_issues)
    markdown_files: dict[str, str] = {_SKILL_FILE: body, **reference_markdown}
    link_issues, pointed_references = _validate_markdown_links(ctx, markdown_files)
    issues.extend(link_issues)
    issues.extend(_orphan_reference_issues(ctx, reference_files, pointed_references))
    return _sort_issues(issues)


def _catalogue_issues(found_names: Sequence[str]) -> list[SkillIssue]:
    found = set(found_names)
    expected = set(BUNDLED_SKILL_NAMES)
    missing_issues = [
        SkillIssue(
            skill=missing,
            path=".",
            message=f"Required bundled skill directory '{missing}' is missing.",
            hint="Restore the bundled skill under src/pbikit/skills.",
        )
        for missing in BUNDLED_SKILL_NAMES
        if missing not in found
    ]
    extra_issues = [
        SkillIssue(
            skill=extra,
            path=".",
            message=(
                f"Unexpected bundled skill directory '{extra}' is not in the locked skill "
                "catalogue."
            ),
            hint=f"Keep only these bundled skills: {', '.join(BUNDLED_SKILL_NAMES)}.",
        )
        for extra in sorted(found - expected)
    ]
    return [*missing_issues, *extra_issues]


def list_bundled_skills() -> tuple[SkillMetadata, ...]:
    """Return metadata for every bundled skill in deterministic name order."""
    with _bundled_skills_root() as root:
        try:
            directories = _bundled_skill_directories(root)
        except OSError:
            report = SkillValidationReport(
                issues=(
                    SkillIssue(
                        skill="bundled",
                        path=".",
                        message="Bundled skills directory could not be read.",
                        hint="Reinstall pbikit or check package files.",
                    ),
                )
            )
            raise SkillValidationError(report) from None
        issues = _catalogue_issues(tuple(directory.name for directory in directories))
        skills: list[SkillMetadata] = []
        scope = bundled_skill_scope(__version__)
        for directory in directories:
            if directory.name not in BUNDLED_SKILL_NAMES:
                continue
            ctx = _ValidationContext(
                root=directory,
                skill=directory.name,
                directory_name=directory.name,
                scope=scope,
            )
            skill_file = directory / _SKILL_FILE
            if not skill_file.is_file():
                issues.extend(_missing_skill_file_issues(ctx))
                continue
            read_result = _read_text(skill_file)
            if read_result.text is None:
                issues.append(_read_failure_issue(ctx, _SKILL_FILE, read_result))
                continue
            parsed = parse_frontmatter(read_result.text)
            if parsed.issues:
                issues.extend(
                    ctx.issue(
                        _SKILL_FILE,
                        frontmatter_issue.message,
                        field=frontmatter_issue.field,
                        hint=frontmatter_issue.hint,
                    )
                    for frontmatter_issue in parsed.issues
                )
            if parsed.model is None:
                if not parsed.issues:
                    issues.append(
                        ctx.issue(
                            _SKILL_FILE,
                            "SKILL.md frontmatter could not be parsed.",
                            hint="Check the Agent Skills frontmatter fields and YAML syntax.",
                        )
                    )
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
        if issues:
            raise SkillValidationError(SkillValidationReport(issues=_sort_issues(issues)))
        return tuple(sorted(skills, key=lambda skill: skill.name))


def validate_bundled_skills(package_version: str = __version__) -> SkillValidationReport:
    """Validate the locked bundled skill catalogue with package version matching."""
    scope = bundled_skill_scope(package_version)
    issues: list[SkillIssue] = []
    validated: list[str] = []
    with _bundled_skills_root() as root:
        try:
            directories = _bundled_skill_directories(root)
        except OSError:
            return SkillValidationReport(
                issues=(
                    SkillIssue(
                        skill="bundled",
                        path=".",
                        message="Bundled skills directory could not be read.",
                        hint="Reinstall pbikit or check package files.",
                    ),
                )
            )
        issues.extend(_catalogue_issues(tuple(directory.name for directory in directories)))
        for directory in directories:
            directory_issues = validate_skill_directory(directory, scope=scope)
            issues.extend(directory_issues)
            if directory.name in BUNDLED_SKILL_NAMES and not directory_issues:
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
        try:
            is_dir = path.is_dir()
        except OSError:
            is_dir = False
        if not is_dir:
            display = path.name or "."
            issues.append(
                SkillIssue(
                    skill=display,
                    path=".",
                    message=f"Skill path '{display}' is not a directory.",
                    hint="Pass a skill directory containing SKILL.md.",
                )
            )
            continue
        directory_issues = validate_skill_directory(path, scope=EXTERNAL_SKILL_SCOPE)
        issues.extend(directory_issues)
        if not directory_issues:
            validated.append(_resolved_directory_name(path))
    return SkillValidationReport(
        validated=tuple(validated),
        issues=_sort_issues(issues),
    )
