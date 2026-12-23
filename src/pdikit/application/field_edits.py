"""Shared declaration field edits and request validation helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

from pdikit.application.tmdl_edit import LineInsertion, LineReplacement
from pdikit.application.tmdl_nodes import (
    bool_property_value,
    child_line_range,
    description_lines_range,
    equals_offset,
    find_flag,
    properties_insertion_anchor,
    unresolved_span_error,
)
from pdikit.domain.tmdl_render import (
    expression_form_and_lines,
    quote_text,
    render_description,
    render_reference_name,
)
from pdikit.domain.values import ExpressionForm, parse_qualified_name
from pdikit.errors import PdikitError

if TYPE_CHECKING:
    from pdikit.domain.document import TmdlDocument, TmdlNode
    from pdikit.domain.values import ObjectName

__all__ = [
    "DeclarationEdits",
    "EditMode",
    "field_mode",
    "normalize_clear_fields",
    "rewrite_property_line",
]

_DEFAULT_PROPERTY_ORDER: tuple[str, ...] = ()


class EditMode(StrEnum):
    """Whether one requested field is kept, set, or cleared."""

    KEEP = "keep"
    SET = "set"
    CLEAR = "clear"


def field_mode(
    clear_fields: frozenset[str],
    field_name: str,
    value: object | None,
) -> EditMode:
    """Resolve one field's edit mode from the clear set and supplied value."""
    if field_name in clear_fields:
        return EditMode.CLEAR
    if value is not None:
        return EditMode.SET
    return EditMode.KEEP


def normalize_clear_fields(
    clear_fields: tuple[str, ...],
    allowed_fields: tuple[str, ...],
) -> tuple[str, ...]:
    """Validate and deduplicate repeatable ``--clear`` field names."""
    normalized: list[str] = []
    for raw in clear_fields:
        if raw not in allowed_fields:
            allowed = ", ".join(allowed_fields)
            raise PdikitError(
                code="cli.usage.invalid-value",
                message=f"Unknown --clear field '{raw}'.",
                hint=f"Use one of: {allowed}.",
            )
        if raw not in normalized:
            normalized.append(raw)
    return tuple(normalized)


def rewrite_property_line(
    document: TmdlDocument,
    prop: TmdlNode,
    value_text: str,
) -> tuple[int, int, str]:
    """Return the line replacement for one property value, preserving key spelling."""
    start, end = child_line_range(document, prop)
    line = document.lines[start]
    token_start = line.start + len(line.indent)
    key_raw = prop.property_key_raw or prop.property_key or ""
    position = token_start + len(key_raw)
    while position < line.content_end and document.text[position] in " \t":
        position += 1
    if position < line.content_end and document.text[position] in ":=":
        prefix = document.text[line.start : position + 1]
    else:
        prefix = f"{line.indent}{key_raw}{prop.delimiter or ':'}"
    return start, end, f"{prefix} {value_text}"


@dataclass(slots=True)
class DeclarationEdits:
    """Accumulate line edits for one declaration in original source coordinates."""

    document: TmdlDocument
    node: TmdlNode
    header_index: int
    expression_end_index: int
    declaration_indent: str
    property_indent: str
    unit: str
    property_order: tuple[str, ...] = _DEFAULT_PROPERTY_ORDER
    replacements: list[LineReplacement] = field(default_factory=list)
    insertions: list[LineInsertion] = field(default_factory=list)
    new_properties: dict[str, str] = field(default_factory=dict)

    def update_expression(self, desired_value: str | None, mode: EditMode) -> None:
        if mode is EditMode.KEEP:
            return
        if mode is EditMode.CLEAR:
            self._clear_expression()
            return
        if desired_value is not None:
            self._set_expression(desired_value)

    def _set_expression(self, desired_value: str) -> None:
        current = self.node.expression.value if self.node.expression is not None else None
        if current == desired_value:
            return
        line = self.document.lines[self.header_index]
        equals_pos = equals_offset(self.document, self.node, self.header_index)
        if equals_pos is None:
            header_prefix = self.document.text[line.start : line.content_end].rstrip(" \t")
            prefix = f"{header_prefix} ="
        else:
            prefix = self.document.text[line.start : equals_pos + 1]
        form, body = expression_form_and_lines(
            desired_value,
            declaration_indent=line.indent,
            indent_unit=self.unit,
        )
        if form is ExpressionForm.INLINE:
            new_lines: tuple[str, ...] = (f"{prefix} {body[0]}",)
        elif form is ExpressionForm.INDENTED:
            new_lines = (prefix, *body)
        else:
            closing = f"{line.indent}{self.unit}```"
            new_lines = (f"{prefix} ```", *body, closing)
        self.replacements.append(
            LineReplacement(self.header_index, self.expression_end_index, new_lines)
        )

    def _clear_expression(self) -> None:
        line = self.document.lines[self.header_index]
        equals_pos = equals_offset(self.document, self.node, self.header_index)
        if self.node.expression is None and equals_pos is None:
            return
        if equals_pos is None:
            raise unresolved_span_error()
        prefix = self.document.text[line.start : equals_pos].rstrip(" \t")
        self.replacements.append(
            LineReplacement(self.header_index, self.expression_end_index, (prefix,))
        )

    def update_description(self, desired: str | None, mode: EditMode) -> None:
        if mode is EditMode.KEEP:
            return
        if mode is EditMode.CLEAR:
            self._clear_description()
            return
        if desired is not None:
            self._set_description(desired)

    def _set_description(self, desired: str) -> None:
        existing = self.node.description.text if self.node.description is not None else None
        if desired == existing:
            return
        rendered = render_description(desired, self.declaration_indent)
        if self.node.description is not None:
            start, end = description_lines_range(self.document, self.node)
            self.replacements.append(LineReplacement(start, end, rendered))
        else:
            self.insertions.append(LineInsertion(self.header_index, rendered))

    def _clear_description(self) -> None:
        if self.node.description is None:
            return
        start, end = description_lines_range(self.document, self.node)
        self.replacements.append(LineReplacement(start, end, ()))

    def update_text_property(
        self,
        canonical_key: str,
        desired: str | None,
        mode: EditMode,
    ) -> None:
        if mode is EditMode.KEEP:
            return
        if mode is EditMode.CLEAR:
            self._clear_property(canonical_key)
            return
        if desired is None:
            return
        prop = self.node.find_property(canonical_key)
        quoted = quote_text(desired)
        if prop is None:
            self.new_properties[canonical_key] = f"{self.property_indent}{canonical_key}: {quoted}"
        elif prop.value != desired:
            start, end, line = rewrite_property_line(self.document, prop, quoted)
            self.replacements.append(LineReplacement(start, end, (line,)))

    def update_enum_property(
        self,
        canonical_key: str,
        desired: str | None,
        mode: EditMode,
    ) -> None:
        if mode is EditMode.KEEP:
            return
        if mode is EditMode.CLEAR:
            self._clear_property(canonical_key)
            return
        if desired is None:
            return
        prop = self.node.find_property(canonical_key)
        if prop is None:
            self.new_properties[canonical_key] = f"{self.property_indent}{canonical_key}: {desired}"
        elif (prop.value or "").casefold() != desired.casefold():
            start, end, line = rewrite_property_line(self.document, prop, desired)
            self.replacements.append(LineReplacement(start, end, (line,)))

    def update_reference_property(
        self,
        canonical_key: str,
        desired_raw: str | None,
        table_name: ObjectName,
        mode: EditMode,
    ) -> None:
        if mode is EditMode.KEEP:
            return
        if mode is EditMode.CLEAR:
            self._clear_property(canonical_key)
            return
        if desired_raw is None:
            return
        rendered = render_reference_name(desired_raw)
        if rendered is None:
            raise PdikitError(
                code="cli.usage.invalid-value",
                message=f"Invalid reference '{desired_raw}'.",
                hint="Use a column name or Table.Column with valid segments.",
            )
        prop = self.node.find_property(canonical_key)
        desired_parsed = parse_qualified_name(desired_raw, default_table=table_name)
        if prop is None:
            self.new_properties[canonical_key] = (
                f"{self.property_indent}{canonical_key}: {rendered}"
            )
            return
        existing_parsed = parse_qualified_name(prop.value or "", default_table=table_name)
        if existing_parsed != desired_parsed:
            start, end, line = rewrite_property_line(self.document, prop, rendered)
            self.replacements.append(LineReplacement(start, end, (line,)))

    def update_hidden(self, *, desired: bool | None, mode: EditMode) -> None:
        if mode is EditMode.KEEP:
            return
        if mode is EditMode.CLEAR:
            self._clear_hidden()
            return
        if desired is None:
            return
        prop = self.node.find_property("isHidden")
        flag = find_flag(self.node, "isHidden")
        current = bool_property_value(prop) if prop is not None else flag is not None
        if desired == current:
            return
        if desired:
            if prop is not None:
                start, end = child_line_range(self.document, prop)
                line = self.document.lines[start]
                key_raw = prop.property_key_raw or "isHidden"
                self.replacements.append(LineReplacement(start, end, (f"{line.indent}{key_raw}",)))
            else:
                self.new_properties["isHidden"] = f"{self.property_indent}isHidden"
            return
        self._clear_hidden()

    def _clear_property(self, canonical_key: str) -> None:
        prop = self.node.find_property(canonical_key)
        if prop is None:
            return
        start, end = child_line_range(self.document, prop)
        self.replacements.append(LineReplacement(start, end, ()))

    def _clear_hidden(self) -> None:
        prop = self.node.find_property("isHidden")
        flag = find_flag(self.node, "isHidden")
        for child in (prop, flag):
            if child is not None:
                start, end = child_line_range(self.document, child)
                self.replacements.append(LineReplacement(start, end, ()))

    def finish(self) -> None:
        if not self.new_properties:
            return
        order = self.property_order or tuple(self.new_properties)
        ordered = tuple(self.new_properties[key] for key in order if key in self.new_properties)
        anchor = properties_insertion_anchor(
            self.document,
            self.node,
            self.expression_end_index,
        )
        self.insertions.append(LineInsertion(anchor + 1, ordered))
