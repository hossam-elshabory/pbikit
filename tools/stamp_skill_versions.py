"""Stamp the bundled skill metadata versions with the release version.

python-semantic-release cannot stamp the YAML frontmatter of the bundled skills
through ``version_variables``: its pattern declaration escapes the variable name
literally and lets the optional type-annotation group span lines, so only one of
the two adjacent ``pbikit.*`` stamps would ever be rewritten. The release
``build_command`` therefore runs this script after the version declarations are
applied and stages the rewritten files for the release commit.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILLS_DIR = Path("src") / "pbikit" / "skills"
STAMP_FIELDS = ("pbikit.skill-version", "pbikit.min-cli-version")
STAMP_LINE = re.compile(
    r'^(?P<prefix>  pbikit\.(?:skill-version|min-cli-version): ")(?P<version>[^"]+)(?P<suffix>")$',
    re.MULTILINE,
)


class StampError(Exception):
    """Raised when the release version or a bundled skill stamp cannot be resolved."""


def resolve_version(root: Path) -> str:
    """Return the release version from ``NEW_VERSION`` or ``pyproject.toml``."""
    env_version = os.environ.get("NEW_VERSION", "").strip()
    if env_version:
        return env_version
    pyproject_path = root / "pyproject.toml"
    if not pyproject_path.is_file():
        msg = f"missing {pyproject_path} and NEW_VERSION is not set"
        raise StampError(msg)
    pyproject = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    project = pyproject.get("project")
    version = project.get("version") if isinstance(project, dict) else None
    if not isinstance(version, str) or not version:
        msg = f"missing project.version in {pyproject_path}"
        raise StampError(msg)
    return version


def bundled_skill_files(root: Path) -> tuple[Path, ...]:
    """Return every bundled ``SKILL.md`` file under ``root``."""
    files = tuple(sorted((root / SKILLS_DIR).glob("*/SKILL.md")))
    if not files:
        msg = f"no bundled skills found under {root / SKILLS_DIR}"
        raise StampError(msg)
    return files


def stamp_skill_text(path: Path, original: str, version: str) -> str:
    """Return one ``SKILL.md`` with both version stamps replaced by ``version``."""
    updated, replaced = STAMP_LINE.subn(
        lambda match: f"{match.group('prefix')}{version}{match.group('suffix')}",
        original,
    )
    if replaced != len(STAMP_FIELDS):
        msg = (
            f"expected {len(STAMP_FIELDS)} version stamps in {path}, found {replaced}; "
            "refusing to stamp"
        )
        raise StampError(msg)
    return updated


def main(argv: list[str] | None = None) -> int:
    """Stamp every bundled skill and report the files that changed."""
    parser = argparse.ArgumentParser(description="Stamp bundled skill metadata versions.")
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    args = parser.parse_args(argv)
    root = Path(args.root)

    try:
        version = resolve_version(root)
        skill_files = bundled_skill_files(root)
        rewritten: list[tuple[Path, str, str]] = []
        for path in skill_files:
            original = path.read_text(encoding="utf-8")
            rewritten.append((path, original, stamp_skill_text(path, original, version)))
    except StampError as error:
        sys.stderr.write(f"error: {error}\n")
        return 1

    changed = 0
    for path, original, updated in rewritten:
        if updated == original:
            continue
        path.write_text(updated, encoding="utf-8")
        changed += 1
        sys.stdout.write(f"stamped {path.relative_to(root).as_posix()} at {version}\n")
    sys.stdout.write(
        f"skill versions at {version}: {changed} of {len(skill_files)} files updated\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
