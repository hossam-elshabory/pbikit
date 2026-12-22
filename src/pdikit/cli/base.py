"""Custom Click command and group classes for the pdikit CLI."""

from __future__ import annotations

import click


class PdikitCommand(click.Command):
    """Click command with pdikit-specific parse and usage handling."""


class PdikitGroup(click.Group):
    """Click group with pdikit-specific parse and usage handling."""
