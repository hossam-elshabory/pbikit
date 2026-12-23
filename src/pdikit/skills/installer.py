"""Bundled Agent Skill installation planning and atomic project-local copies."""

from __future__ import annotations

import shutil
import tempfile
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from importlib.resources import as_file, files
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from pdikit.errors import Details, PdikitError

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence

__all__ = [
    "BundledSkillContent",
    "SkillFileContent",
    "SkillInstallAction",
    "SkillInstallPlan",
    "SkillInstallResult",
    "build_skill_install_plan",
    "execute_skill_install",
    "load_bundled_skills",
]

type _ExistingState = Literal["missing", "identical", "conflict"]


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
class SkillInstallAction:
    """One skill directory that must be written to the install target."""

    skill: str
    files: tuple[SkillFileContent, ...]
    before: str


@dataclass(frozen=True, slots=True)
class SkillInstallPlan:
    """The deterministic plan for installing selected bundled skills."""

    target: Path
    actions: tuple[SkillInstallAction, ...] = ()

    @property
    def is_empty(self) -> bool:
        """Return whether every selected skill already matches bundled content."""
        return not self.actions

    @property
    def changed_files(self) -> tuple[str, ...]:
        """Return target-relative POSIX paths of all files to write."""
        return tuple(
            f"{action.skill}/{file.relative_path}"
            for action in self.actions
            for file in action.files
        )


@dataclass(frozen=True, slots=True)
class SkillInstallResult:
    """The outcome of planning and optionally applying one skill installation."""

    plan: SkillInstallPlan
    applied: bool
    changed_files: tuple[str, ...]
    dry_run: bool = False


@dataclass(slots=True)
class _AppliedSkill:
    action: SkillInstallAction
    final: Path
    backup: Path | None = None
    installed: bool = False


@contextmanager
def _bundled_skills_root() -> Generator[Path]:
    with as_file(files("pdikit.skills")) as resource:
        yield Path(resource)


def _read_error(message: str, skill: str) -> PdikitError:
    return PdikitError(
        code="io.read-failed",
        message=message,
        hint="Reinstall pdikit or check permissions for the bundled skills.",
        details={"skill": skill},
    )


def _write_error(message: str, skill: str | None = None) -> PdikitError:
    details: Details = {"skill": skill} if skill is not None else None
    return PdikitError(
        code="io.write-failed",
        message=message,
        hint="Check that the target directory is writable and retry the command.",
        details=details,
    )


def _read_bundled_skill(root: Path, name: str) -> BundledSkillContent:
    skill_root = root / name
    try:
        paths = sorted(
            (
                path
                for path in skill_root.rglob("*")
                if path.is_file() and "__pycache__" not in path.parts
            ),
            key=lambda path: path.relative_to(skill_root).as_posix(),
        )
        files = tuple(
            SkillFileContent(
                relative_path=path.relative_to(skill_root).as_posix(),
                content=path.read_bytes(),
            )
            for path in paths
        )
    except OSError as exc:
        message = f"Bundled skill '{name}' could not be read."
        raise _read_error(message, name) from exc
    return BundledSkillContent(name=name, files=files)


def load_bundled_skills(names: Sequence[str]) -> tuple[BundledSkillContent, ...]:
    """Read complete bundled skill trees in deterministic name order."""
    ordered_names = tuple(sorted(set(names)))
    with _bundled_skills_root() as root:
        return tuple(_read_bundled_skill(root, name) for name in ordered_names)


def _existing_skill_state(
    skill_dir: Path,
    expected_files: tuple[SkillFileContent, ...],
) -> _ExistingState:
    try:
        if not skill_dir.exists() and not skill_dir.is_symlink():
            return "missing"
        if skill_dir.is_symlink() or not skill_dir.is_dir():
            return "conflict"
        actual: dict[str, bytes] = {}
        for path in sorted(
            skill_dir.rglob("*"),
            key=lambda item: item.relative_to(skill_dir).as_posix(),
        ):
            if path.is_symlink():
                return "conflict"
            if path.is_dir():
                continue
            if not path.is_file():
                return "conflict"
            actual[path.relative_to(skill_dir).as_posix()] = path.read_bytes()
    except OSError as exc:
        message = f"Installed skill '{skill_dir.name}' could not be read."
        raise _read_error(message, skill_dir.name) from exc
    expected = {file.relative_path: file.content for file in expected_files}
    return "identical" if actual == expected else "conflict"


def build_skill_install_plan(
    names: Sequence[str],
    *,
    target: Path,
    force: bool,
) -> SkillInstallPlan:
    """Plan installation of bundled skills, failing on unforced conflicts."""
    contents = load_bundled_skills(names)
    actions: list[SkillInstallAction] = []
    for content in contents:
        state = _existing_skill_state(target / content.name, content.files)
        if state == "identical":
            continue
        if state == "conflict" and not force:
            message = f"Skill '{content.name}' already exists with different content."
            raise PdikitError(
                code="skills.install-conflict",
                message=message,
                hint="Re-run with --force to replace the existing skill.",
                details={"skill": content.name},
            )
        before = "not installed" if state == "missing" else "existing content differs"
        actions.append(
            SkillInstallAction(
                skill=content.name,
                files=content.files,
                before=before,
            )
        )
    return SkillInstallPlan(target=target, actions=tuple(actions))


def _unique_sibling(parent: Path, prefix: str) -> Path:
    candidate = Path(tempfile.mkdtemp(prefix=prefix, dir=parent))
    candidate.rmdir()
    return candidate


def _stage_skill(target: Path, action: SkillInstallAction) -> Path:
    stage = Path(tempfile.mkdtemp(prefix=f".{action.skill}.pdikit-", dir=target))
    try:
        for file in action.files:
            path = stage.joinpath(*file.relative_path.split("/"))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(file.content)
    except OSError:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return stage


def _remove_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink(missing_ok=True)
    elif path.is_dir():
        shutil.rmtree(path)


def _rollback(applied: list[_AppliedSkill]) -> None:
    for record in reversed(applied):
        try:
            if record.installed:
                _remove_path(record.final)
            if record.backup is not None and record.backup.exists():
                record.backup.replace(record.final)
        except OSError:
            continue


def _cleanup_backup(backup: Path | None) -> None:
    if backup is None:
        return
    with suppress(OSError):
        _remove_path(backup)


def _prepare_target(target: Path) -> bool:
    try:
        if not target.exists() and not target.is_symlink():
            target.mkdir(parents=True)
            return True
        if target.is_symlink() or not target.is_dir():
            message = "The skill install target is not a directory."
            raise _write_error(message)
    except OSError as exc:
        message = "The skill install target directory could not be created."
        raise _write_error(message) from exc
    return False


def _install_one(target: Path, action: SkillInstallAction) -> _AppliedSkill:
    record = _AppliedSkill(action=action, final=target / action.skill)
    stage: Path | None = None
    try:
        stage = _stage_skill(target, action)
        if record.final.exists() or record.final.is_symlink():
            backup = _unique_sibling(target, f".{action.skill}.pdikit-backup-")
            record.final.replace(backup)
            record.backup = backup
        stage.rename(record.final)
        record.installed = True
    except OSError as exc:
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)
        if record.backup is not None and record.backup.exists():
            with suppress(OSError):
                record.backup.replace(record.final)
        message = f"Skill '{action.skill}' could not be installed."
        raise _write_error(message, action.skill) from exc
    return record


def _apply_plan(plan: SkillInstallPlan) -> None:
    created_target = _prepare_target(plan.target)
    applied: list[_AppliedSkill] = []
    for action in plan.actions:
        try:
            applied.append(_install_one(plan.target, action))
        except PdikitError:
            _rollback(applied)
            if created_target:
                with suppress(OSError):
                    plan.target.rmdir()
            raise
    for record in applied:
        _cleanup_backup(record.backup)


def execute_skill_install(plan: SkillInstallPlan, *, dry_run: bool) -> SkillInstallResult:
    """Apply the install plan unless dry-run or already identical, returning the result."""
    if dry_run or plan.is_empty:
        return SkillInstallResult(plan=plan, applied=False, changed_files=(), dry_run=dry_run)
    _apply_plan(plan)
    return SkillInstallResult(
        plan=plan,
        applied=True,
        changed_files=plan.changed_files,
        dry_run=False,
    )
