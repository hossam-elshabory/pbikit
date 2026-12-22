"""Custom Click command and group classes for the pdikit CLI."""

from __future__ import annotations

import click


class PdikitCommand(click.Command):
    """Base Click command for pdikit commands."""


class PdikitGroup(click.Group):
    """Base Click group for pdikit command groups."""
