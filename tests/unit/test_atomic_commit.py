"""Atomic commit staging, permission preservation, and rollback behavior."""

from __future__ import annotations

import os
from hashlib import sha256
from typing import TYPE_CHECKING

import pytest

from pbikit.adapters.tmdl.atomic import commit_plan_files
from pbikit.domain.change_plan import ChangePlan, FileChange, PlannedChange, PlanTarget
from pbikit.domain.values import DocumentId, ObjectName
from pbikit.errors import PbikitError

if TYPE_CHECKING:
    from pathlib import Path


def _plan(changes: tuple[FileChange, ...]) -> ChangePlan:
    return ChangePlan(
        changes=(
            PlannedChange(
                operation="edit",
                target=PlanTarget(kind="table", name=ObjectName("T")),
                files=changes,
            ),
        )
    )


def _change(path: Path, text: str) -> FileChange:
    return FileChange(
        document_id=DocumentId(path.name),
        path=path,
        original_hash=sha256(path.read_bytes()).hexdigest(),
        new_text=text,
        summary="edit",
    )


def test_partial_rename_failure_rolls_back_every_file_byte_identically(tmp_path: Path) -> None:
    first = tmp_path / "A.tmdl"
    second = tmp_path / "B.tmdl"
    first.write_bytes(b"one\n")
    second.write_bytes(b"two\n")
    first.chmod(0o640)
    plan = _plan((_change(first, "ONE\n"), _change(second, "TWO\n")))

    calls = 0

    def flaky_replace(source: Path, target: Path) -> None:
        nonlocal calls
        calls += 1
        if calls == 4:
            msg = "injected rename failure"
            raise OSError(msg)
        source.replace(target)

    with pytest.raises(PbikitError) as excinfo:
        commit_plan_files(plan, replace=flaky_replace)
    assert excinfo.value.code == "io.commit-failed"
    assert first.read_bytes() == b"one\n"
    assert second.read_bytes() == b"two\n"
    assert first.stat().st_mode & 0o777 == 0o640
    assert sorted(path.name for path in tmp_path.iterdir()) == ["A.tmdl", "B.tmdl"]


def test_commit_preserves_permissions_and_writes_bom_and_new_files(tmp_path: Path) -> None:
    existing = tmp_path / "A.tmdl"
    existing.write_text("old\n", encoding="utf-8")
    existing.chmod(0o640)
    new = tmp_path / "B.tmdl"
    change_existing = FileChange(
        document_id=DocumentId("A.tmdl"),
        path=existing,
        original_hash=sha256(existing.read_bytes()).hexdigest(),
        new_text="new\n",
        summary="edit",
        has_bom=True,
    )
    change_new = FileChange(
        document_id=DocumentId("B.tmdl"),
        path=new,
        original_hash=None,
        new_text="created\n",
        summary="create",
    )
    result = commit_plan_files(_plan((change_existing, change_new)))
    assert result.changed_files == (DocumentId("A.tmdl"), DocumentId("B.tmdl"))
    assert existing.read_bytes() == b"\xef\xbb\xbfnew\n"
    assert existing.stat().st_mode & 0o777 == 0o640
    assert new.read_bytes() == b"created\n"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["A.tmdl", "B.tmdl"]


def test_new_file_permissions_follow_process_umask_and_preserve_existing_modes(
    tmp_path: Path,
) -> None:
    existing = tmp_path / "A.tmdl"
    existing.write_text("old\n", encoding="utf-8")
    existing.chmod(0o640)

    new_restrictive = tmp_path / "B.tmdl"
    change_restrictive = FileChange(
        document_id=DocumentId("B.tmdl"),
        path=new_restrictive,
        original_hash=None,
        new_text="restricted\n",
        summary="create",
    )
    original_umask = os.umask(0o077)
    try:
        commit_plan_files(_plan((change_restrictive,)))
    finally:
        os.umask(original_umask)
    assert new_restrictive.stat().st_mode & 0o777 == 0o600

    new_normal = tmp_path / "C.tmdl"
    change_normal = FileChange(
        document_id=DocumentId("C.tmdl"),
        path=new_normal,
        original_hash=None,
        new_text="normal\n",
        summary="create",
    )
    existing_change = _change(existing, "new\n")
    original_umask = os.umask(0o022)
    try:
        commit_plan_files(_plan((change_normal, existing_change)))
    finally:
        os.umask(original_umask)
    assert new_normal.stat().st_mode & 0o777 == 0o644
    assert existing.stat().st_mode & 0o777 == 0o640


def test_deletion_and_edit_commit_rolls_back_on_partial_failure(tmp_path: Path) -> None:
    existing = tmp_path / "A.tmdl"
    removed = tmp_path / "B.tmdl"
    existing.write_bytes(b"old\n")
    removed.write_bytes(b"remove-me\n")
    edit_change = _change(existing, "new\n")
    delete_change = FileChange(
        document_id=DocumentId("B.tmdl"),
        path=removed,
        original_hash=sha256(removed.read_bytes()).hexdigest(),
        new_text="",
        summary="delete",
        is_deletion=True,
    )
    plan = _plan((edit_change, delete_change))

    calls = 0

    def flaky_replace(source: Path, target: Path) -> None:
        nonlocal calls
        calls += 1
        if calls == 3:
            msg = "injected rename failure"
            raise OSError(msg)
        source.replace(target)

    with pytest.raises(PbikitError) as excinfo:
        commit_plan_files(plan, replace=flaky_replace)
    assert excinfo.value.code == "io.commit-failed"
    assert existing.read_bytes() == b"old\n"
    assert removed.read_bytes() == b"remove-me\n"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["A.tmdl", "B.tmdl"]


def test_deletion_commit_removes_file_and_reports_changed_document(tmp_path: Path) -> None:
    removed = tmp_path / "B.tmdl"
    removed.write_bytes(b"remove-me\n")
    delete_change = FileChange(
        document_id=DocumentId("B.tmdl"),
        path=removed,
        original_hash=sha256(removed.read_bytes()).hexdigest(),
        new_text="",
        summary="delete",
        is_deletion=True,
    )
    result = commit_plan_files(_plan((delete_change,)))
    assert result.changed_files == (DocumentId("B.tmdl"),)
    assert not removed.exists()
    assert list(tmp_path.iterdir()) == []
