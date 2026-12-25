"""Contract checks for CI matrix, release gating, PSR config, and docs wiring."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
from pathlib import Path
from typing import Any

import yaml

import pbikit
from pbikit.skills import parse_frontmatter

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
DOCS = REPO_ROOT / "docs"
STAMP_SCRIPT = REPO_ROOT / "tools" / "stamp_skill_versions.py"
DISTRIBUTION_CHECK_SCRIPT = REPO_ROOT / "tools" / "check_distribution_contents.py"
DISTRIBUTION_CHECK_COMMAND = "python tools/check_distribution_contents.py dist"
PRERELEASE_DIST_ARTIFACT = "dist-prerelease"
RELEASE_DIST_ARTIFACT = "dist"
SKILL_NAMES = (
    "pbikit",
    "pbikit-measure-authoring",
    "pbikit-model-editing",
    "pbikit-model-validation",
)
SHA_PINNED_ACTION = re.compile(r"[^@]+@[0-9a-f]{40}")
DEPENDENCY_AUDIT_COMMAND = "uv run pip-audit"
QUALITY_COMMANDS = (
    "uv sync --locked --group dev",
    "uv lock --check",
    "ruff format --check",
    "ruff check",
    "ty check",
    DEPENDENCY_AUDIT_COMMAND,
    "uv build",
)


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


def test_ci_tests_job_covers_ubuntu_windows_on_python_312_313_and_314() -> None:
    workflow = _load_workflow("ci.yml")
    tests = _job(workflow, "tests")
    matrix = tests["strategy"]["matrix"]

    assert set(matrix["os"]) == {"ubuntu-latest", "windows-latest"}
    assert set(matrix["python-version"]) == {"3.12", "3.13", "3.14"}
    assert "pytest -q" in _run_script(tests)


def test_ci_quality_builds_sdist_and_wheel() -> None:
    workflow = _load_workflow("ci.yml")
    quality = _job(workflow, "quality")
    script = _run_script(quality)

    assert "uv build" in script
    assert "ruff format --check" in script
    assert "ruff check" in script
    assert "ty check" in script


def test_ci_tests_job_gates_core_module_coverage() -> None:
    workflow = _load_workflow("ci.yml")
    tests = _job(workflow, "tests")
    threshold = _coverage_threshold()
    script = _run_script(tests)

    assert "--cov=pbikit" in script
    assert f"--cov-fail-under={threshold}" in script


def test_ci_package_smoke_runs_built_wheel_commands_on_both_os() -> None:
    workflow = _load_workflow("ci.yml")
    package = _job(workflow, "package")
    matrix = package["strategy"]["matrix"]
    script = _run_script(package)

    assert package["needs"] == "quality"
    assert set(matrix["os"]) == {"ubuntu-latest", "windows-latest"}
    assert "dist/*.whl" in script
    assert "--version" in script
    assert "importlib.metadata" in script
    assert "version mismatch" in script
    assert "skills validate" in script
    assert "model inspect" in script
    assert 'payload["ok"] is True' in script


def test_release_workflow_smokes_built_wheel_before_release_on_both_os() -> None:
    workflow = _load_workflow("release.yml")
    release = _job(workflow, "release")
    smoke = _job(workflow, "smoke")
    verify_quality = _job(workflow, "verify-quality")

    assert smoke["needs"] == "verify-quality"
    assert "if" not in smoke
    assert set(smoke["strategy"]["matrix"]["os"]) == {"ubuntu-latest", "windows-latest"}
    assert any(
        str(step.get("uses", "")).startswith("actions/upload-artifact@")
        for step in verify_quality["steps"]
    )
    assert any(
        str(step.get("uses", "")).startswith("actions/download-artifact@")
        for step in smoke["steps"]
    )
    assert "smoke" in release["needs"]
    script = _run_script(smoke)
    assert "dist/*.whl" in script
    assert "--version" in script
    assert "importlib.metadata" in script
    assert "version mismatch" in script
    assert "skills validate" in script
    assert "model inspect" in script
    assert 'payload["ok"] is True' in script


def _artifact_step(job: dict[str, Any], action_prefix: str) -> dict[str, Any]:
    steps = job["steps"]
    assert isinstance(steps, list)
    matches = [
        step
        for step in steps
        if isinstance(step, dict) and str(step.get("uses", "")).startswith(action_prefix)
    ]
    assert len(matches) == 1, matches
    return matches[0]


def test_release_workflow_artifact_names_are_unique_and_routed_to_the_right_jobs() -> None:
    workflow = _load_workflow("release.yml")
    upload_names: list[str] = []
    for job in workflow["jobs"].values():
        for step in job["steps"]:
            if not isinstance(step, dict):
                continue
            if str(step.get("uses", "")).startswith("actions/upload-artifact@"):
                upload_names.append(str(step["with"]["name"]))

    assert len(upload_names) == len(set(upload_names)), upload_names
    assert set(upload_names) == {PRERELEASE_DIST_ARTIFACT, RELEASE_DIST_ARTIFACT}

    verify_quality = _job(workflow, "verify-quality")
    smoke = _job(workflow, "smoke")
    release = _job(workflow, "release")
    testpypi = _job(workflow, "testpypi")
    publish = _job(workflow, "publish")

    quality_upload = _artifact_step(verify_quality, "actions/upload-artifact@")
    assert quality_upload["with"]["name"] == PRERELEASE_DIST_ARTIFACT

    release_upload = _artifact_step(release, "actions/upload-artifact@")
    assert release_upload["with"]["name"] == RELEASE_DIST_ARTIFACT

    smoke_download = _artifact_step(smoke, "actions/download-artifact@")
    assert smoke_download["with"]["name"] == PRERELEASE_DIST_ARTIFACT
    assert smoke_download["with"]["path"] == "dist"
    assert "dist/*.whl" in _run_script(smoke)

    testpypi_download = _artifact_step(testpypi, "actions/download-artifact@")
    assert testpypi_download["with"]["name"] == RELEASE_DIST_ARTIFACT

    publish_download = _artifact_step(publish, "actions/download-artifact@")
    assert publish_download["with"]["name"] == RELEASE_DIST_ARTIFACT


def test_release_workflow_gates_semantic_release_on_quality_and_tests() -> None:
    workflow = _load_workflow("release.yml")
    release = _job(workflow, "release")
    verify_quality = _job(workflow, "verify-quality")
    verify_tests = _job(workflow, "verify-tests")

    assert set(release["needs"]) == {"verify-quality", "verify-tests", "smoke"}

    quality_script = _run_script(verify_quality)
    for command in QUALITY_COMMANDS:
        assert command in quality_script, command

    tests_script = _run_script(verify_tests)
    matrix = verify_tests["strategy"]["matrix"]
    assert set(matrix["os"]) == {"ubuntu-latest", "windows-latest"}
    assert set(matrix["python-version"]) == {"3.12", "3.13", "3.14"}
    assert "uv sync --locked --group dev" in tests_script
    assert "pytest -q" in tests_script


def test_dependency_audit_tool_is_pinned_in_dev_dependencies() -> None:
    pyproject = _load_pyproject()
    dev_dependencies = pyproject["dependency-groups"]["dev"]
    audit_entries = [
        entry
        for entry in dev_dependencies
        if entry == "pip-audit" or entry.startswith(("pip-audit==", "pip-audit>=", "pip-audit<"))
    ]

    assert len(audit_entries) == 1
    assert re.fullmatch(
        r"pip-audit(?:==\d+(?:\.\d+)+|>=\d+(?:\.\d+)*,<\d+(?:\.\d+)*)",
        audit_entries[0],
    )
    lock = tomllib.loads((REPO_ROOT / "uv.lock").read_text(encoding="utf-8"))
    locked_audits = [package for package in lock["package"] if package["name"] == "pip-audit"]
    assert len(locked_audits) == 1
    assert re.fullmatch(r"\d+\.\d+\.\d+", locked_audits[0]["version"])


def test_pull_request_quality_job_runs_dependency_audit() -> None:
    workflow = _load_workflow("ci.yml")
    quality = _job(workflow, "quality")
    script = _run_script(quality)

    assert quality["if"] == "github.event_name != 'schedule'"
    assert DEPENDENCY_AUDIT_COMMAND in script
    assert "uvx pip-audit" not in script


def test_release_verification_runs_dependency_audit_before_build() -> None:
    workflow = _load_workflow("release.yml")
    verify_quality = _job(workflow, "verify-quality")
    script = _run_script(verify_quality)
    audit_index = script.index(DEPENDENCY_AUDIT_COMMAND)
    build_index = script.index("uv build")

    assert audit_index < build_index


def test_weekly_scheduled_dependency_audit_remains_enabled() -> None:
    workflow = _load_workflow("ci.yml")
    triggers = next(value for key, value in workflow.items() if str(key).lower() in {"on", "true"})
    audit = _job(workflow, "audit")

    assert isinstance(triggers, dict)
    assert triggers["schedule"] == [{"cron": "0 6 * * 1"}]
    assert audit["if"] == "github.event_name == 'schedule'"
    assert DEPENDENCY_AUDIT_COMMAND in _run_script(audit)
    assert "uvx pip-audit" not in _run_script(audit)


def test_release_gate_jobs_mirror_ci_checks() -> None:
    ci = _load_workflow("ci.yml")
    release = _load_workflow("release.yml")
    ci_quality = _job(ci, "quality")
    ci_tests = _job(ci, "tests")
    verify_quality = _job(release, "verify-quality")
    verify_tests = _job(release, "verify-tests")

    assert _run_script(verify_quality) == _run_script(ci_quality)
    assert _run_script(verify_tests) == _run_script(ci_tests)
    assert set(verify_tests["strategy"]["matrix"]["os"]) == set(
        ci_tests["strategy"]["matrix"]["os"]
    )
    assert set(verify_tests["strategy"]["matrix"]["python-version"]) == set(
        ci_tests["strategy"]["matrix"]["python-version"]
    )


def _load_pyproject() -> dict[str, Any]:
    loaded = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _coverage_threshold() -> int:
    threshold = _load_pyproject()["tool"]["coverage"]["report"]["fail_under"]
    assert isinstance(threshold, int)
    return threshold


def test_contributing_documents_the_coverage_threshold() -> None:
    threshold = _coverage_threshold()
    contributing = (REPO_ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")

    assert f"--cov-fail-under={threshold}" in contributing
    assert f"{threshold}%" in contributing


def test_release_workflow_runs_psr_and_publish_wiring() -> None:
    workflow = _load_workflow("release.yml")
    release = _job(workflow, "release")
    smoke = _job(workflow, "smoke")
    testpypi = _job(workflow, "testpypi")
    publish = _job(workflow, "publish")

    assert "if" not in release
    assert smoke["needs"] == "verify-quality"
    assert "if" not in smoke
    assert testpypi["needs"] == ["release", "smoke"]
    assert testpypi["if"] == "needs.release.outputs.released == 'true'"
    assert publish["needs"] == ["release", "smoke", "testpypi"]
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

    testpypi = _job(workflow, "testpypi")
    assert testpypi["environment"]["name"] == "testpypi"
    assert testpypi["permissions"]["id-token"] == "write"
    assert testpypi["permissions"]["contents"] == "read"
    testpypi_steps = testpypi["steps"]
    testpypi_publish_steps = [
        step
        for step in testpypi_steps
        if str(step.get("uses", "")).startswith("pypa/gh-action-pypi-publish@")
    ]
    assert len(testpypi_publish_steps) == 1
    testpypi_publish_inputs = testpypi_publish_steps[0]["with"]
    assert testpypi_publish_inputs["packages-dir"] == "dist/"
    assert testpypi_publish_inputs["repository-url"] == "https://test.pypi.org/legacy/"
    assert "password" not in testpypi_publish_inputs
    assert "token" not in testpypi_publish_inputs
    testpypi_verify_steps = [
        step
        for step in testpypi_steps
        if step.get("name") == "Verify install from TestPyPI in clean venv"
    ]
    assert len(testpypi_verify_steps) == 1
    testpypi_verify_step = testpypi_verify_steps[0]
    testpypi_script = _run_script(testpypi)
    assert "--index-url https://test.pypi.org/simple/" in testpypi_script
    assert "--extra-index-url https://pypi.org/simple" in testpypi_script
    assert '"$pbikit" --version' in testpypi_script
    assert release["outputs"]["version"] == "${{ steps.release.outputs.version }}"
    testpypi_env = testpypi_verify_step["env"]
    assert testpypi_env["RELEASE_VERSION"] == "${{ needs.release.outputs.version }}"
    assert "pbikit==$RELEASE_VERSION" in testpypi_script
    assert "for attempt" in testpypi_script
    assert "sleep" in testpypi_script
    assert '"$installed_version" != "$RELEASE_VERSION"' in testpypi_script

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

    assert re.fullmatch(r"\d+\.\d+\.\d+", version)
    assert project["requires-python"] == ">=3.12"
    assert project["license"] == "MIT"
    assert project["scripts"] == {"pbikit": "pbikit.cli:main"}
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
    assert "version_variables" not in semantic_release
    assert semantic_release["build_command"] == (
        "python -m pip install uv && "
        'uv lock --upgrade-package "$PACKAGE_NAME" && '
        "uv run --no-project python tools/stamp_skill_versions.py && "
        "git add uv.lock src/pbikit/skills && uv build"
    )
    assert semantic_release["commit_parser_options"]["parse_squash_commits"] is True
    assert semantic_release["commit_parser_options"]["ignore_merge_commits"] is True
    assert semantic_release["changelog"]["mode"] == "update"
    assert semantic_release["changelog"]["default_templates"]["changelog_file"] == ("CHANGELOG.md")
    assert semantic_release["remote"]["type"] == "github"

    for name in SKILL_NAMES:
        skill_text = (REPO_ROOT / "src" / "pbikit" / "skills" / name / "SKILL.md").read_text(
            encoding="utf-8"
        )
        parsed = parse_frontmatter(skill_text)
        assert parsed.issues == ()
        assert parsed.model is not None
        assert parsed.model.metadata == {
            "pbikit.skill-version": version,
            "pbikit.min-cli-version": version,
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
        "docs/adr/0003-python-312-support-floor.md",
        "docs/agent-evaluation.md",
        "docs/release-notes.md",
        "docs/migration.md",
    )
    for relative in required_files:
        path = REPO_ROOT / relative
        assert path.is_file(), relative
        assert path.read_text(encoding="utf-8").strip(), relative

    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    for fragment in (
        "uv tool install pbikit",
        "pbikit model inspect",
        "pbikit skills install --all",
        "Agent skills",
    ):
        assert fragment in readme, fragment

    contributing = (REPO_ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    for fragment in (
        "uv sync --locked --group dev",
        "Conventional Commits",
        "squash-only",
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


def test_readme_states_supported_python_range_and_first_release_version() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")

    assert "Python 3.12 or newer" in readme
    assert "1.0.0" in readme
    assert "first public release" in readme


def test_python_312_floor_is_documented_in_docs_adr_and_bundled_skills() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    contributing = (REPO_ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    release_notes = (DOCS / "release-notes.md").read_text(encoding="utf-8")
    adr = (DOCS / "adr" / "0003-python-312-support-floor.md").read_text(encoding="utf-8")

    assert "Python 3.12 or newer" in readme
    assert "Python 3.12" in contributing
    assert "Python 3.12 or newer" in release_notes
    assert "Python 3.12" in adr
    router = REPO_ROOT / "src" / "pbikit" / "skills" / "pbikit" / "SKILL.md"
    router_text = router.read_text(encoding="utf-8")
    assert router_text.count("Python 3.12") == 1
    assert "Python 3.12 or newer" in router_text
    for path in sorted((REPO_ROOT / "src" / "pbikit" / "skills").rglob("*.md")):
        if path == router:
            continue
        assert "Python 3.12" not in path.read_text(encoding="utf-8"), path


def test_release_notes_document_policy_exceptions_and_commit_guarantee() -> None:
    release_notes = (DOCS / "release-notes.md").read_text(encoding="utf-8")

    assert "UUID v4" in release_notes
    assert "intentional exception to output determinism" in release_notes
    assert "byte-identical" in release_notes
    assert "process death" in release_notes.lower()
    assert "no crash-recovery journal" in release_notes


def test_security_policy_matches_version_line_and_documents_commit_limit() -> None:
    security = (REPO_ROOT / "SECURITY.md").read_text(encoding="utf-8")

    assert "1.x" in security
    assert "1.0.0" in security
    assert "byte-identical" in security
    assert "no crash-recovery journal" in security


def test_migration_note_states_no_drop_in_replacement_and_lists_removed_groups() -> None:
    migration = (DOCS / "migration.md").read_text(encoding="utf-8")

    assert "not a drop-in replacement" in migration
    for removed_group in (
        "source",
        "sql",
        "lakehouse",
        "notebook",
        "dax",
        "report",
        "project",
        "visual",
        "layout",
        "theme",
        "govern",
        "deploy",
        "docs",
        "database",
        "server",
        "watch",
        "security",
        "partition",
        "filter",
        "trace",
        "connections",
        "env",
        "snapshot",
        "fabric",
        "calendar",
        "repl",
        "custom-visual",
        "tenant",
        "test",
        "init",
        "diff",
        "mcp",
        "ask",
        "introspect",
        "pquery",
        "ops",
        "migrate",
        "skill-validate",
    ):
        assert f"`{removed_group}`" in migration, removed_group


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


def _current_version() -> str:
    pyproject = _load_pyproject()
    project = pyproject["project"]
    assert isinstance(project, dict)
    return str(project["version"])


def _copy_skill_tree(tmp_path: Path, *, version: str) -> Path:
    root = tmp_path / "release"
    shutil.copytree(REPO_ROOT / "src" / "pbikit" / "skills", root / "src" / "pbikit" / "skills")
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "pbikit"\nversion = "{version}"\n',
        encoding="utf-8",
    )
    return root


def _run_stamp_script(
    root: Path,
    *,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    run_env = {key: value for key, value in os.environ.items() if key != "NEW_VERSION"}
    run_env.update(env or {})
    return subprocess.run(
        [sys.executable, str(STAMP_SCRIPT), "--root", str(root)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=60,
        env=run_env,
    )


def test_stamp_script_updates_both_versions_in_every_bundled_skill(tmp_path: Path) -> None:
    root = _copy_skill_tree(tmp_path, version="1.2.3")
    before = {
        name: (root / "src" / "pbikit" / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        for name in SKILL_NAMES
    }

    result = _run_stamp_script(root)

    assert result.returncode == 0
    assert result.stderr == ""
    assert f"skill versions at 1.2.3: {len(SKILL_NAMES)} of {len(SKILL_NAMES)} files updated" in (
        result.stdout
    )
    for name, original in before.items():
        path = root / "src" / "pbikit" / "skills" / name / "SKILL.md"
        stamped = path.read_text(encoding="utf-8")
        assert '  pbikit.skill-version: "1.2.3"' in stamped
        assert '  pbikit.min-cli-version: "1.2.3"' in stamped
        parsed = parse_frontmatter(stamped)
        assert parsed.issues == ()
        assert parsed.model is not None
        assert parsed.model.metadata == {
            "pbikit.skill-version": "1.2.3",
            "pbikit.min-cli-version": "1.2.3",
        }
        expected = original.replace(
            f'  pbikit.skill-version: "{_current_version()}"', '  pbikit.skill-version: "1.2.3"'
        )
        expected = expected.replace(
            f'  pbikit.min-cli-version: "{_current_version()}"',
            '  pbikit.min-cli-version: "1.2.3"',
        )
        assert stamped == expected

    rerun = _run_stamp_script(root)
    assert rerun.returncode == 0
    assert "0 of 4 files updated" in rerun.stdout
    for name, original in before.items():
        path = root / "src" / "pbikit" / "skills" / name / "SKILL.md"
        assert path.read_text(encoding="utf-8") != original


def test_stamp_script_prefers_the_release_version_environment_variable(tmp_path: Path) -> None:
    root = _copy_skill_tree(tmp_path, version="0.9.9")

    result = _run_stamp_script(root, env={"NEW_VERSION": "4.5.6"})

    assert result.returncode == 0
    assert "skill versions at 4.5.6: 4 of 4 files updated" in result.stdout
    for name in SKILL_NAMES:
        stamped = (root / "src" / "pbikit" / "skills" / name / "SKILL.md").read_text(
            encoding="utf-8"
        )
        assert '  pbikit.skill-version: "4.5.6"' in stamped
        assert '  pbikit.min-cli-version: "4.5.6"' in stamped


def test_stamp_script_refuses_a_skill_with_missing_version_stamps(tmp_path: Path) -> None:
    root = _copy_skill_tree(tmp_path, version="1.2.3")
    broken = root / "src" / "pbikit" / "skills" / "pbikit" / "SKILL.md"
    broken.write_text(
        broken.read_text(encoding="utf-8").replace(
            f'  pbikit.skill-version: "{_current_version()}"\n', ""
        ),
        encoding="utf-8",
    )

    result = _run_stamp_script(root)

    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr.startswith("error: expected 2 version stamps")
    untouched = root / "src" / "pbikit" / "skills" / "pbikit-model-editing" / "SKILL.md"
    assert f'  pbikit.skill-version: "{_current_version()}"' in untouched.read_text(
        encoding="utf-8"
    )


def _major_version(version: str) -> int:
    match = re.fullmatch(r"(\d+)\.\d+\.\d+", version)
    assert match is not None, version
    return int(match.group(1))


def test_release_version_agrees_with_classifier_and_release_mode() -> None:
    pyproject = _load_pyproject()
    project = pyproject["project"]
    semantic_release = pyproject["tool"]["semantic_release"]

    assert semantic_release["allow_zero_version"] is False
    # With zero versions disallowed the first automated release is 1.0.0, so the
    # package must never claim a 0.x version while the stable classifier is set.
    assert _major_version(str(project["version"])) >= 1
    assert "Development Status :: 5 - Production/Stable" in project["classifiers"]
    unstable_classifiers = {
        "Development Status :: 1 - Planning",
        "Development Status :: 2 - Pre-Alpha",
        "Development Status :: 3 - Alpha",
        "Development Status :: 4 - Beta",
    }
    assert unstable_classifiers.isdisjoint(project["classifiers"])


def test_python_support_metadata_agrees_with_floor_and_ci_matrix() -> None:
    pyproject = _load_pyproject()
    project = pyproject["project"]

    assert project["requires-python"] == ">=3.12"
    classifier_versions = {
        match.group(1)
        for classifier in project["classifiers"]
        if (match := re.fullmatch(r"Programming Language :: Python :: (\d+\.\d+)", classifier))
    }
    tests = _job(_load_workflow("ci.yml"), "tests")
    matrix_versions = {str(version) for version in tests["strategy"]["matrix"]["python-version"]}
    assert classifier_versions == matrix_versions == {"3.12", "3.13", "3.14"}
    assert pyproject["tool"]["ruff"]["target-version"] == "py312"
    assert (REPO_ROOT / ".python-version").read_text(encoding="utf-8").strip() == "3.12"
    assert pyproject["tool"]["ty"]["environment"]["python-version"] == "3.12"


def test_security_policy_supports_the_released_major_version() -> None:
    major = _major_version(_current_version())
    security = (REPO_ROOT / "SECURITY.md").read_text(encoding="utf-8")

    supported = re.search(r"^\|\s*(\d+)\.x \(latest\)\s*\|\s*Yes\s*\|$", security, re.MULTILINE)
    assert supported is not None
    assert int(supported.group(1)) == major
    unsupported = re.search(r"^\|\s*<\s*(\d+)\.0\s*\|\s*No\s*\|$", security, re.MULTILINE)
    assert unsupported is not None
    assert int(unsupported.group(1)) == major


def test_installed_package_version_matches_project_metadata() -> None:
    assert pbikit.__version__ == _current_version()


def test_release_candidate_docs_agree_with_project_version() -> None:
    version = _current_version()
    release_notes = (DOCS / "release-notes.md").read_text(encoding="utf-8")
    evaluation = (DOCS / "agent-evaluation.md").read_text(encoding="utf-8")

    assert f"## {version} " in release_notes
    assert f"**Package:** `pbikit {version}`" in evaluation


def test_package_metadata_declares_tested_operating_systems() -> None:
    classifiers = _load_pyproject()["project"]["classifiers"]

    assert "Operating System :: Microsoft :: Windows" in classifiers
    assert "Operating System :: POSIX :: Linux" in classifiers
    assert "Operating System :: OS Independent" not in classifiers
    assert not any("macos" in classifier.lower() for classifier in classifiers)


def test_readme_links_and_logo_use_absolute_github_urls() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    targets = re.findall(r"!?\[[^\]]*\]\(([^)]+)\)", readme)

    assert targets
    assert all(target.startswith("https://") for target in targets), targets
    assert (
        'src="https://raw.githubusercontent.com/mudassir09/pbikit/main/assets/logo.png"' in readme
    )
    for document in ("CONTRIBUTING.md", "SECURITY.md", "GLOSSARY.md", "LICENSE"):
        assert any(target.endswith(f"/main/{document}") for target in targets), document
    for document in ("release-notes.md", "migration.md"):
        assert any(target.endswith(f"/main/docs/{document}") for target in targets), document


def test_sdist_configuration_includes_image_assets() -> None:
    build_backend = _load_pyproject()["tool"]["uv"]["build-backend"]
    include = build_backend["source-include"]

    assert any(pattern == "assets" or pattern.startswith("assets/") for pattern in include), include


def test_built_sdist_actually_contains_image_assets(tmp_path: Path) -> None:
    uv = shutil.which("uv")
    assert uv is not None
    result = subprocess.run(
        [uv, "build", "--sdist", "--out-dir", str(tmp_path)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr
    sdists = sorted(tmp_path.glob("*.tar.gz"))
    assert len(sdists) == 1
    with tarfile.open(sdists[0], "r:gz") as archive:
        members = set(archive.getnames())
    assets = [path for path in (REPO_ROOT / "assets").rglob("*") if path.is_file()]
    assert assets
    for asset in assets:
        relative = asset.relative_to(REPO_ROOT).as_posix()
        assert any(name.endswith(f"/{relative}") for name in members), relative


def test_ci_and_release_validate_distribution_metadata_and_wheel_contents() -> None:
    assert DISTRIBUTION_CHECK_SCRIPT.is_file()
    for name, job_name in (("ci.yml", "quality"), ("release.yml", "verify-quality")):
        job = _job(_load_workflow(name), job_name)
        script = _run_script(job)
        steps = job["steps"]

        assert "twine check" in script, name
        build_index = script.index("uv build")
        twine_index = script.index("twine check")
        check_index = script.index(DISTRIBUTION_CHECK_COMMAND)
        assert build_index < twine_index, name
        assert build_index < check_index, name
        assert "<<" not in script, name
        assert any(
            str(step.get("name", "")).lower() == "validate distribution contents" for step in steps
        ), name
    assert any(
        entry == "twine" or entry.startswith(("twine==", "twine>=", "twine<"))
        for entry in _load_pyproject()["dependency-groups"]["dev"]
    )


def test_public_repository_templates_are_present() -> None:
    templates = (
        ".github/ISSUE_TEMPLATE/bug_report.yml",
        ".github/ISSUE_TEMPLATE/feature_request.yml",
        ".github/ISSUE_TEMPLATE/config.yml",
        ".github/pull_request_template.md",
        ".github/CODEOWNERS",
        "CODE_OF_CONDUCT.md",
    )
    for relative in templates:
        path = REPO_ROOT / relative
        assert path.is_file(), relative
        assert path.read_text(encoding="utf-8").strip(), relative


def test_single_writer_rule_is_documented_in_readme_and_bundled_skills() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "single-writer" in readme.lower()

    for name in SKILL_NAMES:
        skill_dir = REPO_ROOT / "src" / "pbikit" / "skills" / name
        combined = "\n".join(
            path.read_text(encoding="utf-8") for path in sorted(skill_dir.rglob("*.md"))
        )
        assert "single-writer" in combined.lower(), name
