"""Lossless TMDL document value types with span-preserving syntax nodes."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pdikit.domain.values import DocumentId, Expression, ObjectName, SourceRef

__all__ = [
    "DescriptionBlock",
    "IndentStyle",
    "NodeKind",
    "TmdlDocument",
    "TmdlLine",
    "TmdlNode",
    "TriviaLine",
]


class NodeKind(StrEnum):
    """The kind of one TMDL syntax node."""

    DECLARATION = "declaration"
    PROPERTY = "property"
    FLAG = "flag"
    REF = "ref"
    DESCRIPTION = "description"
    COMMENT = "comment"
    OPAQUE = "opaque"


class IndentStyle(StrEnum):
    """The indentation unit a document uses."""

    TABS = "tabs"
    SPACES = "spaces"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class TmdlLine:
    """One decoded source line with its exact line ending and indentation."""

    start: int
    content_end: int
    end: int
    eol: str
    indent: str

    @property
    def is_blank(self) -> bool:
        return self.start + len(self.indent) >= self.content_end


@dataclass(frozen=True, slots=True)
class TriviaLine:
    """A blank source line preserved as trivia."""

    span: SourceRef


@dataclass(frozen=True, slots=True)
class DescriptionBlock:
    """A contiguous run of ``///`` lines attached to or detached from a declaration."""

    span: SourceRef
    lines: tuple[str, ...]

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


@dataclass(frozen=True, slots=True)
class TmdlNode:
    """A span-preserving syntax node in the document tree."""

    kind: NodeKind
    span: SourceRef
    full_span: SourceRef
    keyword: str | None = None
    keyword_raw: str | None = None
    name: ObjectName | None = None
    name_raw: str | None = None
    expression: Expression | None = None
    property_key: str | None = None
    property_key_raw: str | None = None
    delimiter: str | None = None
    value: str | None = None
    value_raw: str | None = None
    ref_kind: str | None = None
    ref_name: ObjectName | None = None
    description: DescriptionBlock | None = None
    raw_text: str | None = None
    children: tuple[TmdlNode, ...] = ()

    @property
    def is_declaration(self) -> bool:
        return self.kind is NodeKind.DECLARATION

    @property
    def is_property(self) -> bool:
        return self.kind is NodeKind.PROPERTY

    @property
    def is_flag(self) -> bool:
        return self.kind is NodeKind.FLAG

    def children_of(self, kind: NodeKind) -> tuple[TmdlNode, ...]:
        """Return direct children matching ``kind`` in source order."""
        return tuple(child for child in self.children if child.kind is kind)

    def find_property(self, key: str) -> TmdlNode | None:
        """Return the first direct property whose key matches case-insensitively."""
        wanted = key.casefold()
        for child in self.children:
            if (
                child.kind is NodeKind.PROPERTY
                and child.property_key is not None
                and child.property_key.casefold() == wanted
            ):
                return child
        return None

    def has_flag(self, key: str) -> bool:
        """Return whether a direct bare flag with ``key`` exists."""
        wanted = key.casefold()
        return any(
            child.kind is NodeKind.FLAG
            and child.property_key is not None
            and child.property_key.casefold() == wanted
            for child in self.children
        )

    def walk(self) -> tuple[TmdlNode, ...]:
        """Return this node and all descendants in source order without recursion."""
        nodes: list[TmdlNode] = []
        stack: list[TmdlNode] = [self]
        while stack:
            node = stack.pop()
            nodes.append(node)
            stack.extend(reversed(node.children))
        return tuple(nodes)


@dataclass(frozen=True, slots=True)
class TmdlDocument:
    """One TMDL file held as original decoded text plus its span tree."""

    document_id: DocumentId
    text: str
    has_bom: bool
    eol_style: str
    has_final_newline: bool
    indent_style: IndentStyle
    indent_width: int
    lines: tuple[TmdlLine, ...]
    nodes: tuple[TmdlNode, ...]
    trivia: tuple[TriviaLine, ...]

    def render_text(self) -> str:
        """Return the document text unchanged; untouched regions are never re-rendered."""
        return self.text

    def to_bytes(self) -> bytes:
        """Return the original UTF-8 bytes including the optional BOM."""
        encoded = self.text.encode("utf-8")
        if self.has_bom:
            return b"\xef\xbb\xbf" + encoded
        return encoded

    def top_level_declarations(self) -> tuple[TmdlNode, ...]:
        """Return root declarations in document order."""
        return tuple(node for node in self.nodes if node.kind is NodeKind.DECLARATION)

    def all_declarations(self) -> tuple[TmdlNode, ...]:
        """Return every declaration in document order, including nested ones."""
        found: list[TmdlNode] = []
        for node in self.nodes:
            found.extend(
                descendant for descendant in node.walk() if descendant.kind is NodeKind.DECLARATION
            )
        return tuple(found)
