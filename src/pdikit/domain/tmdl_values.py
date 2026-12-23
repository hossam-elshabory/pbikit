"""Canonical TMDL enum values shared by validation, rendering, and CLI use cases."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = ["ENUM_VALUES", "canonical_enum_value"]

ENUM_VALUES: Mapping[str, tuple[str, ...]] = {
    "datatype": (
        "string",
        "int64",
        "double",
        "decimal",
        "dateTime",
        "dateTimeOffset",
        "boolean",
        "binary",
        "unknown",
    ),
    "summarizeby": (
        "none",
        "sum",
        "count",
        "average",
        "min",
        "max",
        "distinctCount",
        "default",
    ),
    "mode": ("import", "directQuery", "dual", "default", "composite", "calculationGroup"),
    "crossfilteringbehavior": ("oneDirection", "bothDirections", "automatic"),
    "fromcardinality": ("one", "many", "none", "oneToMany", "manyToOne", "oneToOne"),
    "tocardinality": ("one", "many", "none", "oneToMany", "manyToOne", "oneToOne"),
    "modelpermission": ("read", "readRefresh", "refresh", "administrator", "none"),
    "valuefilterbehavior": ("automatic", "independent", "coupled"),
}


def canonical_enum_value(property_key: str, value: str) -> str | None:
    """Return the canonical enum spelling or ``None`` when the value is unknown."""
    allowed = ENUM_VALUES.get(property_key.casefold())
    if allowed is None:
        return None
    folded = value.casefold()
    return next((candidate for candidate in allowed if candidate.casefold() == folded), None)
