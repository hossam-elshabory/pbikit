"""Contract checks for CI matrix, release gating, PSR config, and docs wiring."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

import yaml

from pdikit.skills import parse_frontmatter

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
DOCS = REPO_ROOT / "docs"
SKILL_NAMES = (
    "pdikit",
    "pdikit-measure-authoring",
    "pdikit-model-editing",
    "pdikit-model-validation",
)
SHA_PINNED_ACTION = re.compile(r"[^@]+@[0-9a-f]{40}")


def _load_workflow(name: str) -> dict[str, Any]:
    loaded = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _job(workflow: dict[str, Any], name: str) -> dict[str, Any]:
    jobs = workflow["jobs"]
    assert isinstance(jobs, dict)
    job = jobs[name]
    assert isinstance(job, dict)
    return job


def _run_script(job: dict[str, Any]) -> str:
    steps = job["steps"]
    assert isinstance(steps, list)
    return "\n".join(str(step["run"]) for step in steps if isinstance(step, dict) and "run" in step)


def test_ci_tests_job_covers_ubuntu_windows_on_python_314_and_315() -> None:
    workflow = _load_workflow("ci.yml")
    tests = _job(workflow, "tests")
    matrix = tests["strategy"]["matrix"]

    assert set(matrix["os"]) == {"ubuntu-latest", "windows-latest"}
    assert set(matrix["python-version"]) == {"3.14", "3.15"}
    assert "pytest -q" in _run_script(tests)


def test_ci_quality_builds_sdist_and_wheel() -> None:
    workflow = _load_workflow("ci.yml")
    quality = _job(workflow, "quality")
    script = _run_script(quality)

    assert "uv build" in script
    assert "ruff format --check" in script
    assert "ruff check" in script
    assert "ty check" in script


def test_ci_package_smoke_runs_built_wheel_commands_on_both_os() -> None:
    workflow = _load_workflow("ci.yml")
    package = _job(workflow, "package")
    matrix = package["strategy"]["matrix"]
    script = _run_script(package)

    assert package["needs"] == "quality"
    assert set(matrix["os"]) == {"ubuntu-latest", "windows-latest"}
    assert "dist/*.whl" in script
    assert "--version" in script
    assert "skills validate" in script
    assert "model inspect" in script


def test_release_workflow_is_gated_and_smokes_built_wheel_on_both_os() -> None:
    workflow = _load_workflow("release.yml")
    release = _job(workflow, "release")
    smoke = _job(workflow, "smoke")

    assert release["if"] == "vars.PDIKIT_RELEASES_ENABLED == 'true'"
    assert smoke["needs"] == "release"
    assert smoke["if"] == "needs.release.outputs.released == 'true'"
    assert set(smoke["strategy"]["matrix"]["os"]) == {"ubuntu-latest", "windows-latest"}
    script = _run_script(smoke)
    assert "dist/*.whl" in script
    assert "--version" in script
    assert "skills validate" in script
    assert "model inspect" in script


def _load_pyproject() -> dict[str, Any]:
    loaded = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _release_enabled(repository_variable: str | None) -> bool:
    gate = _job(_load_workflow("release.yml"), "release")["if"]
    assert gate == "vars.PDIKIT_RELEASES_ENABLED == 'true'"
    return repository_variable == "true"


def test_release_workflow_is_noop_when_release_variable_is_unset() -> None:
    workflow = _load_workflow("release.yml")
    release = _job(workflow, "release")
    smoke = _job(workflow, "smoke")
    publish = _job(workflow, "publish")

    assert not _release_enabled(None)
    assert not _release_enabled("")
    assert _release_enabled("true")
    assert release["if"] == "vars.PDIKIT_RELEASES_ENABLED == 'true'"
    assert smoke["needs"] == "release"
    assert smoke["if"] == "needs.release.outputs.released == 'true'"
    assert publish["needs"] == ["release", "smoke"]
    assert publish["if"] == "needs.release.outputs.released == 'true'"
    assert workflow["concurrency"]["cancel-in-progress"] is False

    release_text = (WORKFLOWS / "release.yml").read_text(encoding="utf-8")
    trigger_section = release_text.split("jobs:", maxsplit=1)[0]
    assert "branches: [main]" in trigger_section
    assert "tags:" not in trigger_section


def test_all_workflow_actions_are_pinned_by_full_commit_sha() -> None:
    for name in ("ci.yml", "release.yml"):
        workflow = _load_workflow(name)
        for job in workflow["jobs"].values():
            steps = job["steps"]
            assert isinstance(steps, list)
            for step in steps:
                if not isinstance(step, dict) or "uses" not in step:
                    continue
                uses = str(step["uses"])
                assert SHA_PINNED_ACTION.fullmatch(uses), f"{name}: {uses}"


def test_release_workflow_runs_psr_smokes_and_publishes_via_oidc() -> None:
    workflow = _load_workflow("release.yml")
    release = _job(workflow, "release")
    publish = _job(workflow, "publish")

    assert release["permissions"]["contents"] == "write"
    release_steps = release["steps"]
    release_uses = [str(step.get("uses", "")) for step in release_steps]
    assert any(uses.startswith("actions/checkout@") for uses in release_uses)
    assert any(uses.startswith("astral-sh/setup-uv@") for uses in release_uses)
    psr_steps = [
        step
        for step in release_steps
        if str(step.get("uses", "")).startswith("python-semantic-release/python-semantic-release@")
    ]
    assert len(psr_steps) == 1
    psr_inputs = psr_steps[0]["with"]
    assert psr_inputs["git_committer_name"] == "github-actions"
    assert psr_inputs["git_committer_email"] == "actions@users.noreply.github.com"
    assert "git reset --hard" in _run_script(release)

    assert publish["environment"]["name"] == "pypi"
    assert publish["permissions"]["id-token"] == "write"
    assert publish["permissions"]["contents"] == "write"
    publish_steps = publish["steps"]
    pypi_steps = [
        step
        for step in publish_steps
        if str(step.get("uses", "")).startswith("pypa/gh-action-pypi-publish@")
    ]
    assert len(pypi_steps) == 1
    assert "packages-dir" in pypi_steps[0]["with"]
    assert "password" not in pypi_steps[0]["with"]
    assert "token" not in pypi_steps[0]["with"]
    assert any(
        str(step.get("uses", "")).startswith("python-semantic-release/publish-action@")
        for step in publish_steps
    )


def test_psr_configuration_and_skill_version_stamps_match_locked_contract() -> None:
    pyproject = _load_pyproject()
    project = pyproject["project"]
    version = project["version"]
    semantic_release = pyproject["tool"]["semantic_release"]

    assert version == "0.1.0"
    assert project["requires-python"] == ">=3.14"
    assert project["license"] == "MIT"
    assert project["scripts"] == {"pdikit": "pdikit.cli:main"}
    assert "Development Status :: 5 - Production/Stable" in project["classifiers"]
    assert project["dependencies"] == [
        "click>=8.5,<9",
        "rich>=15,<16",
        "pydantic>=2.14,<3",
        "structlog>=26.1,<27",
        "pyyaml>=6.0,<7",
    ]
    assert pyproject["build-system"]["requires"] == ["uv_build>=0.14,<0.15"]

    assert semantic_release["commit_parser"] == "conventional"
    assert semantic_release["tag_format"] == "v{version}"
    assert semantic_release["allow_zero_version"] is False
    assert semantic_release["version_toml"] == ["pyproject.toml:project.version"]
    expected_version_variables = [
        f"src/pdikit/skills/{name}/SKILL.md:metadata.pdikit.{field}:nf"
        for name in SKILL_NAMES
        for field in ("skill-version", "min-cli-version")
    ]
    assert semantic_release["version_variables"] == expected_version_variables
    assert semantic_release["build_command"] == (
        'uv lock --upgrade-package "$PACKAGE_NAME" && git add uv.lock && uv build'
    )
    assert semantic_release["commit_parser_options"]["parse_squash_commits"] is True
    assert semantic_release["commit_parser_options"]["ignore_merge_commits"] is True
    assert semantic_release["changelog"]["mode"] == "update"
    assert semantic_release["changelog"]["default_templates"]["changelog_file"] == ("CHANGELOG.md")
    assert semantic_release["remote"]["type"] == "github"

    for name in SKILL_NAMES:
        skill_text = (REPO_ROOT / "src" / "pdikit" / "skills" / name / "SKILL.md").read_text(
            encoding="utf-8"
        )
        parsed = parse_frontmatter(skill_text)
        assert parsed.issues == ()
        assert parsed.model is not None
        assert parsed.model.metadata == {
            "pdikit.skill-version": version,
            "pdikit.min-cli-version": version,
        }


def test_required_docs_and_adrs_are_complete_against_the_spec() -> None:
    required_files = (
        "README.md",
        "CONTRIBUTING.md",
        "SECURITY.md",
        "CHANGELOG.md",
        "GLOSSARY.md",
        "LICENSE",
        "docs/adr/0001-lossless-tmdl-document-edits.md",
        "docs/adr/0002-two-narrow-ports-and-tmdl-local-store.md",
        "docs/agent-evaluation.md",
        "docs/release-gate.md",
    )
    for relative in required_files:
        path = REPO_ROOT / relative
        assert path.is_file(), relative
        assert path.read_text(encoding="utf-8").strip(), relative

    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    for fragment in (
        "uv tool install pdikit",
        "pdikit model inspect",
        "pdikit skills install --all",
        "Scope and non-goals",
        "Agent skills",
        "schema_version: 1",
    ):
        assert fragment in readme, fragment

    contributing = (REPO_ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    for fragment in (
        "uv sync --locked --group dev",
        "Conventional Commits",
        "squash-only",
        "PDIKIT_RELEASES_ENABLED",
        "Trusted Publishing",
        "prek",
    ):
        assert fragment in contributing, fragment

    security = (REPO_ROOT / "SECURITY.md").read_text(encoding="utf-8")
    for fragment in (
        "Supported versions",
        "private vulnerability reporting",
        "pip-audit",
        "weekly",
    ):
        assert fragment in security, fragment

    changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "python-semantic-release" in changelog

    glossary = (REPO_ROOT / "GLOSSARY.md").read_text(encoding="utf-8")
    for term in ("Semantic model", "Change plan", "Router skill", "ModelStore"):
        assert term in glossary, term

    license_text = (REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
    assert license_text.startswith("MIT License")

    adr1 = (DOCS / "adr" / "0001-lossless-tmdl-document-edits.md").read_text(encoding="utf-8")
    adr2 = (DOCS / "adr" / "0002-two-narrow-ports-and-tmdl-local-store.md").read_text(
        encoding="utf-8"
    )
    assert "lossless" in adr1.lower()
    assert "ModelStore" in adr1 or "ModelStore" in adr2
    assert "DaxAnalyzer" in adr2


def test_scripted_agent_evaluation_results_are_recorded() -> None:
    evaluation = (DOCS / "agent-evaluation.md").read_text(encoding="utf-8")

    for fragment in (
        "Add measure",
        "Fix broken reference",
        "Add relationship",
        "PASS",
        "measure add",
        "measure update",
        "relationship add",
        "dax.reference.unknown-table",
    ):
        assert fragment in evaluation, fragment


def test_release_gate_checklist_has_no_open_items() -> None:
    gate = (DOCS / "release-gate.md").read_text(encoding="utf-8")
    checklist = [
        line.strip()
        for line in gate.splitlines()
        if line.lstrip().startswith(("- [ ]", "- [x]", "- [X]"))
    ]

    assert checklist
    assert all(line.startswith("- [x]") for line in checklist)
    assert "PDIKIT_RELEASES_ENABLED" in gate
    assert "1.0.0" in gate
