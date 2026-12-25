"""Package version resolution tests."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SOURCE_PACKAGE = REPO_ROOT / "src" / "pbikit"
FALLBACK_VERSION = "0.0.0+unknown"


def test_package_import_without_installed_metadata_uses_the_fallback_version(
    tmp_path: Path,
) -> None:
    source_tree = tmp_path / "pbikit"
    source_tree.mkdir()
    shutil.copy(SOURCE_PACKAGE / "__init__.py", source_tree / "__init__.py")

    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"}
    }
    env["PYTHONPATH"] = str(tmp_path)

    result = subprocess.run(
        [sys.executable, "-S", "-c", "import pbikit; print(pbikit.__version__)"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        cwd=tmp_path,
        env=env,
        timeout=60,
    )

    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert result.stdout.strip() == FALLBACK_VERSION
