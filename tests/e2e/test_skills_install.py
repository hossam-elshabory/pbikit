"""End-to-end behavior for ``pbikit skills install``."""

from __future__ import annotations

import json
from contextlib import contextmanager
from importlib.resources import as_file, files
from pathlib import Path
from typing import TYPE_CHECKING

from click.testing import CliRunner

import pbikit.skills.installer as installer_module
from pbikit.cli import cli
from pbikit.skills import BUNDLED_SKILL_NAMES

if TYPE_CHECKING:
    from collections.abc import Generator

    import pytest


def _bundled_files(skill: str) -> dict[str, bytes]:
    with as_file(files("pbikit.skills").joinpath(skill)) as root:
        skill_root = Path(root)
        return {
            path.relative_to(skill_root).as_posix(): path.read_bytes()
            for path in sorted(skill_root.rglob("*"))
            if path.is_file()
        }


def _tree(root: Path) -> dict[str, bytes]:
    if not root.exists():
        return {}
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_skills_install_single_skill_copies_complete_directory_to_default_target(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(cli, ("skills", "install", "pbikit", "--json"))

    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["command"] == "skills install"
    data = payload["data"]
    assert data["applied"] is True
    installed = tmp_path / ".agents" / "skills" / "pbikit"
    assert _tree(installed) == _bundled_files("pbikit")
    assert len(data["changed_files"]) == len(_bundled_files("pbikit"))
    assert data["plan"]["changes"][0]["target"] == {
        "kind": "skill",
        "name": "pbikit",
        "table": None,
    }
    assert not (tmp_path / ".agents" / "skills" / "pbikit-model-editing").exists()


def test_skills_install_multiple_skills_into_custom_target(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "custom" / "skills"

    result = CliRunner().invoke(
        cli,
        (
            "skills",
            "install",
            "pbikit-model-editing",
            "pbikit",
            "--target",
            str(target),
            "--json",
        ),
    )

    assert result.exit_code == 0, result.output
    assert _tree(target / "pbikit") == _bundled_files("pbikit")
    assert _tree(target / "pbikit-model-editing") == _bundled_files("pbikit-model-editing")
    assert not (target / "pbikit-measure-authoring").exists()


def test_skills_install_all_skills(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(cli, ("skills", "install", "--all", "--json"))

    assert result.exit_code == 0, result.output
    target = tmp_path / ".agents" / "skills"
    assert sorted(path.name for path in target.iterdir()) == sorted(BUNDLED_SKILL_NAMES)
    for skill in BUNDLED_SKILL_NAMES:
        assert _tree(target / skill) == _bundled_files(skill)


def test_skills_install_conflicting_content_fails_without_force(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    target = tmp_path / ".agents" / "skills"
    existing = target / "pbikit"
    existing.mkdir(parents=True)
    (existing / "SKILL.md").write_text("locally edited\n", encoding="utf-8")
    before = _tree(target)

    result = CliRunner().invoke(cli, ("skills", "install", "pbikit", "--json"))

    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "skills.install-conflict"
    assert _tree(target) == before


def test_skills_install_force_replaces_conflicting_content(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    target = tmp_path / ".agents" / "skills"
    existing = target / "pbikit"
    existing.mkdir(parents=True)
    (existing / "SKILL.md").write_text("locally edited\n", encoding="utf-8")
    stale = existing / "references" / "stale.md"
    stale.parent.mkdir(parents=True)
    stale.write_text("stale\n", encoding="utf-8")
    unrelated = target / "other-skill"
    unrelated.mkdir()
    (unrelated / "SKILL.md").write_text("keep\n", encoding="utf-8")

    result = CliRunner().invoke(cli, ("skills", "install", "pbikit", "--force", "--json"))

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["applied"] is True
    assert _tree(existing) == _bundled_files("pbikit")
    assert (unrelated / "SKILL.md").read_text(encoding="utf-8") == "keep\n"


def test_skills_install_identical_content_is_idempotent_noop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    first = runner.invoke(cli, ("skills", "install", "pbikit", "--json"))
    assert first.exit_code == 0, first.output
    target = tmp_path / ".agents" / "skills"
    before = _tree(target)
    mtimes = {path: path.stat().st_mtime_ns for path in target.rglob("*") if path.is_file()}

    second = runner.invoke(cli, ("skills", "install", "pbikit", "--json"))

    assert second.exit_code == 0, second.output
    payload = json.loads(second.stdout)
    assert payload["ok"] is True
    assert payload["data"]["applied"] is False
    assert payload["data"]["changed_files"] == []
    assert payload["data"]["plan"]["changes"] == []
    assert _tree(target) == before
    assert {path: path.stat().st_mtime_ns for path in target.rglob("*") if path.is_file()} == mtimes


def test_skills_install_rejects_unknown_bundled_skill_name(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(cli, ("skills", "install", "not-a-skill", "--json"))

    assert result.exit_code == 2
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "skills.unknown-skill"
    assert "not-a-skill" in payload["error"]["message"]
    assert not (tmp_path / ".agents").exists()


def test_skills_install_dry_run_returns_plan_without_any_filesystem_writes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "fresh" / "target"
    before = _tree(tmp_path)

    result = CliRunner().invoke(
        cli,
        (
            "skills",
            "install",
            "--all",
            "--target",
            str(target),
            "--dry-run",
            "--json",
        ),
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    data = payload["data"]
    assert data["applied"] is False
    assert data["changed_files"] == []
    assert len(data["plan"]["changes"]) == len(BUNDLED_SKILL_NAMES)
    assert _tree(tmp_path) == before
    assert not target.exists()
    assert not (tmp_path / "fresh").exists()


def test_skills_install_requires_a_skill_selection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(cli, ("skills", "install", "--json"))

    assert result.exit_code == 2
    assert json.loads(result.stdout)["error"]["code"] == "cli.usage.missing-option"
    assert not (tmp_path / ".agents").exists()


def test_skills_install_rejects_names_combined_with_all(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(cli, ("skills", "install", "pbikit", "--all", "--json"))

    assert result.exit_code == 2
    assert json.loads(result.stdout)["error"]["code"] == "cli.usage.conflicting-options"
    assert not (tmp_path / ".agents").exists()


def test_skills_install_conflict_leaves_other_selected_skills_unwritten(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    target = tmp_path / ".agents" / "skills"
    existing = target / "pbikit"
    existing.mkdir(parents=True)
    (existing / "SKILL.md").write_text("locally edited\n", encoding="utf-8")
    before = _tree(target)

    result = CliRunner().invoke(
        cli,
        ("skills", "install", "pbikit-model-validation", "pbikit", "--json"),
    )

    assert result.exit_code == 1
    assert json.loads(result.stdout)["error"]["code"] == "skills.install-conflict"
    assert _tree(target) == before
    assert not (target / "pbikit-model-validation").exists()


def test_skills_install_force_replaces_non_directory_skill_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    target = tmp_path / ".agents" / "skills"
    target.mkdir(parents=True)
    (target / "pbikit").write_text("not a directory\n", encoding="utf-8")

    result = CliRunner().invoke(cli, ("skills", "install", "pbikit", "--force", "--json"))

    assert result.exit_code == 0, result.output
    assert _tree(target / "pbikit") == _bundled_files("pbikit")


def test_skills_install_human_prints_plan_and_applied_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(cli, ("skills", "install", "pbikit"))

    assert result.exit_code == 0, result.output
    assert result.stderr == ""
    assert "Plan: install skill 'pbikit'" in result.stdout
    assert "pbikit/SKILL.md: Install SKILL.md" in result.stdout
    assert "Applied: pbikit/SKILL.md, pbikit/references/contract.md" in result.stdout
    assert _tree(tmp_path / ".agents" / "skills" / "pbikit") == _bundled_files("pbikit")


def test_skills_install_conflict_human_prints_error_on_stderr(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    existing = tmp_path / ".agents" / "skills" / "pbikit"
    existing.mkdir(parents=True)
    (existing / "SKILL.md").write_text("locally edited\n", encoding="utf-8")

    result = CliRunner().invoke(cli, ("skills", "install", "pbikit"))

    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr.startswith("error[skills.install-conflict]: ")


def test_skills_install_fails_cleanly_when_target_path_is_a_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    blocking_file = tmp_path / "skills"
    blocking_file.write_text("not a directory\n", encoding="utf-8")
    target = blocking_file / "nested"

    result = CliRunner().invoke(
        cli,
        ("skills", "install", "pbikit", "--target", str(target), "--json"),
    )

    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "io.write-failed"
    assert blocking_file.read_text(encoding="utf-8") == "not a directory\n"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["skills"]


def test_skills_install_force_fails_when_existing_content_blocks_a_needed_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    target = tmp_path / ".agents" / "skills"
    existing = target / "pbikit"
    existing.mkdir(parents=True)
    (existing / "references").write_text("not a directory\n", encoding="utf-8")
    before = _tree(target)

    result = CliRunner().invoke(cli, ("skills", "install", "pbikit", "--force", "--json"))

    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "io.write-failed"
    assert _tree(target) == before


def test_skills_install_reports_unreadable_existing_skill(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    target = tmp_path / ".agents" / "skills"
    existing_file = target / "pbikit" / "SKILL.md"
    existing_file.parent.mkdir(parents=True)
    existing_file.write_text("locally edited\n", encoding="utf-8")
    original_read_bytes = Path.read_bytes

    def deny_read(self: Path) -> bytes:
        if self == existing_file:
            msg = "permission denied"
            raise PermissionError(msg)
        return original_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", deny_read)

    result = CliRunner().invoke(cli, ("skills", "install", "pbikit", "--json"))

    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "io.read-failed"
    assert payload["error"]["message"] == ("Installed skill 'pbikit' could not be read.")
    assert payload["error"]["details"] == {"skill": "pbikit"}
    assert existing_file.read_text(encoding="utf-8") == "locally edited\n"


def test_skills_install_rejects_non_utf8_bundled_skill(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bundled_root = tmp_path / "bundled"
    skill_root = bundled_root / "pbikit"
    skill_root.mkdir(parents=True)
    (skill_root / "SKILL.md").write_bytes(b"\xff\xfe invalid")

    @contextmanager
    def fake_bundled_root() -> Generator[Path]:
        yield bundled_root

    monkeypatch.setattr(installer_module, "_bundled_skills_root", fake_bundled_root)

    result = CliRunner().invoke(cli, ("skills", "install", "pbikit", "--json"))

    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "skills.validation-failed"
    assert payload["error"]["message"] == ("Bundled skill 'pbikit' contains a non-UTF-8 file.")
    assert payload["error"]["details"] == {"skill": "pbikit"}


def test_skills_install_rejects_empty_bundled_skill_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bundled_root = tmp_path / "bundled"
    (bundled_root / "pbikit").mkdir(parents=True)

    @contextmanager
    def fake_bundled_root() -> Generator[Path]:
        yield bundled_root

    monkeypatch.setattr(installer_module, "_bundled_skills_root", fake_bundled_root)

    result = CliRunner().invoke(cli, ("skills", "install", "pbikit", "--json"))

    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "skills.validation-failed"
    assert payload["error"]["message"] == ("Bundled skill 'pbikit' contains no Markdown files.")
    assert payload["error"]["details"] == {"skill": "pbikit"}
