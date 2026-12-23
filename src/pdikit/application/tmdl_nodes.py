"""Shared span-resolution helpers for line-oriented TMDL declaration edits."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pdikit.application.mutation import PlanRefusedError
from pdikit.application.tmdl_edit import line_index_for_offset
from pdikit.domain.document import NodeKind

if TYPE_CHECKING:
    from pdikit.domain.document import TmdlDocument, TmdlNode

__all__ = [
    "bool_property_value",
    "child_line_range",
    "description_lines_range",
    "find_flag",
    "header_line_index",
    "properties_insertion_anchor",
    "unresolved_span_error",
]

_UNRESOLVED_HINT = "Repair the target declaration and retry the mutation."


def unresolved_span_error() -> PlanRefusedError:
    """Return the fail-closed refusal for an unresolvable declaration span."""
    return PlanRefusedError(
        code="validation.failed",
        message="The target declaration span could not be resolved to one source line.",
        hint=_UNRESOLVED_HINT,
    )


def header_line_index(document: TmdlDocument, node: TmdlNode) -> int:
    """Return the declaration header line after any attached description block."""
    if node.description is not None:
        description_end = line_index_for_offset(document, node.description.span.end)
        header_index = description_end + 1
        if header_index >= len(document.lines):
            raise unresolved_span_error()
    else:
        header_index = line_index_for_offset(document, node.span.start)
    line = document.lines[header_index]
    raw_text = document.text[line.start + len(line.indent) : line.content_end]
    expected = node.raw_text or ""
    if raw_text != expected:
        raise unresolved_span_error()
    return header_index


def description_lines_range(document: TmdlDocument, node: TmdlNode) -> tuple[int, int]:
    """Return the inclusive source line range of an attached description block."""
    description = node.description
    if description is None:
        raise unresolved_span_error()
    return (
        line_index_for_offset(document, description.span.start),
        line_index_for_offset(document, description.span.end),
    )


def child_line_range(document: TmdlDocument, child: TmdlNode) -> tuple[int, int]:
    """Return the inclusive source line range of one child node."""
    start = line_index_for_offset(document, child.span.start)
    end = line_index_for_offset(document, child.full_span.end)
    if end < start:
        raise unresolved_span_error()
    return start, end


def find_flag(node: TmdlNode, key: str) -> TmdlNode | None:
    """Return a direct bare flag child matching ``key`` case-insensitively."""
    wanted = key.casefold()
    return next(
        (
            child
            for child in node.children
            if child.kind is NodeKind.FLAG
            and child.property_key is not None
            and child.property_key.casefold() == wanted
        ),
        None,
    )


def bool_property_value(prop: TmdlNode) -> bool:
    """Interpret a boolean property value, treating unknown text as true."""
    raw = (prop.value or "").strip().casefold()
    if raw in {"true", "1", "yes"}:
        return True
    return raw not in {"false", "0", "no"}


def properties_insertion_anchor(
    document: TmdlDocument,
    node: TmdlNode,
    header_index: int,
) -> int:
    """Return the line after which a new direct property should be inserted."""
    anchor_child = next(
        (
            child
            for child in reversed(node.children)
            if child.kind in {NodeKind.PROPERTY, NodeKind.FLAG}
        ),
        None,
    )
    if anchor_child is None:
        return header_index
    return line_index_for_offset(document, anchor_child.full_span.end)
