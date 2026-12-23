"""Stderr-only structured logging, configuration fallbacks, and redaction."""

from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING

import structlog

if TYPE_CHECKING:
    from collections.abc import Mapping

    from structlog.typing import EventDict, Processor, WrappedLogger

__all__ = [
    "LOG_LEVEL_NAMES",
    "REDACTED",
    "LoggingConfigError",
    "LoggingOptions",
    "configure_logging",
    "get_logger",
    "redact_event",
    "resolve_logging_options",
]

_LOCKED_LOGGER_NAME = "pbikit"

LOG_LEVEL_NAMES: tuple[str, ...] = ("debug", "info", "warning", "error", "critical")

_LOG_LEVELS: dict[str, int] = {
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warning": logging.WARNING,
    "error": logging.ERROR,
    "critical": logging.CRITICAL,
}

REDACTED = "[REDACTED]"

_TRUE_VALUES = {"1", "true", "t", "yes", "y", "on"}
_FALSE_VALUES = {"0", "false", "f", "no", "n", "off"}

_SENSITIVE_KEY_PARTS = (
    "secret",
    "token",
    "password",
    "passwd",
    "credential",
    "api_key",
    "apikey",
    "authorization",
    "auth",
    "cookie",
    "session",
    "env",
    "tmdl",
    "dax",
    "expression",
    "content",
)
_SENSITIVE_EXACT_KEYS = {"vars", "text", "source", "source_text", "raw", "raw_text"}


@dataclass(frozen=True, slots=True)
class LoggingOptions:
    """Resolved root logging configuration."""

    level: str
    json_output: bool


class LoggingConfigError(ValueError):
    """An invalid logging configuration fallback from the environment."""

    def __init__(self, option: str, value: str, expected: str, *, hint: str) -> None:
        self.option = option
        self.value = value
        self.expected = expected
        self.hint = hint
        super().__init__(f"Invalid value for '{option}': {value!r} {expected}.")


_LOG_JSON_OPTION = "--log-json"
_LOG_LEVEL_OPTION = "--log-level"
_INVALID_BOOLEAN = "is not a valid boolean"
_LOG_JSON_HINT = "Set PBIKIT_LOG_JSON to true or false."


def _parse_bool_env(value: str) -> bool:
    lowered = value.strip().lower()
    if lowered in _TRUE_VALUES:
        return True
    if lowered in _FALSE_VALUES:
        return False
    raise LoggingConfigError(
        _LOG_JSON_OPTION,
        value,
        _INVALID_BOOLEAN,
        hint=_LOG_JSON_HINT,
    )


def resolve_logging_options(
    cli_level: str | None,
    *,
    cli_json: bool | None = None,
    environ: Mapping[str, str],
) -> LoggingOptions:
    """Resolve CLI logging flags with PBIKIT_LOG_LEVEL and PBIKIT_LOG_JSON fallbacks."""
    raw_level = cli_level if cli_level is not None else environ.get("PBIKIT_LOG_LEVEL")
    if raw_level is None or raw_level == "":
        level = "warning"
    else:
        level = raw_level.lower()
        if level not in _LOG_LEVELS:
            choices = ", ".join(repr(name) for name in LOG_LEVEL_NAMES)
            raise LoggingConfigError(
                _LOG_LEVEL_OPTION,
                raw_level,
                f"is not one of {choices}",
                hint=(f"Set PBIKIT_LOG_LEVEL to one of: {', '.join(LOG_LEVEL_NAMES)}."),
            )

    if cli_json is not None:
        json_output = cli_json
    else:
        raw_json = environ.get("PBIKIT_LOG_JSON")
        json_output = False if raw_json is None or raw_json == "" else _parse_bool_env(raw_json)

    return LoggingOptions(level=level, json_output=json_output)


def _is_sensitive_key(key: object) -> bool:
    text = str(key).strip().lower().replace("-", "_")
    if text in _SENSITIVE_EXACT_KEYS:
        return True
    return any(part in text for part in _SENSITIVE_KEY_PARTS)


def _redact_nested(value: object) -> object:
    if isinstance(value, dict):
        return {
            key: REDACTED if _is_sensitive_key(key) else _redact_nested(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_nested(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_redact_nested(item) for item in value)
    return value


def redact_event(
    logger: WrappedLogger,
    method_name: str,
    event_dict: EventDict,
) -> EventDict:
    """Redact secrets, environment values, TMDL content, and raw DAX fields."""
    del logger, method_name
    redacted: EventDict = {}
    for key, value in event_dict.items():
        if _is_sensitive_key(key):
            redacted[key] = REDACTED
        else:
            redacted[key] = _redact_nested(value)
    return redacted


def _logger_factory(*args: object) -> logging.Logger:
    if args and isinstance(args[0], str):
        return logging.getLogger(args[0])
    return logging.getLogger(_LOCKED_LOGGER_NAME)


def configure_logging(level: str, *, json_output: bool) -> None:
    """Configure pbikit log output to stderr only, with structured redaction."""
    numeric_level = _LOG_LEVELS.get(level.lower(), logging.WARNING)
    logger = logging.getLogger(_LOCKED_LOGGER_NAME)
    logger.handlers.clear()
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    logger.setLevel(numeric_level)
    logger.propagate = False

    renderer: Processor = (
        structlog.processors.JSONRenderer()
        if json_output
        else structlog.dev.ConsoleRenderer(colors=False)
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.format_exc_info,
            redact_event,
            renderer,
        ],
        logger_factory=_logger_factory,
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )


def get_logger(name: str = _LOCKED_LOGGER_NAME) -> structlog.stdlib.BoundLogger:
    """Return a structlog logger bound to the pbikit stderr configuration."""
    return structlog.stdlib.get_logger(name)


# A safe stderr-only default keeps logs off stdout before the CLI configures them.
configure_logging("warning", json_output=False)
