"""Contract checks for package identity, release mode, and Python support metadata."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
SEMVER = re.compile(r"(?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+)")
STABLE_CLASSIFIER = "Development Status :: 5 - Production/Stable"
PRE_RELEASE_CLASSIFIERS = {
    "Development Status :: 1 - Planning",
    "Development Status :: 2 - Pre-Alpha",
    "Development Status :: 3 - Alpha",
    "Development Status :: 4 - Beta",
}
PYTHON_CLASSIFIER = re.compile(r"Programming Language :: Python :: (?P<version>\d+\.\d+)")


def _load_pyproject() -> dict[str, Any]:
    loaded = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _supported_python_versions(pyproject: dict[str, Any]) -> set[str]:
    classifiers = pyproject["project"]["classifiers"]
    versions: set[str] = set()
    for classifier in classifiers:
        match = PYTHON_CLASSIFIER.fullmatch(classifier)
        if match is not None:
            versions.add(match.group("version"))
    return versions


def _ci_python_versions() -> set[str]:
    workflow_text = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    workflow = yaml.safe_load(workflow_text)
    assert isinstance(workflow, dict)
    matrix = workflow["jobs"]["tests"]["strategy"]["matrix"]
    return {str(version) for version in matrix["python-version"]}


def _major(version: str) -> int:
    match = SEMVER.fullmatch(version)
    assert match is not None, version
    return int(match.group("major"))


def test_release_version_agrees_with_classifier_and_release_mode() -> None:
    pyproject = _load_pyproject()
    project = pyproject["project"]
    semantic_release = pyproject["tool"]["semantic_release"]

    major = _major(project["version"])

    assert semantic_release["allow_zero_version"] is False
    # With zero versions disallowed the first automated release is 1.0.0, so the
    # package must never claim a 0.x version while the stable classifier is set.
    assert major >= 1, project["version"]
    assert STABLE_CLASSIFIER in project["classifiers"]
    assert PRE_RELEASE_CLASSIFIERS.isdisjoint(project["classifiers"])


def test_python_support_metadata_agrees_with_floor_and_ci_matrix() -> None:
    pyproject = _load_pyproject()
    project = pyproject["project"]

    assert project["requires-python"] == ">=3.14"
    classifier_versions = _supported_python_versions(pyproject)
    assert classifier_versions == {"3.14", "3.15"}
    assert _ci_python_versions() == classifier_versions
    assert (REPO_ROOT / ".python-version").read_text(encoding="utf-8").strip() == "3.14"
    assert pyproject["tool"]["ty"]["environment"]["python-version"] == "3.14"


def test_security_policy_supports_the_released_major_version() -> None:
    pyproject = _load_pyproject()
    major = _major(pyproject["project"]["version"])
    security = (REPO_ROOT / "SECURITY.md").read_text(encoding="utf-8")

    assert f"| {major}.x (latest) | Yes |" in security
    assert "| < 1.0 | No |" in security
    assert "unreleased 0.1.0" not in security
