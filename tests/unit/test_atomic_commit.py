"""Atomic commit staging, permission preservation, and rollback behavior."""

from __future__ import annotations

import os
import sys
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


@pytest.mark.skipif(
    sys.platform == "win32", reason="POSIX file permissions are not available on Windows"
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


@pytest.mark.skipif(
    sys.platform == "win32", reason="POSIX file permissions are not available on Windows"
)
def test_commit_preserves_permissions_and_writes_bom_and_new_files(tmp_path: Path) -> None:
    existing = tmp_path / "A.tmdl"
    existing.write_text("old\n", encoding="utf-8", newline="\n")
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


@pytest.mark.skipif(
    sys.platform == "win32", reason="POSIX file permissions are not available on Windows"
)
@pytest.mark.parametrize(
    ("umask_value", "expected_mode"),
    [(0o077, 0o600), (0o027, 0o640), (0o022, 0o644)],
)
def test_new_file_permissions_follow_process_umask(
    tmp_path: Path,
    umask_value: int,
    expected_mode: int,
) -> None:
    new = tmp_path / "B.tmdl"
    change_new = FileChange(
        document_id=DocumentId("B.tmdl"),
        path=new,
        original_hash=None,
        new_text="created\n",
        summary="create",
    )
    original_umask = os.umask(umask_value)
    try:
        commit_plan_files(_plan((change_new,)), replace=os.replace)
    finally:
        os.umask(original_umask)
    assert new.stat().st_mode & 0o777 == expected_mode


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


def test_missing_target_directory_fails_staging_and_cleans_up_staged_files(
    tmp_path: Path,
) -> None:
    first = tmp_path / "A.tmdl"
    first.write_bytes(b"one\n")
    missing = tmp_path / "missing" / "B.tmdl"
    existing_change = _change(first, "ONE\n")
    missing_change = FileChange(
        document_id=DocumentId("missing/B.tmdl"),
        path=missing,
        original_hash=None,
        new_text="created\n",
        summary="create",
    )

    with pytest.raises(PbikitError) as excinfo:
        commit_plan_files(_plan((existing_change, missing_change)))

    assert excinfo.value.code == "io.write-failed"
    assert first.read_bytes() == b"one\n"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["A.tmdl"]


def test_new_file_change_targeting_existing_file_is_rejected(tmp_path: Path) -> None:
    existing = tmp_path / "A.tmdl"
    existing.write_bytes(b"one\n")
    change = FileChange(
        document_id=DocumentId("A.tmdl"),
        path=existing,
        original_hash=None,
        new_text="new\n",
        summary="create",
    )

    with pytest.raises(PbikitError) as excinfo:
        commit_plan_files(_plan((change,)))

    assert excinfo.value.code == "io.commit-failed"
    assert existing.read_bytes() == b"one\n"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["A.tmdl"]


def test_hash_mismatch_rejects_stale_change_and_leaves_file_unchanged(
    tmp_path: Path,
) -> None:
    existing = tmp_path / "A.tmdl"
    existing.write_bytes(b"one\n")
    change = FileChange(
        document_id=DocumentId("A.tmdl"),
        path=existing,
        original_hash=sha256(b"stale\n").hexdigest(),
        new_text="new\n",
        summary="edit",
    )

    with pytest.raises(PbikitError) as excinfo:
        commit_plan_files(_plan((change,)))

    assert excinfo.value.code == "io.commit-failed"
    assert existing.read_bytes() == b"one\n"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["A.tmdl"]


def test_deletion_of_missing_file_is_rejected(tmp_path: Path) -> None:
    missing = tmp_path / "B.tmdl"
    change = FileChange(
        document_id=DocumentId("B.tmdl"),
        path=missing,
        original_hash=sha256(b"never\n").hexdigest(),
        new_text="",
        summary="delete",
        is_deletion=True,
    )

    with pytest.raises(PbikitError) as excinfo:
        commit_plan_files(_plan((change,)))

    assert excinfo.value.code == "io.commit-failed"
    assert list(tmp_path.iterdir()) == []


def test_duplicate_target_paths_are_rejected_before_staging(tmp_path: Path) -> None:
    existing = tmp_path / "A.tmdl"
    existing.write_bytes(b"one\n")
    change = _change(existing, "ONE\n")

    with pytest.raises(PbikitError) as excinfo:
        commit_plan_files(_plan((change, change)))

    assert excinfo.value.code == "io.commit-failed"
    assert "same file" in excinfo.value.message
    assert existing.read_bytes() == b"one\n"


def test_rollback_failure_is_reported_and_keeps_the_original_backup(tmp_path: Path) -> None:
    first = tmp_path / "A.tmdl"
    second = tmp_path / "B.tmdl"
    first.write_bytes(b"one\n")
    second.write_bytes(b"two\n")
    plan = _plan((_change(first, "ONE\n"), _change(second, "TWO\n")))

    def failing_replace(source: Path, target: Path) -> None:
        if target == second and source != second:
            msg = "injected rename failure"
            raise OSError(msg)
        source.replace(target)

    with pytest.raises(PbikitError) as excinfo:
        commit_plan_files(plan, replace=failing_replace)

    assert excinfo.value.code == "io.commit-failed"
    assert "rollback also failed" in excinfo.value.message
    assert first.read_bytes() == b"one\n"
    backups = sorted(path for path in tmp_path.iterdir() if path.name.endswith(".bak"))
    assert len(backups) == 1
    assert backups[0].read_bytes() == b"two\n"
