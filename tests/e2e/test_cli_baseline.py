"""Baseline CLI contract: version, human help, no-subcommand behavior, logging flags."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

import pdikit
from pdikit.cli import cli

COMMAND_PATHS = [
    (),
    ("model",),
    ("model", "inspect"),
    ("model", "validate"),
    ("measure",),
    ("measure", "add"),
    ("measure", "update"),
    ("measure", "delete"),
    ("measure", "list"),
    ("table",),
    ("table", "add"),
    ("table", "update"),
    ("table", "delete"),
    ("column",),
    ("column", "add"),
    ("column", "update"),
    ("column", "delete"),
    ("relationship",),
    ("relationship", "add"),
    ("relationship", "update"),
    ("relationship", "delete"),
    ("skills",),
    ("skills", "list"),
    ("skills", "install"),
    ("skills", "validate"),
]


MUTATION_PATHS = [
    ("measure", "add"),
    ("measure", "update"),
    ("measure", "delete"),
    ("table", "add"),
    ("table", "update"),
    ("table", "delete"),
    ("column", "add"),
    ("column", "update"),
    ("column", "delete"),
    ("relationship", "add"),
    ("relationship", "update"),
    ("relationship", "delete"),
    ("skills", "install"),
]

READ_ONLY_PATHS = [
    ("model", "inspect"),
    ("model", "validate"),
    ("measure", "list"),
    ("skills", "list"),
    ("skills", "validate"),
]


def _console_script() -> Path:
    suffix = ".exe" if os.name == "nt" else ""
    return Path(sys.executable).with_name(f"pdikit{suffix}")


def _run_pdikit(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(_console_script()), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        env=env,
    )


def test_editable_install_console_script_prints_version() -> None:
    result = _run_pdikit("--version")

    assert result.returncode == 0
    assert result.stdout.strip() == f"pdikit {pdikit.__version__}"
    assert result.stderr == ""


def test_no_subcommand_prints_root_help_to_stdout_and_exits_2() -> None:
    result = _run_pdikit()

    assert result.returncode == 2
    assert result.stderr == ""
    assert result.stdout.startswith("Usage: pdikit")
    assert "Options:" in result.stdout
    assert "Commands:" in result.stdout


def test_root_help_lists_logging_flags_and_groups() -> None:
    result = _run_pdikit("--help")

    assert result.returncode == 0
    assert result.stderr == ""
    assert "Usage: pdikit" in result.stdout
    assert "--log-level" in result.stdout
    assert "--log-json" in result.stdout
    for group in ("model", "measure", "table", "column", "relationship", "skills"):
        assert f"  {group} " in result.stdout


def test_root_logging_flags_are_accepted() -> None:
    result = _run_pdikit("--log-level", "debug", "--log-json", "--version")

    assert result.returncode == 0
    assert result.stdout.strip() == f"pdikit {pdikit.__version__}"
    assert result.stderr == ""


def test_root_logging_env_fallbacks_are_used() -> None:
    env = {**os.environ, "PDIKIT_LOG_LEVEL": "debug", "PDIKIT_LOG_JSON": "true"}
    result = _run_pdikit(env=env)

    assert result.returncode == 2
    assert result.stdout.startswith("Usage: pdikit")
    assert result.stderr == ""

    bad_env = {**os.environ, "PDIKIT_LOG_LEVEL": "not-a-level"}
    bad_result = _run_pdikit(env=bad_env)

    assert bad_result.returncode == 2
    assert bad_result.stdout == ""
    assert "Invalid value for '--log-level'" in bad_result.stderr


@pytest.mark.parametrize("args", [("--help",), ("--help", "--json"), ("--json", "--help")])
def test_root_help_is_human_text_even_with_json(args: tuple[str, ...]) -> None:
    result = _run_pdikit(*args)

    assert result.returncode == 0
    assert result.stderr == ""
    assert result.stdout.startswith("Usage: pdikit")
    assert '"schema_version"' not in result.stdout


@pytest.mark.parametrize("path", COMMAND_PATHS, ids=lambda path: " ".join(path) or "root")
@pytest.mark.parametrize("json_position", ["none", "before_help", "after_help"])
def test_help_on_every_command_is_human_text(
    path: tuple[str, ...],
    json_position: str,
) -> None:
    args = [*path]
    if json_position == "before_help":
        args.append("--json")
    args.append("--help")
    if json_position == "after_help":
        args.append("--json")

    result = CliRunner().invoke(cli, args)

    assert result.exit_code == 0, result.output
    assert result.stdout.startswith(f"Usage: pdikit{' ' if path else ''}{' '.join(path)}")
    assert '"schema_version"' not in result.stdout
    assert result.stderr == ""


@pytest.mark.parametrize("path", MUTATION_PATHS, ids=" ".join)
def test_mutation_commands_offer_dry_run(path: tuple[str, ...]) -> None:
    result = CliRunner().invoke(cli, [*path, "--help"])

    assert result.exit_code == 0
    assert "--dry-run" in result.stdout


@pytest.mark.parametrize("path", READ_ONLY_PATHS, ids=" ".join)
def test_read_only_commands_do_not_accept_dry_run(path: tuple[str, ...]) -> None:
    help_result = CliRunner().invoke(cli, [*path, "--help"])
    invoke_result = CliRunner().invoke(cli, [*path, "--dry-run"])

    assert help_result.exit_code == 0
    assert "--dry-run" not in help_result.stdout
    assert invoke_result.exit_code == 2
    assert "--dry-run" in invoke_result.stderr
