"""Pure line-oriented text edits over lossless TMDL documents."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from pbikit.application.mutation import PlanRefusedError

if TYPE_CHECKING:
    from pbikit.domain.document import TmdlDocument

__all__ = [
    "LineInsertion",
    "LineReplacement",
    "apply_line_edits",
    "line_index_for_offset",
]


@dataclass(frozen=True, slots=True)
class LineReplacement:
    """Replace an inclusive source line range with new line contents."""

    start_line: int
    end_line: int
    lines: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class LineInsertion:
    """Insert new line contents immediately before one original source line."""

    before_line: int
    lines: tuple[str, ...]


def line_index_for_offset(document: TmdlDocument, offset: int) -> int:
    """Resolve one character offset to its source line index or fail closed."""
    if 0 <= offset <= len(document.text):
        for index, line in enumerate(document.lines):
            if line.start <= offset <= line.content_end:
                return index
    raise PlanRefusedError(
        code="validation.failed",
        message="The target declaration span could not be resolved to one source line.",
        hint="Repair the target declaration and retry the mutation.",
    )


def _validate_replacements(
    document: TmdlDocument,
    replacements: tuple[LineReplacement, ...],
) -> dict[int, LineReplacement]:
    by_start: dict[int, LineReplacement] = {}
    previous_end = -1
    for replacement in sorted(replacements, key=lambda item: item.start_line):
        if not 0 <= replacement.start_line <= replacement.end_line < len(document.lines):
            msg = "line replacement range is outside the document"
            raise ValueError(msg)
        if replacement.start_line <= previous_end:
            msg = "line replacement ranges must not overlap"
            raise ValueError(msg)
        by_start[replacement.start_line] = replacement
        previous_end = replacement.end_line
    return by_start


def _group_insertions(
    document: TmdlDocument,
    insertions: tuple[LineInsertion, ...],
    replacements: dict[int, LineReplacement],
) -> dict[int, tuple[str, ...]]:
    grouped: dict[int, list[str]] = {}
    for insertion in insertions:
        if not 0 <= insertion.before_line <= len(document.lines):
            msg = "line insertion position is outside the document"
            raise ValueError(msg)
        for replacement in replacements.values():
            if replacement.start_line < insertion.before_line <= replacement.end_line:
                msg = "line insertion falls inside a replaced range"
                raise ValueError(msg)
        grouped.setdefault(insertion.before_line, []).extend(insertion.lines)
    return {position: tuple(lines) for position, lines in grouped.items()}


def apply_line_edits(
    document: TmdlDocument,
    *,
    replacements: tuple[LineReplacement, ...] = (),
    insertions: tuple[LineInsertion, ...] = (),
) -> str:
    """Apply non-overlapping line edits while preserving EOL style and final newline."""
    by_start = _validate_replacements(document, replacements)
    inserts = _group_insertions(document, insertions, by_start)
    original = [(document.text[line.start : line.content_end], line.eol) for line in document.lines]
    eol_style = document.eol_style or "\n"
    emitted: list[tuple[str, str, bool]] = []
    index = 0
    total = len(original)
    while index < total:
        emitted.extend((content, eol_style, False) for content in inserts.get(index, ()))
        replacement = by_start.get(index)
        if replacement is not None:
            emitted.extend((content, eol_style, False) for content in replacement.lines)
            index = replacement.end_line + 1
            continue
        content, eol = original[index]
        emitted.append((content, eol, True))
        index += 1
    appended = inserts.get(total, ())
    if appended and emitted and emitted[-1][2] and emitted[-1][1] == "":
        content, _, _ = emitted[-1]
        emitted[-1] = (content, eol_style, True)
    emitted.extend((content, eol_style, False) for content in appended)
    if not emitted:
        return ""
    last_content, last_eol, is_original = emitted[-1]
    if not is_original:
        emitted[-1] = (
            last_content,
            (last_eol or eol_style) if document.has_final_newline else "",
            False,
        )
    return "".join(content + eol for content, eol, _ in emitted)
