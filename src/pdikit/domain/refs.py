"""Canonical TMDL ref-kind vocabulary shared by adapters and rules."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = [
    "REF_KINDS",
    "canonical_ref_kind",
    "ref_declaration_keywords",
    "ref_kind_display",
]

REF_KINDS: Mapping[str, str] = {
    "table": "table",
    "role": "role",
    "perspective": "perspective",
    "culture": "culture",
    "cultureinfo": "cultureInfo",
    "expression": "expression",
    "function": "function",
    "datasource": "dataSource",
    "querygroup": "queryGroup",
}


def canonical_ref_kind(raw: str) -> str | None:
    """Return canonical ref kind or ``None`` when unknown."""
    return REF_KINDS.get(raw.casefold())


def ref_declaration_keywords(raw: str) -> frozenset[str]:
    """Return declaration keywords a ref kind can point at."""
    canonical = canonical_ref_kind(raw)
    if canonical is None:
        return frozenset({raw.casefold()})
    if canonical.casefold() == "cultureinfo":
        return frozenset({"culture", "cultureinfo"})
    return frozenset({canonical.casefold()})


def ref_kind_display(raw: str) -> str:
    """Return the canonical display spelling for a ref kind."""
    canonical = canonical_ref_kind(raw)
    if canonical is None or canonical.casefold() == "culture":
        return "cultureInfo" if raw.casefold() in {"culture", "cultureinfo"} else raw
    return canonical
