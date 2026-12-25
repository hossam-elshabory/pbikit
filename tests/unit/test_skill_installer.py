"""Bundled skill loading failure behavior through the resource seam."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

import pbikit.skills.installer as installer_module
from pbikit.errors import PbikitError
from pbikit.skills import load_bundled_skills

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


def test_load_bundled_skills_rejects_non_utf8_bundled_skill(
    tmp_path: Path,
    use_bundled_root: Callable[..., None],
) -> None:
    bundled_root = tmp_path / "bundled"
    skill_root = bundled_root / "pbikit"
    skill_root.mkdir(parents=True)
    (skill_root / "SKILL.md").write_bytes(b"\xff\xfe invalid")
    use_bundled_root(installer_module, bundled_root)

    with pytest.raises(PbikitError) as exc_info:
        load_bundled_skills(("pbikit",))

    error = exc_info.value
    assert error.code == "skills.validation-failed"
    assert error.message == "Bundled skill 'pbikit' contains a non-UTF-8 file."
    assert error.details == {"skill": "pbikit"}


def test_load_bundled_skills_rejects_empty_bundled_skill_directory(
    tmp_path: Path,
    use_bundled_root: Callable[..., None],
) -> None:
    bundled_root = tmp_path / "bundled"
    (bundled_root / "pbikit").mkdir(parents=True)
    use_bundled_root(installer_module, bundled_root)

    with pytest.raises(PbikitError) as exc_info:
        load_bundled_skills(("pbikit",))

    error = exc_info.value
    assert error.code == "skills.validation-failed"
    assert error.message == "Bundled skill 'pbikit' contains no Markdown files."
    assert error.details == {"skill": "pbikit"}
