"""Canonical root document names shared by discovery, loading, and rules."""

from __future__ import annotations

__all__ = ["ROOT_FILE_NAMES", "ROOT_FILE_ORDER"]

ROOT_FILE_ORDER: tuple[str, ...] = (
    "database.tmdl",
    "model.tmdl",
    "relationships.tmdl",
    "expressions.tmdl",
    "functions.tmdl",
    "dataSources.tmdl",
)
ROOT_FILE_NAMES: frozenset[str] = frozenset(
    {name.casefold() for name in ROOT_FILE_ORDER} | {"relationship.tmdl"}
)
