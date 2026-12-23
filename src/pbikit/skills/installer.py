"""Bundled Agent Skill installation planning and safe local copies."""

from __future__ import annotations

import shutil
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from importlib.resources import as_file, files
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from pbikit.adapters.tmdl.atomic import commit_plan_files, hash_bytes
from pbikit.domain.change_plan import ChangePlan, FileChange, PlannedChange, PlanTarget
from pbikit.domain.values import DocumentId, ObjectName
from pbikit.errors import Details, PbikitError
from pbikit.skills.validator import BUNDLED_SKILL_NAMES

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence

__all__ = [
    "BundledSkillContent",
    "SkillFileContent",
    "SkillInstallPlan",
    "SkillInstallResult",
    "build_skill_install_plan",
    "execute_skill_install",
    "load_bundled_skills",
    "resolve_skill_selection",
]

type _ExistingKind = Literal["missing", "directory", "other"]


@dataclass(frozen=True, slots=True)
class SkillFileContent:
    """One UTF-8 Markdown file shipped inside a bundled skill directory."""

    relative_path: str
    content: bytes


@dataclass(frozen=True, slots=True)
class BundledSkillContent:
    """The complete bundled file tree for one skill."""

    name: str
    files: tuple[SkillFileContent, ...]


@dataclass(frozen=True, slots=True)
class SkillInstallPlan:
    """The deterministic change plan for installing selected bundled skills."""

    target: Path
    change_plan: ChangePlan = field(default_factory=ChangePlan)
    replace_paths: tuple[str, ...] = ()

    @property
    def is_empty(self) -> bool:
        """Return whether every selected skill already matches bundled content."""
        return not self.change_plan.changes

    @property
    def changed_files(self) -> tuple[DocumentId, ...]:
        """Return target-relative paths of all files written or removed by the plan."""
        return tuple(change.document_id for change in self.change_plan.file_changes)


@dataclass(frozen=True, slots=True)
class SkillInstallResult:
    """The outcome of planning and optionally applying one skill installation."""

    plan: SkillInstallPlan
    applied: bool
    dry_run: bool = False

    @property
    def changed_files(self) -> tuple[DocumentId, ...]:
        """Return changed target-relative files when the plan was applied."""
        return self.plan.changed_files if self.applied else ()


@dataclass(frozen=True, slots=True)
class _ExistingSkill:
    kind: _ExistingKind
    files: tuple[tuple[str, bytes], ...] = ()

    @property
    def file_map(self) -> dict[str, bytes]:
        return dict(self.files)


@contextmanager
def _bundled_skills_root() -> Generator[Path]:
    with as_file(files("pbikit.skills")) as resource:
        yield Path(resource)


def _read_error(message: str, skill: str) -> PbikitError:
    return PbikitError(
        code="io.read-failed",
        message=message,
        hint="Reinstall pbikit or check permissions for the bundled skills.",
        details={"skill": skill},
    )


def _validation_error(message: str, skill: str) -> PbikitError:
    return PbikitError(
        code="skills.validation-failed",
        message=message,
        hint="Reinstall pbikit so the bundled skills include their Markdown files.",
        details={"skill": skill},
    )


def _write_error(message: str, skill: str | None = None) -> PbikitError:
    details: Details = {"skill": skill} if skill is not None else None
    return PbikitError(
        code="io.write-failed",
        message=message,
        hint="Check that the target directory is writable and retry the command.",
        details=details,
    )


def _unknown_skills_error(unknown: tuple[str, ...]) -> PbikitError:
    quoted = ", ".join(f"'{name}'" for name in unknown)
    noun = "skill" if len(unknown) == 1 else "skills"
    return PbikitError(
        code="skills.unknown-skill",
        message=f"Unknown bundled {noun}: {quoted}.",
        hint="Run 'pbikit skills list' to see the bundled skill names.",
        details={"unknown_skills": list(unknown)},
    )


def resolve_skill_selection(
    skill_names: Sequence[str],
    *,
    install_all: bool,
) -> tuple[str, ...]:
    """Resolve explicit names or ``--all`` into a deterministic bundled skill selection."""
    names = tuple(skill_names)
    if install_all and names:
        raise PbikitError(
            code="cli.usage.conflicting-options",
            message="Cannot combine skill names with --all.",
            hint="Pass explicit skill names or --all, not both.",
        )
    if not install_all and not names:
        raise PbikitError(
            code="cli.usage.missing-option",
            message="No skills were selected.",
            hint="Pass one or more skill names or use --all.",
        )
    if install_all:
        return tuple(sorted(BUNDLED_SKILL_NAMES))
    unique_names = tuple(sorted(set(names)))
    unknown = tuple(name for name in unique_names if name not in BUNDLED_SKILL_NAMES)
    if unknown:
        raise _unknown_skills_error(unknown)
    return unique_names


def _read_bundled_skill(root: Path, name: str) -> BundledSkillContent:
    skill_root = root / name
    try:
        paths = sorted(
            (
                path
                for path in skill_root.rglob("*")
                if path.is_file()
                and not any(
                    part == "__pycache__" or part.startswith(".")
                    for part in path.relative_to(skill_root).parts
                )
            ),
            key=lambda path: path.relative_to(skill_root).as_posix(),
        )
        file_contents: list[SkillFileContent] = []
        for path in paths:
            content = path.read_bytes()
            try:
                content.decode("utf-8")
            except UnicodeDecodeError as exc:
                message = f"Bundled skill '{name}' contains a non-UTF-8 file."
                raise _validation_error(message, name) from exc
            file_contents.append(
                SkillFileContent(
                    relative_path=path.relative_to(skill_root).as_posix(),
                    content=content,
                )
            )
        files = tuple(file_contents)
    except OSError as exc:
        message = f"Bundled skill '{name}' could not be read."
        raise _read_error(message, name) from exc
    if not files:
        message = f"Bundled skill '{name}' contains no Markdown files."
        raise _validation_error(message, name)
    return BundledSkillContent(name=name, files=files)


def load_bundled_skills(names: Sequence[str]) -> tuple[BundledSkillContent, ...]:
    """Read complete bundled skill trees in deterministic name order."""
    ordered_names = tuple(sorted(set(names)))
    unknown = tuple(name for name in ordered_names if name not in BUNDLED_SKILL_NAMES)
    if unknown:
        raise _unknown_skills_error(unknown)
    with _bundled_skills_root() as root:
        return tuple(_read_bundled_skill(root, name) for name in ordered_names)


def _read_existing_skill(skill_dir: Path) -> _ExistingSkill:
    try:
        if not skill_dir.exists() and not skill_dir.is_symlink():
            return _ExistingSkill(kind="missing")
        if skill_dir.is_symlink() or not skill_dir.is_dir():
            return _ExistingSkill(kind="other")
        files: list[tuple[str, bytes]] = []
        for path in sorted(
            skill_dir.rglob("*"),
            key=lambda item: item.relative_to(skill_dir).as_posix(),
        ):
            if path.is_symlink():
                return _ExistingSkill(kind="other")
            if path.is_dir():
                continue
            if not path.is_file():
                return _ExistingSkill(kind="other")
            files.append(
                (
                    path.relative_to(skill_dir).as_posix(),
                    path.read_bytes(),
                )
            )
    except OSError as exc:
        message = f"Installed skill '{skill_dir.name}' could not be read."
        raise _read_error(message, skill_dir.name) from exc
    return _ExistingSkill(kind="directory", files=tuple(files))


def _file_changes(
    target: Path,
    content: BundledSkillContent,
    existing: dict[str, bytes],
) -> tuple[FileChange, ...]:
    changes: list[FileChange] = []
    expected_paths = {file.relative_path for file in content.files}
    for file in content.files:
        existing_bytes = existing.get(file.relative_path)
        original_hash = hash_bytes(existing_bytes) if existing_bytes is not None else None
        changes.append(
            FileChange(
                document_id=DocumentId(f"{content.name}/{file.relative_path}"),
                path=target / content.name / file.relative_path,
                original_hash=original_hash,
                new_text=file.content.decode("utf-8"),
                summary=f"Install {file.relative_path}",
            )
        )
    changes.extend(
        FileChange(
            document_id=DocumentId(f"{content.name}/{relative_path}"),
            path=target / content.name / relative_path,
            original_hash=hash_bytes(existing[relative_path]),
            new_text="",
            summary=f"Remove {relative_path}",
            is_deletion=True,
        )
        for relative_path in sorted(set(existing) - expected_paths)
    )
    return tuple(changes)


def _build_planned_change(
    target: Path,
    content: BundledSkillContent,
    existing: _ExistingSkill,
    *,
    before: str,
) -> PlannedChange:
    existing_map = existing.file_map
    return PlannedChange(
        operation=f"install skill '{content.name}'",
        target=PlanTarget(kind="skill", name=ObjectName(content.name)),
        files=_file_changes(target, content, existing_map),
        before=before,
        after=f"{len(content.files)} {'file' if len(content.files) == 1 else 'files'}",
    )


def build_skill_install_plan(
    names: Sequence[str],
    *,
    target: Path,
    force: bool,
) -> SkillInstallPlan:
    """Plan installation of bundled skills, failing on unknown names or conflicts."""
    contents = load_bundled_skills(names)
    planned: list[PlannedChange] = []
    replace_paths: list[str] = []
    for content in contents:
        existing = _read_existing_skill(target / content.name)
        if existing.kind == "directory":
            actual = existing.file_map
            expected = {file.relative_path: file.content for file in content.files}
            if actual == expected:
                continue
            if not force:
                raise _install_conflict(content.name)
            before = "existing content differs"
        elif existing.kind == "other":
            if not force:
                raise _install_conflict(content.name)
            before = "existing path is not a bundled skill"
            replace_paths.append(content.name)
        else:
            before = "not installed"
        planned.append(_build_planned_change(target, content, existing, before=before))
    return SkillInstallPlan(
        target=target,
        change_plan=ChangePlan(changes=tuple(planned)),
        replace_paths=tuple(replace_paths),
    )


def _install_conflict(skill: str) -> PbikitError:
    return PbikitError(
        code="skills.install-conflict",
        message=f"Skill '{skill}' already exists with different content.",
        hint="Re-run with --force to replace the existing skill.",
        details={"skill": skill},
    )


def _ensure_directory(path: Path, created: list[Path]) -> None:
    missing: list[Path] = []
    current = path
    while not current.exists() and not current.is_symlink():
        missing.append(current)
        parent = current.parent
        if parent == current:
            break
        current = parent
    if current.exists() and not current.is_dir():
        message = "The skill install target is not a directory."
        raise _write_error(message)
    for directory in reversed(missing):
        directory.mkdir()
        created.append(directory)


def _remove_empty_ancestors(path: Path, stop: Path) -> None:
    current = path
    while current != stop and current.is_relative_to(stop):
        try:
            current.rmdir()
        except OSError:
            break
        current = current.parent


def _prepare_install(plan: SkillInstallPlan, created: list[Path]) -> None:
    for skill in plan.replace_paths:
        path = plan.target / skill
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.is_dir():
            shutil.rmtree(path)
    for change in plan.change_plan.file_changes:
        if not change.is_deletion:
            _ensure_directory(change.path.parent, created)


def _apply_plan(plan: SkillInstallPlan) -> None:
    created: list[Path] = []
    try:
        try:
            _prepare_install(plan, created)
        except OSError as exc:
            message = "The skill install target could not be prepared."
            raise _write_error(message) from exc
        commit_plan_files(plan.change_plan)
    except BaseException:
        for directory in reversed(created):
            with suppress(OSError):
                directory.rmdir()
        raise
    stale_parents = sorted(
        {change.path.parent for change in plan.change_plan.file_changes if change.is_deletion},
        key=lambda path: len(path.parts),
        reverse=True,
    )
    for parent in stale_parents:
        _remove_empty_ancestors(parent, plan.target)


def execute_skill_install(plan: SkillInstallPlan, *, dry_run: bool) -> SkillInstallResult:
    """Apply the install plan unless dry-run or already identical, returning the result."""
    if dry_run or plan.is_empty:
        return SkillInstallResult(plan=plan, applied=False, dry_run=dry_run)
    _apply_plan(plan)
    return SkillInstallResult(plan=plan, applied=True, dry_run=False)
