"""Contract checks for CI matrix and built-wheel smoke wiring."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO_ROOT / ".github" / "workflows"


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
