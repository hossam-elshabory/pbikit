"""Logging contract: stderr-only structured output, env fallbacks, and redaction."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner

from pbikit.cli import cli

if TYPE_CHECKING:
    from collections.abc import Iterator

from pbikit.logging import (
    REDACTED,
    LoggingConfigError,
    configure_logging,
    get_logger,
    resolve_logging_options,
)


@pytest.fixture(autouse=True)
def _restore_default_logging() -> Iterator[None]:
    yield
    configure_logging("warning", json_output=False)


def test_logging_options_default_to_warning_and_human_output() -> None:
    options = resolve_logging_options(None, environ={})

    assert options.level == "warning"
    assert options.json_output is False


def test_logging_options_read_environment_fallbacks() -> None:
    options = resolve_logging_options(
        None,
        environ={"PBIKIT_LOG_LEVEL": "DEBUG", "PBIKIT_LOG_JSON": "true"},
    )

    assert options.level == "debug"
    assert options.json_output is True


def test_logging_cli_flags_override_environment_fallbacks() -> None:
    options = resolve_logging_options(
        "error",
        cli_json=False,
        environ={"PBIKIT_LOG_LEVEL": "debug", "PBIKIT_LOG_JSON": "true"},
    )

    assert options.level == "error"
    assert options.json_output is False


@pytest.mark.parametrize(
    ("environ", "option"),
    [
        ({"PBIKIT_LOG_LEVEL": "loud"}, "--log-level"),
        ({"PBIKIT_LOG_JSON": "maybe"}, "--log-json"),
    ],
)
def test_invalid_environment_fallback_is_a_logging_config_error(
    environ: dict[str, str],
    option: str,
) -> None:
    with pytest.raises(LoggingConfigError) as exc_info:
        resolve_logging_options(None, environ=environ)

    assert exc_info.value.option == option
    assert exc_info.value.hint


def test_logging_writes_only_to_stderr_and_honors_level(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("warning", json_output=False)
    logger = get_logger("pbikit.test")
    logger.info("hidden_info", count=1)
    logger.warning("visible_warning", count=2)

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "hidden_info" not in captured.err
    assert "visible_warning" in captured.err
    assert "count=2" in captured.err
    assert "\x1b[" not in captured.err


def test_logging_json_mode_emits_one_object_per_line(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("debug", json_output=True)
    logger = get_logger("pbikit.test")
    logger.debug("first_event", count=1)
    logger.info("second_event", count=2)

    captured = capsys.readouterr()
    assert captured.out == ""
    lines = captured.err.splitlines()
    assert len(lines) == 2
    first = json.loads(lines[0])
    second = json.loads(lines[1])
    assert first["level"] == "debug"
    assert first["event"] == "first_event"
    assert first["count"] == 1
    assert second["level"] == "info"
    assert second["event"] == "second_event"
    assert second["count"] == 2


def test_logging_redacts_secrets_tmdl_content_and_raw_dax(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("info", json_output=True)
    logger = get_logger("pbikit.test")
    sensitive_fields = {
        "token": "TOKEN_VALUE",
        "password": "PASSWORD_VALUE",
        "credentials": {"api": "CREDENTIAL_VALUE"},
        "env": {"API_KEY": "ENV_VALUE"},
        "env_vars": {"OTHER_KEY": "ENV_VARS_VALUE"},
        "auth": "AUTH_VALUE",
        "session": "SESSION_VALUE",
        "tmdl": "table Sales\n\tcolumn Amount",
        "dax": "SUM(Sales[Amount])",
        "expression": "RAW_EXPRESSION_VALUE",
        "content": "FULL_FILE_CONTENT",
        "payload": {"safe": "visible", "token": "NESTED_TOKEN_VALUE"},
    }
    logger.info(
        "redaction_probe",
        command="measure add",
        document_id="tables/Sales.tmdl",
        count=2,
        **sensitive_fields,
    )

    captured = capsys.readouterr()
    assert captured.out == ""
    leaked_values = (
        sensitive_fields["token"],
        sensitive_fields["password"],
        "CREDENTIAL_VALUE",
        "ENV_VALUE",
        "ENV_VARS_VALUE",
        "AUTH_VALUE",
        "SESSION_VALUE",
        "table Sales",
        "SUM(Sales[Amount])",
        "RAW_EXPRESSION_VALUE",
        "FULL_FILE_CONTENT",
        sensitive_fields["payload"]["token"],
    )
    for leaked in leaked_values:
        assert leaked not in captured.err

    payload = json.loads(captured.err.strip())
    assert payload["event"] == "redaction_probe"
    assert payload["command"] == "measure add"
    assert payload["document_id"] == "tables/Sales.tmdl"
    assert payload["count"] == 2
    assert payload["token"] == REDACTED
    assert payload["password"] == REDACTED
    assert payload["credentials"] == REDACTED
    assert payload["env"] == REDACTED
    assert payload["env_vars"] == REDACTED
    assert payload["auth"] == REDACTED
    assert payload["session"] == REDACTED
    assert payload["tmdl"] == REDACTED
    assert payload["dax"] == REDACTED
    assert payload["expression"] == REDACTED
    assert payload["content"] == REDACTED
    assert payload["payload"] == {"safe": "visible", "token": REDACTED}


def _json_log_payloads(stderr: str) -> list[dict[str, object]]:
    return [json.loads(line) for line in stderr.splitlines() if line.startswith("{")]


def test_root_log_flags_emit_debug_json_log_to_stderr() -> None:
    result = CliRunner().invoke(cli, ("--log-level", "debug", "--log-json", "measure", "list"))

    assert result.exit_code == 1
    assert result.stdout == ""
    payloads = _json_log_payloads(result.stderr)
    assert payloads
    assert all(payload["level"] == "debug" for payload in payloads)
    assert all(payload["event"] == "command_invoked" for payload in payloads)
    assert any(payload["command"] == "measure list" for payload in payloads)


def test_root_log_env_fallbacks_emit_debug_json_log_to_stderr() -> None:
    result = CliRunner().invoke(
        cli,
        ("measure", "list"),
        env={"PBIKIT_LOG_LEVEL": "debug", "PBIKIT_LOG_JSON": "true"},
    )

    assert result.exit_code == 1
    assert result.stdout == ""
    payloads = _json_log_payloads(result.stderr)
    assert any(
        payload["level"] == "debug" and payload["command"] == "measure list" for payload in payloads
    )
