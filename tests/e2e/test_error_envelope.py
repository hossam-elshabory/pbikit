"""E2E contract for usage errors, exit mapping, internal errors, and human rendering."""

from __future__ import annotations

import json

import click
import pytest
from click.testing import CliRunner, Result

from pbikit.cli import cli
from pbikit.cli.base import PbikitCommand, PbikitGroup
from pbikit.contract import Location, Position
from pbikit.errors import PbikitError
from pbikit.logging import configure_logging

ENVELOPE_KEYS = {"schema_version", "command", "ok", "data", "warnings", "error"}


def _json_result(args: tuple[str, ...], env: dict[str, str] | None = None) -> Result:
    return CliRunner().invoke(cli, args, env=env)


@pytest.mark.parametrize(
    ("args", "command", "code"),
    [
        (("nope", "--json"), None, "cli.usage.unknown-command"),
        (("--json=foo",), None, "cli.usage.bad-option"),
        (("--json", "nope"), None, "cli.usage.unknown-command"),
        (("measure", "add", "--no-such", "--json"), "measure add", "cli.usage.bad-option"),
        (("measure", "--json", "add", "--no-such"), "measure add", "cli.usage.bad-option"),
        (("--log-level", "not-a-level", "--json"), None, "cli.usage.invalid-value"),
        (("--json",), None, "cli.usage.no-command"),
        (("model", "--json"), "model", "cli.usage.no-command"),
        (("--json", "measure", "add", "--model"), "measure add", "cli.usage.missing-option"),
        (("measure", "add", "--json", "--model"), "measure add", "cli.usage.missing-option"),
    ],
)
def test_usage_errors_with_json_anywhere_emit_envelope_and_exit_2(
    args: tuple[str, ...],
    command: str | None,
    code: str,
) -> None:
    result = _json_result(args)

    assert result.exit_code == 2
    assert result.stderr == ""
    payload = json.loads(result.stdout)
    assert set(payload) == ENVELOPE_KEYS
    assert payload["schema_version"] == 1
    assert payload["command"] == command
    assert payload["ok"] is False
    assert payload["data"] is None
    assert payload["warnings"] == []
    assert payload["error"]["code"] == code
    assert payload["error"]["diagnostics"] is None
    assert set(payload["error"]) == {
        "code",
        "message",
        "hint",
        "details",
        "location",
        "diagnostics",
    }


def test_invalid_log_level_env_emits_config_error_envelope() -> None:
    result = _json_result(("--json",), env={"PBIKIT_LOG_LEVEL": "not-a-level"})

    assert result.exit_code == 2
    assert result.stderr == ""
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "config.invalid-value"
    assert "Invalid value for '--log-level'" in payload["error"]["message"]


def test_invalid_log_json_env_is_config_error() -> None:
    result = _json_result(
        ("--log-json", "--log-level", "warning", "--json"), env={"PBIKIT_LOG_JSON": "maybe"}
    )

    # --log-json explicitly on the CLI overrides the invalid environment fallback.
    assert result.exit_code == 2
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "cli.usage.no-command"

    env_result = _json_result(("--json",), env={"PBIKIT_LOG_JSON": "maybe"})
    assert env_result.exit_code == 2
    env_payload = json.loads(env_result.stdout)
    assert env_payload["error"]["code"] == "config.invalid-value"
    assert "Invalid value for '--log-json'" in env_payload["error"]["message"]


def test_human_usage_error_prints_code_hint_and_no_stdout() -> None:
    result = _json_result(("nope",))

    assert result.exit_code == 2
    assert result.stdout == ""
    assert result.stderr.startswith("error[cli.usage.unknown-command]: ")
    assert "No such command 'nope'." in result.stderr
    assert "hint: Run 'pbikit --help' to see available commands." in result.stderr


def test_human_invalid_option_value_keeps_click_parameter_message() -> None:
    result = _json_result(("--log-level", "not-a-level"))

    assert result.exit_code == 2
    assert result.stdout == ""
    assert result.stderr.startswith("error[cli.usage.invalid-value]: ")
    assert "Invalid value for '--log-level'" in result.stderr


def _test_group() -> click.Group:
    @click.group(name="testroot", cls=PbikitGroup, invoke_without_command=True)
    @click.option("--log-level", default="warning")
    @click.option("--log-json", is_flag=True, default=False)
    @click.pass_context
    def root(ctx: click.Context, *, log_level: str, log_json: bool) -> None:
        configure_logging(log_level, json_output=log_json)
        if ctx.invoked_subcommand is None:
            code = "cli.usage.no-command"
            raise PbikitError(code, "No command was provided.")

    @root.command(name="crash", cls=PbikitCommand)
    @click.option("--json", "json_output", is_flag=True, hidden=True)
    def crash(**params: object) -> None:
        del params
        message = "runtime detail that must not leak"
        raise RuntimeError(message)

    @root.command(name="interrupt", cls=PbikitCommand)
    @click.option("--json", "json_output", is_flag=True, hidden=True)
    def interrupt(**params: object) -> None:
        del params
        raise KeyboardInterrupt

    @root.command(name="abort", cls=PbikitCommand)
    @click.option("--json", "json_output", is_flag=True, hidden=True)
    def abort(**params: object) -> None:
        del params
        raise click.Abort

    @root.command(name="fail", cls=PbikitCommand)
    @click.option("--json", "json_output", is_flag=True, hidden=True)
    def fail(**params: object) -> None:
        del params
        raise PbikitError(
            code="model.missing-definition",
            message="Model definition is missing.",
            hint="Pass --model PATH.",
            location=Location(
                file="tables/Sales.tmdl",
                start=Position(line=12, column=3, offset=184),
                end=Position(line=12, column=22, offset=203),
            ),
        )

    return root


def test_internal_exception_maps_to_generic_json_error_exit_3() -> None:
    result = CliRunner().invoke(_test_group(), ("crash", "--json"))

    assert result.exit_code == 3
    assert result.stderr == ""
    payload = json.loads(result.stdout)
    assert set(payload) == ENVELOPE_KEYS
    assert payload["command"] == "crash"
    assert payload["error"] == {
        "code": "internal.unexpected-error",
        "message": "An unexpected internal error occurred.",
        "hint": "Re-run with --log-level debug to inspect stderr logs.",
        "details": None,
        "location": None,
        "diagnostics": None,
    }
    assert "runtime detail" not in result.stdout
    assert "Traceback" not in result.stdout


def test_internal_exception_traceback_only_in_debug_stderr_logs() -> None:
    result = CliRunner().invoke(_test_group(), ("--log-level", "debug", "crash", "--json"))

    assert result.exit_code == 3
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "internal.unexpected-error"
    assert "Traceback" not in result.stdout
    assert "Traceback" in result.stderr
    assert "runtime detail" in result.stderr


def test_internal_exception_human_mode_prints_error_code_no_traceback() -> None:
    result = CliRunner().invoke(_test_group(), ("crash",))

    assert result.exit_code == 3
    assert result.stdout == ""
    assert result.stderr.startswith("error[internal.unexpected-error]: ")
    assert "Traceback" not in result.stderr


def test_pbikit_error_human_format_has_hint_and_location() -> None:
    result = CliRunner().invoke(_test_group(), ("fail",))

    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr == (
        "error[model.missing-definition]: Model definition is missing.\n"
        "hint: Pass --model PATH.\n"
        "at tables/Sales.tmdl:12:3\n"
    )


def test_pbikit_error_json_format_keeps_complete_error_shape() -> None:
    result = CliRunner().invoke(_test_group(), ("fail", "--json"))

    assert result.exit_code == 1
    assert result.stderr == ""
    payload = json.loads(result.stdout)
    assert payload["error"] == {
        "code": "model.missing-definition",
        "message": "Model definition is missing.",
        "hint": "Pass --model PATH.",
        "details": None,
        "location": {
            "file": "tables/Sales.tmdl",
            "start": {"line": 12, "column": 3, "offset": 184},
            "end": {"line": 12, "column": 22, "offset": 203},
        },
        "diagnostics": None,
    }


def test_exit_mapping_covers_success_validation_usage_and_internal() -> None:
    assert CliRunner().invoke(cli, ("--version",)).exit_code == 0
    assert CliRunner().invoke(_test_group(), ("fail",)).exit_code == 1
    assert CliRunner().invoke(cli, ("nope",)).exit_code == 2
    assert CliRunner().invoke(_test_group(), ("crash",)).exit_code == 3


@pytest.mark.parametrize("command", ["interrupt", "abort"])
def test_user_interrupt_human_mode_prints_short_cancellation_and_exits_2(command: str) -> None:
    result = CliRunner().invoke(_test_group(), ("--log-level", "debug", command))

    assert result.exit_code == 2
    assert result.stdout == ""
    assert result.stderr.splitlines()[-1] == (
        "error[cli.usage.interrupted]: Command cancelled by the user."
    )
    assert "internal_unexpected_error" not in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("command", ["interrupt", "abort"])
def test_user_interrupt_json_mode_emits_one_envelope_and_exits_2(command: str) -> None:
    result = CliRunner().invoke(_test_group(), ("--log-level", "debug", command, "--json"))

    assert result.exit_code == 2
    assert "internal_unexpected_error" not in result.stderr
    assert "Traceback" not in result.stderr
    payload = json.loads(result.stdout)
    assert set(payload) == ENVELOPE_KEYS
    assert payload["schema_version"] == 1
    assert payload["command"] == command
    assert payload["ok"] is False
    assert payload["data"] is None
    assert payload["warnings"] == []
    assert payload["error"] == {
        "code": "cli.usage.interrupted",
        "message": "Command cancelled by the user.",
        "hint": None,
        "details": None,
        "location": None,
        "diagnostics": None,
    }
    assert "internal_unexpected_error" not in result.stdout
    assert "Traceback" not in result.stdout
    assert "internal_unexpected_error" not in result.stderr
    assert "Traceback" not in result.stderr
