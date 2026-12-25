"""Atomic multi-file commit with staging, fsync, permission preservation, and rollback."""

from __future__ import annotations

import os
import secrets
import stat
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from string import hexdigits
from typing import TYPE_CHECKING

from pbikit.domain.change_plan import CommitResult
from pbikit.errors import Details, PbikitError

if TYPE_CHECKING:
    from pbikit.domain.change_plan import ChangePlan, FileChange

__all__ = ["commit_plan", "commit_plan_files", "hash_bytes"]

_UTF8_BOM = b"\xef\xbb\xbf"
_NEW_FILE_MODE = 0o666
_MAX_TEMP_ATTEMPTS = 100
_SHA256_HEX_LENGTH = 64
_REPLACE_TYPE = Callable[[Path, Path], None]


def hash_bytes(data: bytes) -> str:
    """Return the lowercase SHA-256 hex digest of ``data``."""
    return sha256(data).hexdigest()


@dataclass(slots=True)
class _StagedFile:
    change: FileChange
    temp_path: Path | None
    backup_path: Path | None
    existed: bool
    original_bytes: bytes | None
    mode: int


@dataclass(slots=True)
class _AppliedFile:
    staged: _StagedFile
    replaced: bool = False
    backup_created: bool = False
    created_target: bool = False
    deleted_target: bool = False


def _write_error(message: str, document: str) -> PbikitError:
    return PbikitError(
        code="io.write-failed",
        message=message,
        hint="Check that the model directory is writable and retry the command.",
        details={"document": document},
    )


def _commit_error(message: str, document: str | None = None) -> PbikitError:
    details: Details = {"document": document} if document is not None else None
    return PbikitError(
        code="io.commit-failed",
        message=message,
        hint="The model was left unchanged; fix the filesystem issue and retry the command.",
        details=details,
    )


def _create_temp_file(path: Path, mode: int) -> tuple[int, Path]:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    for _ in range(_MAX_TEMP_ATTEMPTS):
        candidate = path.parent / f".{path.name}.pbikit-{secrets.token_hex(8)}.tmp"
        try:
            return os.open(candidate, flags, mode), candidate
        except FileExistsError:
            continue
    msg = "Could not create a unique temporary file."
    raise OSError(msg)


def _unique_sibling(path: Path, suffix: str) -> Path:
    handle, name = tempfile.mkstemp(prefix=f".{path.name}.pbikit-", suffix=suffix, dir=path.parent)
    os.close(handle)
    candidate = Path(name)
    candidate.unlink(missing_ok=True)
    return candidate


def _fsync_directory(directory: Path) -> None:
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _write_staged_file(
    path: Path,
    payload: bytes,
    *,
    mode: int,
    preserve_mode: bool,
    document: str,
) -> Path:
    try:
        handle, temp_path = _create_temp_file(path, mode)
    except OSError as exc:
        msg = "Could not create a temporary file."
        raise _write_error(msg, document) from exc
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        if preserve_mode:
            temp_path.chmod(mode)
    except OSError as exc:
        temp_path.unlink(missing_ok=True)
        msg = "Failed to write a temporary file."
        raise _write_error(msg, document) from exc
    return temp_path


def _stage_file(change: FileChange) -> _StagedFile:
    path = change.path
    document = str(change.document_id)
    parent = path.parent
    if not parent.is_dir():
        msg = "The target directory does not exist."
        raise _write_error(msg, document)
    existed = path.exists()
    original_bytes: bytes | None = None
    mode = _NEW_FILE_MODE
    if existed:
        try:
            original_bytes = path.read_bytes()
            mode = stat.S_IMODE(path.stat().st_mode)
        except OSError as exc:
            msg = "Failed to read the existing model file."
            raise _commit_error(msg, document) from exc
        if change.original_hash is None:
            msg = "A new-file change targets an existing model file."
            raise _commit_error(msg, document)
        expected = change.original_hash.casefold()
        if (
            len(expected) == _SHA256_HEX_LENGTH
            and all(character in hexdigits for character in expected)
            and hash_bytes(original_bytes) != expected
        ):
            msg = "The model file changed after it was loaded."
            raise _commit_error(msg, document)
    if change.is_deletion:
        if not existed:
            msg = "The deletion target does not exist."
            raise _commit_error(msg, document)
        return _StagedFile(
            change=change,
            temp_path=None,
            backup_path=None,
            existed=existed,
            original_bytes=original_bytes,
            mode=mode,
        )
    payload = (_UTF8_BOM if change.has_bom else b"") + change.new_text.encode("utf-8")
    temp_path = _write_staged_file(
        path,
        payload,
        mode=mode,
        preserve_mode=existed,
        document=document,
    )
    return _StagedFile(
        change=change,
        temp_path=temp_path,
        backup_path=None,
        existed=existed,
        original_bytes=original_bytes,
        mode=mode,
    )


def _restore_original(staged: _StagedFile, replace: _REPLACE_TYPE) -> bool:
    path = staged.change.path
    backup = staged.backup_path
    try:
        if backup is not None and backup.exists():
            replace(backup, path)
            return True
    except OSError:
        pass
    try:
        if staged.existed and staged.original_bytes is not None:
            restore_temp = _unique_sibling(path, ".restore")
            restore_temp.write_bytes(staged.original_bytes)
            restore_temp.chmod(staged.mode)
            replace(restore_temp, path)
            return True
        path.unlink(missing_ok=True)
    except OSError:
        return False
    return True


def _rollback(applied: list[_AppliedFile], replace: _REPLACE_TYPE) -> bool:
    restored = True
    for record in reversed(applied):
        if (
            record.replaced
            or record.backup_created
            or record.created_target
            or record.deleted_target
        ) and not _restore_original(record.staged, replace):
            restored = False
    return restored


def _safe_unlink(path: Path | None) -> None:
    if path is None:
        return
    try:
        path.unlink(missing_ok=True)
    except OSError:
        return


def _cleanup(staged: list[_StagedFile], *, keep_backups: bool = False) -> None:
    for item in staged:
        _safe_unlink(item.temp_path)
        if not keep_backups:
            _safe_unlink(item.backup_path)


def commit_plan_files(  # noqa: C901
    plan: ChangePlan,
    *,
    replace: _REPLACE_TYPE | None = None,
) -> CommitResult:
    """Stage, fsync, and rename all planned file changes with rollback on failure."""
    changes = plan.file_changes
    if not changes:
        return CommitResult()
    seen: set[Path] = set()
    for change in changes:
        if change.path in seen:
            msg = "Multiple changes target the same file."
            raise _commit_error(msg, str(change.document_id))
        seen.add(change.path)
    replace_fn = replace if replace is not None else os.replace
    staged: list[_StagedFile] = []
    applied: list[_AppliedFile] = []
    try:
        staged.extend(_stage_file(change) for change in changes)
    except PbikitError:
        _cleanup(staged)
        raise
    try:
        for item in staged:
            path = item.change.path
            record = _AppliedFile(staged=item)
            applied.append(record)
            if item.existed:
                backup = _unique_sibling(path, ".bak")
                item.backup_path = backup
                replace_fn(path, backup)
                record.backup_created = True
            if item.change.is_deletion:
                record.deleted_target = True
                continue
            if item.temp_path is None:
                msg = "A file edit is missing its staged temporary file."
                raise _commit_error(msg, str(item.change.document_id))
            replace_fn(item.temp_path, path)
            record.replaced = True
            if not item.existed:
                record.created_target = True
    except OSError as exc:
        restored = _rollback(applied, replace_fn)
        _cleanup(staged, keep_backups=not restored)
        document = str(applied[-1].staged.change.document_id) if applied else None
        msg = (
            "Failed to replace a model file during commit; all changes were rolled back."
            if restored
            else "Failed to replace a model file during commit; rollback also failed."
        )
        raise _commit_error(msg, document) from exc
    for item in staged:
        _safe_unlink(item.backup_path)
    for directory in sorted({item.change.path.parent for item in staged}):
        _fsync_directory(directory)
    return CommitResult(changed_files=tuple(change.document_id for change in changes))


commit_plan = commit_plan_files
