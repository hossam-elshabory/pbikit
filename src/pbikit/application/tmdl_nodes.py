"""Shared span-resolution helpers for line-oriented TMDL declaration edits."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pbikit.application.mutation import PlanRefusedError
from pbikit.application.tmdl_edit import (
    LineReplacement,
    apply_line_edits,
    line_index_for_offset,
)
from pbikit.domain.document import NodeKind
from pbikit.domain.values import ExpressionForm

if TYPE_CHECKING:
    from pbikit.domain.document import TmdlDocument, TmdlNode

__all__ = [
    "bool_property_value",
    "child_line_range",
    "description_lines_range",
    "equals_offset",
    "expression_end_line_index",
    "find_flag",
    "header_line_index",
    "insert_child_lines",
    "properties_insertion_anchor",
    "remove_declaration_text",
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


def expression_end_line_index(
    document: TmdlDocument,
    node: TmdlNode,
    header_index: int,
) -> int:
    """Return the last source line occupied by a declaration default expression."""
    if node.expression is None:
        return header_index
    if node.expression.form is ExpressionForm.INLINE:
        return header_index
    return line_index_for_offset(document, node.expression.raw_span.end)


def equals_offset(document: TmdlDocument, node: TmdlNode, header_index: int) -> int | None:
    """Return the source offset of the ``=`` token on a declaration header, if present."""
    line = document.lines[header_index]
    token_start = line.start + len(line.indent)
    header_text = document.text[token_start : line.content_end]
    position = len(node.keyword_raw or node.keyword or "")
    while position < len(header_text) and header_text[position] in " \t":
        position += 1
    name_raw = node.name_raw or (node.name.value if node.name is not None else "")
    position += len(name_raw)
    while position < len(header_text) and header_text[position] in " \t":
        position += 1
    if position < len(header_text) and header_text[position] == "=":
        return token_start + position
    return None


def insert_child_lines(
    document: TmdlDocument,
    parent: TmdlNode,
    block_lines: tuple[str, ...],
) -> str:
    """Insert a child declaration block after the parent's last child."""
    has_children = bool(parent.children)
    base_offset = parent.children[-1].full_span.end if has_children else parent.span.end
    base_line = document.lines[line_index_for_offset(document, base_offset)]
    eol = document.eol_style
    block_text = eol.join(block_lines)
    if base_line.eol == "":
        offset = base_line.content_end
        prefix = eol + (eol if has_children else "")
        return document.text[:offset] + prefix + block_text + document.text[offset:]
    offset = base_line.end
    prefix = eol if has_children else ""
    suffix = eol
    return document.text[:offset] + prefix + block_text + suffix + document.text[offset:]


def remove_declaration_text(document: TmdlDocument, node: TmdlNode) -> str:
    """Remove one declaration span and one adjacent blank line when it would double up."""
    start_line = line_index_for_offset(document, node.span.start)
    end_line = line_index_for_offset(document, node.full_span.end)
    if end_line < start_line:
        raise unresolved_span_error()
    previous_index = start_line - 1
    next_index = end_line + 1
    if (
        previous_index >= 0
        and next_index < len(document.lines)
        and document.lines[previous_index].is_blank
        and document.lines[next_index].is_blank
    ):
        end_line = next_index
    return apply_line_edits(
        document,
        replacements=(LineReplacement(start_line, end_line, ()),),
    )
