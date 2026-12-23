"""Canonical rendering helpers for newly authored TMDL content."""

from __future__ import annotations

import re

from pbikit.domain.refs import REF_KINDS
from pbikit.domain.values import ExpressionForm, QualifiedName, split_reference_segments

__all__ = [
    "BARE_NAME_PATTERN",
    "description_lines",
    "expression_form_and_lines",
    "normalize_expression_text",
    "normalize_newlines",
    "quote_name",
    "quote_text",
    "render_column_lines",
    "render_description",
    "render_measure_lines",
    "render_reference_name",
    "render_relationship_lines",
    "render_table_lines",
]

BARE_NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_TMDL_KEYWORDS = (
    "model",
    "database",
    "table",
    "column",
    "measure",
    "relationship",
    "hierarchy",
    "level",
    "partition",
    "culture",
    "cultureInfo",
    "role",
    "perspective",
    "perspectiveTable",
    "perspectiveColumn",
    "perspectiveMeasure",
    "perspectiveHierarchy",
    "calculationGroup",
    "calculationItem",
    "function",
    "expression",
    "annotation",
    "extendedProperty",
    "changedProperty",
    "dataSource",
    "queryGroup",
    "variation",
    "relatedColumnDetails",
    "kpi",
    "member",
    "tablePermission",
    "columnPermission",
    "refreshPolicy",
    "translations",
    "dataAccessOptions",
    "detailRowsDefinition",
    "dataCoverageDefinition",
    "ref",
)
_RESERVED_WORDS = frozenset(
    {keyword.casefold() for keyword in _TMDL_KEYWORDS}
    | {kind.casefold() for kind in REF_KINDS.values()}
)


def normalize_newlines(text: str) -> str:
    """Normalize CRLF and CR line breaks to LF without touching other whitespace."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def normalize_expression_text(text: str) -> str:
    """Normalize line endings and strip one trailing line break from an expression."""
    normalized = normalize_newlines(text)
    return normalized.removesuffix("\n")


def quote_name(name: str) -> str:
    """Quote one TMDL name canonically, preserving safe identifiers bare."""
    if BARE_NAME_PATTERN.fullmatch(name) and name.casefold() not in _RESERVED_WORDS:
        return name
    return "'" + name.replace("'", "''") + "'"


def quote_text(value: str) -> str:
    """Render a TMDL text property value as a canonical double-quoted string."""
    return '"' + value.replace('"', '""') + '"'


def description_lines(description: str | None) -> tuple[str, ...]:
    """Split supplied description text into lines ready for ``///`` rendering."""
    if description is None:
        return ()
    return tuple(normalize_newlines(description).split("\n"))


def render_description(description: str | None, indent: str) -> tuple[str, ...]:
    """Render a canonical ``///`` description block at ``indent``."""
    return tuple(
        f"{indent}///" if line == "" else f"{indent}/// {line}"
        for line in description_lines(description)
    )


def _can_inline(value: str) -> bool:
    return "\n" not in value and value != "" and value == value.strip() and value.strip() != "```"


def _leading_whitespace(line: str) -> str:
    return line[: len(line) - len(line.lstrip(" \t"))]


def _can_indent(value: str) -> bool:
    lines = value.split("\n")
    if not lines or lines[0] == "" or lines[-1] == "":
        return False
    for line in lines:
        if line.strip() == "```":
            return False
        if line != line.rstrip(" \t"):
            return False
        if line != "" and line.strip() == "":
            return False
    nonblank = [line for line in lines if line != ""]
    common = _leading_whitespace(nonblank[0])
    for line in nonblank[1:]:
        prefix = _leading_whitespace(line)
        limit = min(len(common), len(prefix))
        shared = 0
        while shared < limit and common[shared] == prefix[shared]:
            shared += 1
        common = common[:shared]
    return common == ""


def expression_form_and_lines(
    value: str,
    *,
    declaration_indent: str,
    indent_unit: str,
) -> tuple[ExpressionForm, tuple[str, ...]]:
    """Choose the canonical expression form and return its rendered body lines."""
    if _can_inline(value):
        return ExpressionForm.INLINE, (value,)
    if _can_indent(value):
        body_indent = declaration_indent + indent_unit * 2
        return (
            ExpressionForm.INDENTED,
            tuple("" if line == "" else f"{body_indent}{line}" for line in value.split("\n")),
        )
    body_indent = declaration_indent + indent_unit
    return (
        ExpressionForm.FENCED,
        tuple("" if line == "" else f"{body_indent}{line}" for line in value.split("\n")),
    )


def render_measure_lines(  # noqa: PLR0913 - one parameter per rendered measure field
    *,
    name: str,
    expression: str,
    description: str | None = None,
    format_string: str | None = None,
    display_folder: str | None = None,
    is_hidden: bool = False,
    declaration_indent: str,
    indent_unit: str,
) -> tuple[str, ...]:
    """Render a complete canonical measure declaration as lines without EOL."""
    lines: list[str] = list(render_description(description, declaration_indent))
    form, body = expression_form_and_lines(
        expression,
        declaration_indent=declaration_indent,
        indent_unit=indent_unit,
    )
    header = f"{declaration_indent}measure {quote_name(name)} ="
    if form is ExpressionForm.INLINE:
        header = f"{header} {body[0]}"
        lines.append(header)
    elif form is ExpressionForm.INDENTED:
        lines.append(header)
        lines.extend(body)
    else:
        lines.append(f"{header} ```")
        lines.extend(body)
        lines.append(f"{declaration_indent}{indent_unit}```")
    property_indent = declaration_indent + indent_unit
    if format_string is not None:
        lines.append(f"{property_indent}formatString: {quote_text(format_string)}")
    if display_folder is not None:
        lines.append(f"{property_indent}displayFolder: {quote_text(display_folder)}")
    if is_hidden:
        lines.append(f"{property_indent}isHidden")
    return tuple(lines)


def render_table_lines(
    *,
    name: str,
    description: str | None = None,
    declaration_indent: str = "",
) -> tuple[str, ...]:
    """Render a complete canonical table declaration as lines without EOL."""
    lines: list[str] = list(render_description(description, declaration_indent))
    lines.append(f"{declaration_indent}table {quote_name(name)}")
    return tuple(lines)


def render_reference_name(raw: str) -> str | None:
    """Render a plain or ``Table.Column`` reference value canonically, or ``None``."""
    segments = split_reference_segments(raw)
    match segments:
        case None:
            return None
        case (name,):
            return quote_name(name)
        case (table, column):
            return f"{quote_name(table)}.{quote_name(column)}"
        case _:
            return None


def _required_reference_name(raw: str) -> str:
    rendered = render_reference_name(raw)
    if rendered is None:
        msg = f"invalid column reference: {raw!r}"
        raise ValueError(msg)
    return rendered


def render_column_lines(  # noqa: C901, PLR0913 - one parameter per rendered column field
    *,
    name: str,
    expression: str | None = None,
    data_type: str | None = None,
    source_column: str | None = None,
    format_string: str | None = None,
    display_folder: str | None = None,
    summarize_by: str | None = None,
    sort_by_column: str | None = None,
    description: str | None = None,
    is_hidden: bool = False,
    declaration_indent: str,
    indent_unit: str,
) -> tuple[str, ...]:
    """Render a complete canonical column declaration as lines without EOL."""
    lines: list[str] = list(render_description(description, declaration_indent))
    header = f"{declaration_indent}column {quote_name(name)}"
    if expression is not None:
        form, body = expression_form_and_lines(
            expression,
            declaration_indent=declaration_indent,
            indent_unit=indent_unit,
        )
        expression_header = f"{header} ="
        if form is ExpressionForm.INLINE:
            lines.append(f"{expression_header} {body[0]}")
        elif form is ExpressionForm.INDENTED:
            lines.append(expression_header)
            lines.extend(body)
        else:
            lines.append(f"{expression_header} ```")
            lines.extend(body)
            lines.append(f"{declaration_indent}{indent_unit}```")
    else:
        lines.append(header)
    property_indent = declaration_indent + indent_unit
    if data_type is not None:
        lines.append(f"{property_indent}dataType: {data_type}")
    if source_column is not None:
        rendered_source = _required_reference_name(source_column)
        lines.append(f"{property_indent}sourceColumn: {rendered_source}")
    if format_string is not None:
        lines.append(f"{property_indent}formatString: {quote_text(format_string)}")
    if display_folder is not None:
        lines.append(f"{property_indent}displayFolder: {quote_text(display_folder)}")
    if summarize_by is not None:
        lines.append(f"{property_indent}summarizeBy: {summarize_by}")
    if sort_by_column is not None:
        rendered_sort = _required_reference_name(sort_by_column)
        lines.append(f"{property_indent}sortByColumn: {rendered_sort}")
    if is_hidden:
        lines.append(f"{property_indent}isHidden")
    return tuple(lines)


def render_relationship_lines(  # noqa: PLR0913 - one parameter per rendered relationship field
    *,
    identifier: str,
    from_column: QualifiedName,
    to_column: QualifiedName,
    from_cardinality: str | None = None,
    to_cardinality: str | None = None,
    cross_filtering_behavior: str | None = None,
    is_active: bool = True,
    description: str | None = None,
    declaration_indent: str = "",
    indent_unit: str = "\t",
) -> tuple[str, ...]:
    """Render a complete canonical relationship declaration as lines without EOL."""
    lines: list[str] = list(render_description(description, declaration_indent))
    lines.append(f"{declaration_indent}relationship {identifier}")
    property_indent = declaration_indent + indent_unit
    lines.append(
        f"{property_indent}fromColumn: "
        f"{quote_name(from_column.table.value)}.{quote_name(from_column.name.value)}"
    )
    lines.append(
        f"{property_indent}toColumn: "
        f"{quote_name(to_column.table.value)}.{quote_name(to_column.name.value)}"
    )
    if not is_active:
        lines.append(f"{property_indent}isActive: false")
    if (
        cross_filtering_behavior is not None
        and cross_filtering_behavior.casefold() != "onedirection"
    ):
        lines.append(f"{property_indent}crossFilteringBehavior: {cross_filtering_behavior}")
    if from_cardinality is not None and from_cardinality.casefold() != "many":
        lines.append(f"{property_indent}fromCardinality: {from_cardinality}")
    if to_cardinality is not None and to_cardinality.casefold() != "one":
        lines.append(f"{property_indent}toCardinality: {to_cardinality}")
    return tuple(lines)
