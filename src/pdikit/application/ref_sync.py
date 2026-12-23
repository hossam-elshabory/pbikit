"""Lossless ``model.tmdl`` ref-line synchronization helpers."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pdikit.application.tmdl_edit import (
    LineInsertion,
    LineReplacement,
    apply_line_edits,
    line_index_for_offset,
)
from pdikit.domain.document import NodeKind
from pdikit.domain.refs import canonical_ref_kind, ref_kind_display
from pdikit.domain.tmdl_render import quote_name
from pdikit.domain.values import ObjectName

if TYPE_CHECKING:
    from pdikit.domain.document import TmdlDocument, TmdlNode

__all__ = [
    "apply_ref_add",
    "apply_ref_remove",
    "find_ref_nodes",
]


def _kind_key(raw: str) -> str:
    folded = raw.casefold()
    if folded in {"culture", "cultureinfo"}:
        return "cultureinfo"
    canonical = canonical_ref_kind(raw)
    return canonical.casefold() if canonical is not None else folded


def _root_ref_nodes(document: TmdlDocument) -> tuple[TmdlNode, ...]:
    return tuple(node for node in document.nodes if node.kind is NodeKind.REF)


def find_ref_nodes(
    document: TmdlDocument,
    *,
    kind: str,
    name: str,
) -> tuple[TmdlNode, ...]:
    """Return root ref lines matching ``kind`` and ``name`` case-insensitively."""
    target_kind = _kind_key(kind)
    target_name = ObjectName(name)
    return tuple(
        node
        for node in _root_ref_nodes(document)
        if node.ref_kind is not None
        and _kind_key(node.ref_kind) == target_kind
        and node.ref_name == target_name
    )


def _same_kind(node: TmdlNode, target_kind: str) -> bool:
    return node.ref_kind is not None and _kind_key(node.ref_kind) == target_kind


def _ref_line(kind: str, name: str) -> str:
    return f"ref {ref_kind_display(kind)} {quote_name(name)}"


def apply_ref_add(document: TmdlDocument, *, kind: str, name: str) -> str:
    """Return document text with a new ref line appended in canonical grouping."""
    ref_nodes = _root_ref_nodes(document)
    target_kind = _kind_key(kind)
    ref_line = _ref_line(kind, name)
    same_kind = tuple(node for node in ref_nodes if _same_kind(node, target_kind))
    if same_kind:
        anchor = line_index_for_offset(document, same_kind[-1].span.start)
        return apply_line_edits(
            document,
            insertions=(LineInsertion(anchor + 1, (ref_line,)),),
        )
    if ref_nodes:
        anchor = line_index_for_offset(document, ref_nodes[-1].span.start)
        return apply_line_edits(
            document,
            insertions=(LineInsertion(anchor + 1, ("", ref_line)),),
        )
    last_content = next(
        (
            index
            for index in range(len(document.lines) - 1, -1, -1)
            if not document.lines[index].is_blank
        ),
        None,
    )
    if last_content is None:
        return apply_line_edits(
            document,
            insertions=(LineInsertion(0, (ref_line,)),),
        )
    has_trailing_blank = last_content + 1 < len(document.lines)
    lines = (ref_line,) if has_trailing_blank else ("", ref_line)
    return apply_line_edits(
        document,
        insertions=(LineInsertion(len(document.lines), lines),),
    )


def apply_ref_remove(document: TmdlDocument, node: TmdlNode) -> str:
    """Return document text with one ref line removed and grouping adjusted."""
    line_index = line_index_for_offset(document, node.span.start)
    ref_lines = {
        line_index_for_offset(document, ref.span.start) for ref in _root_ref_nodes(document)
    }
    group_empties = line_index - 1 not in ref_lines and line_index + 1 not in ref_lines
    start_line = line_index
    end_line = line_index
    if group_empties:
        if line_index + 1 < len(document.lines) and document.lines[line_index + 1].is_blank:
            end_line = line_index + 1
        elif line_index - 1 >= 0 and document.lines[line_index - 1].is_blank:
            start_line = line_index - 1
    return apply_line_edits(
        document,
        replacements=(LineReplacement(start_line, end_line, ()),),
    )
