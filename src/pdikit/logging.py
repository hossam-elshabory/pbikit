"""Stderr-only structured logging configuration for pdikit."""

from __future__ import annotations

import logging
import sys
from typing import TYPE_CHECKING

import structlog

if TYPE_CHECKING:
    from structlog.typing import Processor

__all__ = ["LOG_LEVEL_NAMES", "configure_logging"]

_LOCKED_LOGGER_NAME = "pdikit"

LOG_LEVEL_NAMES: tuple[str, ...] = ("debug", "info", "warning", "error", "critical")

_LOG_LEVELS: dict[str, int] = {
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warning": logging.WARNING,
    "error": logging.ERROR,
    "critical": logging.CRITICAL,
}


def _logger_factory(*args: object) -> logging.Logger:
    if args and isinstance(args[0], str):
        return logging.getLogger(args[0])
    return logging.getLogger(_LOCKED_LOGGER_NAME)


def configure_logging(level: str, *, json_output: bool) -> None:
    """Configure pdikit log output to stderr."""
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
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            renderer,
        ],
        logger_factory=_logger_factory,
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )
