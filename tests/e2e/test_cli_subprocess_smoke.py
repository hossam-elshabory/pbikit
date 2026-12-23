"""Subprocess smoke suite for the installed ``pdikit`` console script."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pdikit

SALES_MODEL = (
    Path(__file__).resolve().parents[1] / "fixtures" / "models" / "sales" / "Sales.SemanticModel"
)


def _console_script() -> Path:
    suffix = ".exe" if os.name == "nt" else ""
    return Path(sys.executable).with_name(f"pdikit{suffix}")


def _run_pdikit(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(_console_script()), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=60,
    )


def test_installed_console_script_reports_version(tmp_path: Path) -> None:
    result = _run_pdikit(tmp_path, "--version")

    assert result.returncode == 0
    assert result.stdout.strip() == f"pdikit {pdikit.__version__}"
    assert result.stderr == ""


def test_installed_console_script_help_is_human_text(tmp_path: Path) -> None:
    result = _run_pdikit(tmp_path, "--help")

    assert result.returncode == 0
    assert result.stdout.startswith("Usage: pdikit")
    assert '"schema_version"' not in result.stdout
    assert result.stderr == ""


def test_installed_console_script_usage_error_exits_two_human(tmp_path: Path) -> None:
    result = _run_pdikit(tmp_path, "nope")

    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr.startswith("error[cli.usage.unknown-command]: ")


def test_installed_console_script_usage_error_with_json_emits_envelope(tmp_path: Path) -> None:
    result = _run_pdikit(tmp_path, "--json", "nope")

    assert result.returncode == 2
    assert result.stderr == ""
    payload = json.loads(result.stdout)
    assert payload["schema_version"] == 1
    assert payload["ok"] is False
    assert payload["error"]["code"] == "cli.usage.unknown-command"


def test_installed_console_script_validates_bundled_skills(tmp_path: Path) -> None:
    result = _run_pdikit(tmp_path, "skills", "validate", "--json")

    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["data"]["valid"] is True
    assert payload["data"]["skill_count"] == 4


def test_installed_console_script_inspects_copied_model_fixture(tmp_path: Path) -> None:
    shutil.copytree(SALES_MODEL, tmp_path / "Sales.SemanticModel")

    result = _run_pdikit(
        tmp_path,
        "model",
        "inspect",
        "--model",
        "Sales.SemanticModel",
        "--json",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stderr == ""
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["data"]["model"]["name"] == "Sales"
    assert "functions.tmdl" in payload["data"]["model"]["documents"]
    assert "tables/Time Intelligence.tmdl" in payload["data"]["model"]["documents"]
    assert str(tmp_path) not in result.stdout
