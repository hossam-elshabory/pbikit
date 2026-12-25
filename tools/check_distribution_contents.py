"""Validate built wheel and source-distribution contents."""

from __future__ import annotations

import argparse
import sys
import tarfile
import zipfile
from pathlib import Path
from typing import NoReturn

REQUIRED_WHEEL_FILES = frozenset(
    {
        "pbikit/__init__.py",
        "pbikit/py.typed",
        "pbikit/skills/pbikit/SKILL.md",
        "pbikit/skills/pbikit-measure-authoring/SKILL.md",
        "pbikit/skills/pbikit-model-editing/SKILL.md",
        "pbikit/skills/pbikit-model-validation/SKILL.md",
    }
)


def _fail(message: str) -> NoReturn:
    sys.stderr.write(f"error: {message}\n")
    raise SystemExit(1)


def _validate_wheel(wheel: Path) -> int:
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
    missing = sorted(REQUIRED_WHEEL_FILES - names)
    if missing:
        _fail(f"wheel missing required files: {missing}")
    if not any(name.endswith("/LICENSE") or name == "LICENSE" for name in names):
        _fail("wheel missing LICENSE")
    if not any(name.endswith(".dist-info/METADATA") for name in names):
        _fail("wheel missing METADATA")
    return len(names)


def _validate_sdist(sdist: Path, assets_root: Path) -> int:
    with tarfile.open(sdist, "r:gz") as archive:
        names = {member.name for member in archive.getmembers() if member.isfile()}
    asset_files = sorted(path for path in assets_root.rglob("*") if path.is_file())
    if not asset_files:
        _fail(f"no image assets found under {assets_root}")
    missing = [
        path.relative_to(assets_root).as_posix()
        for path in asset_files
        if not any(
            name == f"assets/{path.relative_to(assets_root).as_posix()}"
            or name.endswith(f"/assets/{path.relative_to(assets_root).as_posix()}")
            for name in names
        )
    ]
    if missing:
        _fail(f"sdist missing image assets: {missing}")
    return len(names)


def main(argv: list[str] | None = None) -> int:
    """Validate one wheel and one sdist in a distribution directory."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist_dir", nargs="?", type=Path, default=Path("dist"))
    parser.add_argument("--assets", type=Path, default=Path("assets"))
    args = parser.parse_args(argv)
    dist_dir = Path(args.dist_dir)
    assets_root = Path(args.assets)
    wheels = sorted(dist_dir.glob("*.whl"))
    if len(wheels) != 1:
        _fail(f"expected one wheel, found {len(wheels)}")
    sdists = sorted(dist_dir.glob("*.tar.gz"))
    if len(sdists) != 1:
        _fail(f"expected one sdist, found {len(sdists)}")
    wheel_count = _validate_wheel(wheels[0])
    sdist_count = _validate_sdist(sdists[0], assets_root)
    sys.stdout.write(
        f"validated {wheels[0].name} ({wheel_count} entries) and "
        f"{sdists[0].name} ({sdist_count} entries)\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
