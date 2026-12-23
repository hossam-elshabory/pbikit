"""Hand-written lossless TMDL scanner producing a span-preserving document tree."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from pbikit.adapters.tmdl.syntax import (
    BARE_DECLARATION_KEYWORDS,
    COLON_PROPERTY,
    EQUALS_PROPERTY,
    EXPRESSION_PROPERTY_LANGUAGES,
    IDENTIFIER,
    REF_KIND,
    REF_PREFIX,
    SIMPLE_DEFAULT_KEYWORDS,
    ParsedName,
    canonical_keyword,
    canonical_property,
    canonical_ref_kind,
    enum_canonical,
    expression_language_for_declaration,
    expression_language_for_property,
    parse_name,
    parse_text_value,
)
from pbikit.domain.diagnostics import DetailValue, Diagnostic
from pbikit.domain.document import (
    DescriptionBlock,
    IndentStyle,
    NodeKind,
    TmdlDocument,
    TmdlLine,
    TmdlNode,
    TriviaLine,
)
from pbikit.domain.values import (
    DocumentId,
    Expression,
    ExpressionForm,
    ExpressionLanguage,
    ObjectName,
    Severity,
    SourceRef,
)

if TYPE_CHECKING:
    from re import Match

__all__ = ["ParsedTmdl", "parse_tmdl", "read_tmdl"]

_UTF8_BOM = b"\xef\xbb\xbf"
_HARD_MIXED_INDENT = "tmdl.syntax.mixed-indentation"
_HARD_BAD_INDENT = "tmdl.syntax.bad-indent"
_HARD_UNCLOSED_QUOTE = "tmdl.syntax.unclosed-quote"
_HARD_UNCLOSED_FENCE = "tmdl.syntax.unclosed-fence"
_HARD_UNCLOSED_EXPRESSION = "tmdl.syntax.unclosed-expression"
_HARD_ENCODING = "tmdl.encoding.unsupported"
_WARN_DETACHED_DESCRIPTION = "tmdl.detached-description"
_WARN_DOCUMENT_COMMENT = "tmdl.document-comment"
_WARN_LEGACY_DELIMITER = "tmdl.legacy-delimiter"
_WARN_LEGACY_QUOTING = "tmdl.legacy-quoting"
_WARN_LEGACY_CULTURE = "tmdl.legacy-culture-spelling"
_WARN_NONCANONICAL_CASING = "tmdl.noncanonical-casing"
_WARN_UNKNOWN_PROPERTY = "tmdl.unknown-property"
_WARN_UNKNOWN_ENUM = "tmdl.unknown-enum-value"
_MIXED_HINT = "Use tabs consistently or spaces consistently within a file."
_DESCRIPTION_HINT = "Place the /// lines directly above a declaration at the same indentation."
_NAME_HINT = "Quote names containing spaces or punctuation, and separate properties by new lines."


@dataclass(frozen=True, slots=True)
class ParsedTmdl:
    """The parsed document plus diagnostics produced while scanning it."""

    document: TmdlDocument
    diagnostics: tuple[Diagnostic, ...]


@dataclass(slots=True)
class _BuildNode:
    kind: NodeKind
    depth: int
    start: int
    end: int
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
    children: list[_BuildNode] = field(default_factory=list)


def _split_lines(text: str) -> tuple[TmdlLine, ...]:
    lines: list[TmdlLine] = []
    index = 0
    length = len(text)
    while index < length:
        start = index
        while index < length and text[index] not in "\r\n":
            index += 1
        content_end = index
        if index < length:
            if text[index] == "\r" and index + 1 < length and text[index + 1] == "\n":
                eol = "\r\n"
                index += 2
            else:
                eol = text[index]
                index += 1
        else:
            eol = ""
        indent_end = start
        while indent_end < content_end and text[indent_end] in " \t":
            indent_end += 1
        lines.append(
            TmdlLine(
                start=start,
                content_end=content_end,
                end=index,
                eol=eol,
                indent=text[start:indent_end],
            )
        )
    return tuple(lines)


def read_tmdl(
    document_id: DocumentId,
    data: bytes,
) -> ParsedTmdl:
    """Decode UTF-8 bytes (optional BOM) and scan one TMDL document.

    Unsupported encodings return a fail-closed diagnostic and an empty placeholder
    document so callers never raise for model content.
    """
    has_bom = data.startswith(_UTF8_BOM)
    payload = data[len(_UTF8_BOM) :] if has_bom else data
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        return _encoding_failure(
            document_id,
            "The TMDL file is not valid UTF-8.",
            ("byte_offset", exc.start),
        )
    if "\x00" in text:
        return _encoding_failure(
            document_id,
            "The TMDL file contains NUL bytes and is not supported UTF-8 text.",
            ("character_offset", text.index("\x00")),
        )
    return parse_tmdl(document_id, text, has_bom=has_bom)


def _encoding_failure(
    document_id: DocumentId,
    message: str,
    detail: tuple[str, int],
) -> ParsedTmdl:
    empty = parse_tmdl(document_id, "", has_bom=False)
    diagnostic = Diagnostic(
        id=_HARD_ENCODING,
        severity=Severity.ERROR,
        message=message,
        hint="Save the file as UTF-8 (with or without a BOM).",
        source=SourceRef(
            document=document_id,
            start=0,
            end=0,
            start_line=1,
            start_column=1,
            end_line=1,
            end_column=1,
        ),
        details=(detail,),
    )
    return ParsedTmdl(
        document=empty.document,
        diagnostics=(*empty.diagnostics, diagnostic),
    )


def parse_tmdl(
    document_id: DocumentId,
    text: str,
    *,
    has_bom: bool = False,
) -> ParsedTmdl:
    """Scan decoded TMDL text into a lossless document tree."""
    lines = _split_lines(text)
    parser = _Parser(document_id=document_id, text=text, lines=lines)
    return parser.parse(has_bom=has_bom)


class _Parser:
    __slots__ = (
        "_diagnostics",
        "_document_id",
        "_indent_style",
        "_indent_width",
        "_line_starts",
        "_lines",
        "_pending_description",
        "_pending_description_indent",
        "_roots",
        "_stack",
        "_text",
    )

    def __init__(self, *, document_id: DocumentId, text: str, lines: tuple[TmdlLine, ...]) -> None:
        self._document_id = document_id
        self._text = text
        self._lines = lines
        starts = [line.start for line in lines]
        if not starts or (lines and lines[-1].eol):
            starts.append(len(text))
        self._line_starts = starts
        self._diagnostics: list[Diagnostic] = []
        self._indent_style = IndentStyle.NONE
        self._indent_width = 1
        self._roots: list[_BuildNode] = []
        self._stack: list[tuple[int, _BuildNode]] = []
        self._pending_description: DescriptionBlock | None = None
        self._pending_description_indent = ""

    def parse(self, *, has_bom: bool) -> ParsedTmdl:
        i = 0
        while i < len(self._lines):
            i = self._parse_line(i)
        document = TmdlDocument(
            document_id=self._document_id,
            text=self._text,
            has_bom=has_bom,
            eol_style=self._eol_style(),
            has_final_newline=self._has_final_newline(),
            indent_style=self._indent_style,
            indent_width=self._indent_width,
            lines=self._lines,
            nodes=tuple(self._freeze(node) for node in self._roots),
            trivia=self._trivia(),
        )
        return ParsedTmdl(document=document, diagnostics=tuple(self._diagnostics))

    def _eol_style(self) -> str:
        for line in self._lines:
            if line.eol:
                return line.eol
        return "\n"

    def _has_final_newline(self) -> bool:
        return bool(self._lines and self._lines[-1].eol)

    def _trivia(self) -> tuple[TriviaLine, ...]:
        return tuple(
            TriviaLine(span=self._ref(line.start, line.content_end))
            for line in self._lines
            if line.is_blank
        )

    def _ref(self, start: int, end: int) -> SourceRef:
        clamped_start = max(0, min(start, len(self._text)))
        clamped_end = max(clamped_start, min(end, len(self._text)))
        start_line, start_column = self._position(clamped_start)
        end_line, end_column = self._position(clamped_end)
        return SourceRef(
            document=self._document_id,
            start=clamped_start,
            end=clamped_end,
            start_line=start_line,
            start_column=start_column,
            end_line=end_line,
            end_column=end_column,
        )

    def _position(self, offset: int) -> tuple[int, int]:
        index = bisect_right(self._line_starts, offset) - 1
        index = max(0, index)
        line_start = self._line_starts[index]
        return index + 1, offset - line_start + 1

    def _diagnose(  # noqa: PLR0913
        self,
        diagnostic_id: str,
        severity: Severity,
        message: str,
        *,
        start: int,
        end: int | None = None,
        hint: str | None = None,
        details: tuple[tuple[str, DetailValue], ...] = (),
    ) -> None:
        self._diagnostics.append(
            Diagnostic(
                id=diagnostic_id,
                severity=severity,
                message=message,
                hint=hint,
                source=self._ref(start, start if end is None else end),
                details=details,
            )
        )

    def _rest(self, line: TmdlLine) -> str:
        return self._text[line.start + len(line.indent) : line.content_end]

    def _token_start(self, line: TmdlLine) -> int:
        return line.start + len(line.indent)

    def _next_nonblank(self, start: int) -> int | None:
        for index in range(start, len(self._lines)):
            if not self._lines[index].is_blank:
                return index
        return None

    def _parse_line(self, index: int) -> int:
        line = self._lines[index]
        if line.is_blank:
            return index + 1
        rest_start = self._token_start(line)
        rest = self._rest(line)
        depth = self._structural_depth(line)
        if rest.startswith("///"):
            return self._handle_description_block(index, depth)
        if rest.startswith(("//", "--")):
            return self._handle_comment(index, depth, rest_start, rest)
        if REF_PREFIX.match(rest):
            return self._handle_ref(index, depth, rest_start, rest)
        if COLON_PROPERTY.match(rest):
            return self._handle_colon_property(index, depth, rest_start, rest)
        return self._handle_non_property(index, depth, rest_start, rest)

    def _expected_depth(self) -> int:
        if self._stack:
            return self._stack[-1][0] + 1
        return 0

    def _structural_depth(self, line: TmdlLine) -> int:
        prefix = line.indent
        if prefix == "":
            return 0
        has_tab = "\t" in prefix
        has_space = " " in prefix
        if has_tab and has_space:
            self._diagnose(
                _HARD_MIXED_INDENT,
                Severity.ERROR,
                "Indentation mixes tabs and spaces on one line.",
                start=line.start,
                end=line.start + len(prefix),
                hint=_MIXED_HINT,
            )
            return self._expected_depth()
        if has_tab:
            if self._indent_style is IndentStyle.SPACES:
                self._diagnose(
                    _HARD_MIXED_INDENT,
                    Severity.ERROR,
                    "Indentation mixes tab-indented and space-indented lines.",
                    start=line.start,
                    end=line.start + len(prefix),
                    hint=_MIXED_HINT,
                )
            elif self._indent_style is IndentStyle.NONE:
                self._indent_style = IndentStyle.TABS
                self._indent_width = 1
            return len(prefix)
        if self._indent_style is IndentStyle.TABS:
            self._diagnose(
                _HARD_MIXED_INDENT,
                Severity.ERROR,
                "Indentation mixes tab-indented and space-indented lines.",
                start=line.start,
                end=line.start + len(prefix),
                hint=_MIXED_HINT,
            )
            return self._expected_depth()
        if self._indent_style is IndentStyle.NONE:
            self._indent_style = IndentStyle.SPACES
            self._indent_width = len(prefix)
        width = max(self._indent_width, 1)
        if len(prefix) % width != 0:
            self._diagnose(
                _HARD_BAD_INDENT,
                Severity.ERROR,
                f"Indentation of {len(prefix)} spaces is not a multiple of {width}.",
                start=line.start,
                end=line.start + len(prefix),
                hint=f"Indent each level by exactly {width} spaces.",
            )
        return max(1, len(prefix) // width)

    def _peek_depth(self, line: TmdlLine) -> int:
        prefix = line.indent
        if prefix == "":
            return 0
        if self._indent_style is IndentStyle.TABS:
            if "\t" in prefix:
                return prefix.count("\t")
            return max(1, len(prefix) // max(self._indent_width, 1))
        if self._indent_style is IndentStyle.SPACES:
            width = max(self._indent_width, 1)
            return max(1, len(prefix) // width)
        if "\t" in prefix:
            return prefix.count("\t")
        return 1

    def _attach(self, node: _BuildNode) -> None:
        depth = node.depth
        while self._stack and self._stack[-1][0] >= depth:
            self._stack.pop()
        if self._stack:
            parent_depth, parent = self._stack[-1]
            if depth != parent_depth + 1:
                self._diagnose(
                    _HARD_BAD_INDENT,
                    Severity.ERROR,
                    f"Indentation jumps from level {parent_depth} to level {depth}.",
                    start=node.start,
                    end=node.start,
                    hint="Indent each child declaration by exactly one indent unit.",
                )
            parent.children.append(node)
        else:
            if depth != 0:
                self._diagnose(
                    _HARD_BAD_INDENT,
                    Severity.ERROR,
                    "Unexpected indentation with no parent declaration.",
                    start=node.start,
                    end=node.start,
                    hint="Remove the extra indentation or add a parent declaration.",
                )
            self._roots.append(node)
        if node.kind in {NodeKind.DECLARATION, NodeKind.OPAQUE}:
            self._stack.append((depth, node))

    def _handle_description_block(self, index: int, depth: int) -> int:
        block_indent = self._lines[index].indent
        j = index
        texts: list[str] = []
        while j < len(self._lines):
            line = self._lines[j]
            if line.is_blank or line.indent != block_indent:
                break
            rest = self._rest(line)
            if not rest.startswith("///"):
                break
            text = rest[3:]
            text = text.removeprefix(" ")
            texts.append(text)
            j += 1
        start_line = self._lines[index]
        end_line = self._lines[j - 1]
        block = DescriptionBlock(
            span=self._ref(self._token_start(start_line), end_line.content_end),
            lines=tuple(texts),
        )
        if j < len(self._lines) and self._starts_declaration(self._lines[j], block_indent):
            self._pending_description = block
            self._pending_description_indent = block_indent
            return j
        self._diagnose(
            _WARN_DETACHED_DESCRIPTION,
            Severity.WARNING,
            "Description block is not attached to a declaration.",
            start=block.span.start,
            end=block.span.end,
            hint="Place the /// lines directly above a declaration at the same indentation.",
        )
        node = _BuildNode(
            kind=NodeKind.DESCRIPTION,
            depth=depth,
            start=block.span.start,
            end=block.span.end,
            description=block,
            raw_text="\n".join(f"/// {text}" for text in texts),
        )
        self._attach(node)
        return j

    def _starts_declaration(self, line: TmdlLine, required_indent: str) -> bool:
        if line.is_blank or line.indent != required_indent:
            return False
        rest = self._rest(line)
        if rest.startswith(("///", "//", "--")) or REF_PREFIX.match(rest) is not None:
            return False
        if COLON_PROPERTY.match(rest):
            return False
        match = IDENTIFIER.match(rest)
        if match is None:
            return False
        canonical = canonical_keyword(match.group(0))
        if canonical is None:
            return False
        after = rest[match.end() :].lstrip(" \t")
        return self._is_declaration_shape(canonical, after)

    def _is_declaration_shape(self, canonical_keyword_value: str, after: str) -> bool:
        if after == "":
            return True
        if after.startswith("="):
            return canonical_keyword_value in BARE_DECLARATION_KEYWORDS
        return True

    def _handle_comment(self, index: int, depth: int, rest_start: int, rest: str) -> int:
        end = self._lines[index].content_end
        self._diagnose(
            _WARN_DOCUMENT_COMMENT,
            Severity.WARNING,
            "Document-level comment was preserved as opaque trivia.",
            start=rest_start,
            end=end,
            hint="TMDL has no standard document comment; the line is preserved unchanged.",
        )
        node = _BuildNode(
            kind=NodeKind.COMMENT,
            depth=depth,
            start=rest_start,
            end=end,
            raw_text=rest,
        )
        self._attach(node)
        return index + 1

    def _handle_ref(self, index: int, depth: int, rest_start: int, rest: str) -> int:
        line = self._lines[index]
        prefix = REF_PREFIX.match(rest)
        assert prefix is not None  # noqa: S101 - guarded by caller
        args = prefix.group(1)
        kind_match = REF_KIND.match(args)
        node = _BuildNode(
            kind=NodeKind.REF,
            depth=depth,
            start=rest_start,
            end=line.content_end,
            raw_text=rest,
        )
        if kind_match is None:
            self._diagnose(
                _HARD_UNCLOSED_QUOTE,
                Severity.ERROR,
                "ref line is missing an object kind and name.",
                start=rest_start,
                end=line.content_end,
                hint="Use 'ref <kind> <name>'.",
            )
            self._attach(node)
            return index + 1
        kind_raw = kind_match.group(1)
        kind_start = rest_start + prefix.start(1)
        canonical = canonical_ref_kind(kind_raw)
        if canonical is None:
            self._diagnose(
                _WARN_UNKNOWN_PROPERTY,
                Severity.WARNING,
                f"Unknown ref kind '{kind_raw}' was preserved.",
                start=kind_start,
                end=kind_start + len(kind_raw),
                hint="Unknown constructs are preserved unchanged.",
            )
        elif kind_raw.casefold() == "culture":
            self._diagnose(
                _WARN_LEGACY_CULTURE,
                Severity.WARNING,
                "The 'ref culture' spelling is legacy; canonical TMDL uses 'ref cultureInfo'.",
                start=kind_start,
                end=kind_start + len(kind_raw),
                hint="Existing spelling is preserved unchanged.",
            )
        elif kind_raw != canonical:
            self._diagnose(
                _WARN_NONCANONICAL_CASING,
                Severity.WARNING,
                f"Ref kind '{kind_raw}' should be written '{canonical}'.",
                start=kind_start,
                end=kind_start + len(kind_raw),
                hint="Existing spelling is preserved unchanged.",
            )
        name_part = kind_match.group(2)
        if name_part is None:
            self._diagnose(
                _HARD_UNCLOSED_QUOTE,
                Severity.ERROR,
                "ref line is missing an object name.",
                start=rest_start,
                end=line.content_end,
                hint="Add the referenced object name.",
            )
            node.ref_kind = kind_raw
            self._attach(node)
            return index + 1
        name_offset_in_args = kind_match.start(2)
        name_start = rest_start + prefix.start(1) + name_offset_in_args
        parsed = parse_name(name_part)
        self._report_name_problems(parsed, name_start, line.content_end)
        if name_part.startswith('"'):
            self._diagnose_legacy_quoting(name_start, name_part, parsed)
        node.ref_kind = kind_raw
        node.ref_name = parsed.name
        node.name = parsed.name
        self._attach(node)
        return index + 1

    def _report_name_problems(self, parsed: ParsedName, name_start: int, line_end: int) -> None:
        if parsed.problem == "unclosed-quote":
            self._diagnose(
                _HARD_UNCLOSED_QUOTE,
                Severity.ERROR,
                "Quoted name is not closed.",
                start=name_start,
                end=line_end,
                hint="Close the single-quoted name and double any embedded apostrophes.",
            )
        elif parsed.problem == "unquoted-whitespace":
            self._diagnose(
                _HARD_UNCLOSED_QUOTE,
                Severity.ERROR,
                "Unquoted name contains whitespace or unexpected text.",
                start=name_start,
                end=line_end,
                hint="Wrap names containing spaces or punctuation in single quotes.",
            )
        elif parsed.problem == "missing":
            self._diagnose(
                _HARD_UNCLOSED_QUOTE,
                Severity.ERROR,
                "Object name is missing.",
                start=name_start,
                end=line_end,
                hint="Add an object name after the declaration keyword.",
            )
        elif parsed.problem == "empty-name":
            self._diagnose(
                _HARD_UNCLOSED_QUOTE,
                Severity.ERROR,
                "Object name must not be empty.",
                start=name_start,
                end=line_end,
                hint="Provide a non-empty object name.",
            )

    def _diagnose_legacy_quoting(
        self,
        name_start: int,
        name_part: str,
        parsed: ParsedName,
    ) -> None:
        end = name_start + (len(parsed.raw) if parsed.raw else len(name_part))
        self._diagnose(
            _WARN_LEGACY_QUOTING,
            Severity.WARNING,
            "Double-quoted object names are legacy; canonical TMDL uses single quotes.",
            start=name_start,
            end=end,
            hint="Existing spelling is preserved unchanged.",
        )

    def _handle_colon_property(
        self,
        index: int,
        depth: int,
        rest_start: int,
        rest: str,
    ) -> int:
        line = self._lines[index]
        match = COLON_PROPERTY.match(rest)
        assert match is not None  # noqa: S101 - guarded by caller
        key_raw = match.group(1)
        value_part = match.group(2)
        lstrip = len(value_part) - len(value_part.lstrip(" \t"))
        semantic_raw = value_part[lstrip:]
        value_offset = rest_start + match.start(2) + lstrip
        parsed = parse_text_value(semantic_raw)
        if parsed.unclosed:
            self._diagnose(
                _HARD_UNCLOSED_QUOTE,
                Severity.ERROR,
                "Double-quoted property value is not closed.",
                start=value_offset,
                end=line.content_end,
                hint='Close the double quote; double embedded quotes as "".',
            )
        key_start = rest_start
        self._check_property(
            key_raw=key_raw,
            key_start=key_start,
            value=parsed.value,
            value_start=value_offset,
            value_end=min(value_offset + parsed.span_end, line.content_end),
        )
        node = _BuildNode(
            kind=NodeKind.PROPERTY,
            depth=depth,
            start=key_start,
            end=line.content_end,
            property_key=key_raw,
            property_key_raw=key_raw,
            delimiter=":",
            value=parsed.value,
            value_raw=semantic_raw,
        )
        self._attach(node)
        return index + 1

    def _handle_non_property(
        self,
        index: int,
        depth: int,
        rest_start: int,
        rest: str,
    ) -> int:
        match = IDENTIFIER.match(rest)
        if match is None:
            construct = rest.split(maxsplit=1)[0]
            return self._handle_opaque(index, depth, rest_start, rest, construct=construct)
        first = match.group(0)
        after = rest[match.end() :]
        after_stripped = after.lstrip(" \t")
        canonical = canonical_keyword(first)
        if canonical is not None and self._is_declaration_shape(canonical, after_stripped):
            return self._handle_declaration(index, depth, rest_start, rest)
        equals = EQUALS_PROPERTY.match(rest)
        if equals is not None:
            return self._handle_equals_property(index, depth, rest_start, equals)
        if canonical is None and after_stripped == "":
            next_nonblank = self._next_nonblank(index + 1)
            if next_nonblank is not None and self._peek_depth(self._lines[next_nonblank]) > depth:
                return self._handle_opaque(index, depth, rest_start, rest, construct=first)
            return self._handle_flag(index, depth, rest_start, rest)
        return self._handle_opaque(index, depth, rest_start, rest, construct=first)

    def _handle_declaration(
        self,
        index: int,
        depth: int,
        rest_start: int,
        rest: str,
    ) -> int:
        line = self._lines[index]
        match = IDENTIFIER.match(rest)
        if match is None:
            return self._handle_opaque(index, depth, rest_start, rest, construct=rest[:1])
        keyword_raw = match.group(0)
        canonical = canonical_keyword(keyword_raw) or keyword_raw
        keyword_start = rest_start
        keyword_end = keyword_start + len(keyword_raw)
        self._check_keyword_casing(canonical, keyword_raw, keyword_start, keyword_end)
        after_keyword = rest[len(keyword_raw) :]
        ws_len = len(after_keyword) - len(after_keyword.lstrip(" \t"))
        name_segment = after_keyword[ws_len:]
        name_start = keyword_end + ws_len
        node = _BuildNode(
            kind=NodeKind.DECLARATION,
            depth=depth,
            start=rest_start,
            end=line.content_end,
            keyword=canonical,
            keyword_raw=keyword_raw,
            raw_text=rest,
        )
        if name_segment == "":
            if canonical not in BARE_DECLARATION_KEYWORDS:
                self._diagnose(
                    _HARD_UNCLOSED_QUOTE,
                    Severity.ERROR,
                    f"Declaration '{canonical}' is missing a name.",
                    start=rest_start,
                    end=line.content_end,
                    hint="Add an object name after the declaration keyword.",
                )
            return self._finish_declaration(index, node)
        if name_segment.startswith("=") and canonical in BARE_DECLARATION_KEYWORDS:
            equals_offset = keyword_end + ws_len
            next_index = self._apply_default_property(
                node,
                index,
                depth,
                equals_offset,
                name_segment[1:],
            )
            return self._finish_declaration(index, node, next_index=next_index)
        parsed = parse_name(name_segment)
        self._report_name_problems(parsed, name_start, line.content_end)
        if name_segment.startswith('"'):
            self._diagnose_legacy_quoting(name_start, name_segment, parsed)
        node.name = parsed.name
        node.name_raw = parsed.raw or None
        remainder_start = name_start + parsed.rest_start
        remainder = self._text[remainder_start : line.content_end]
        if remainder != "" and not remainder.startswith("="):
            self._diagnose(
                _HARD_UNCLOSED_QUOTE,
                Severity.ERROR,
                "Unexpected text after object name.",
                start=remainder_start,
                end=line.content_end,
                hint=_NAME_HINT,
            )
        elif remainder.startswith("="):
            next_index = self._apply_default_property(
                node,
                index,
                depth,
                remainder_start,
                remainder[1:],
            )
            return self._finish_declaration(index, node, next_index=next_index)
        return self._finish_declaration(index, node)

    def _check_keyword_casing(
        self,
        canonical: str,
        keyword_raw: str,
        start: int,
        end: int,
    ) -> None:
        if keyword_raw != canonical:
            self._diagnose(
                _WARN_NONCANONICAL_CASING,
                Severity.WARNING,
                f"Keyword '{keyword_raw}' should be written '{canonical}'.",
                start=start,
                end=end,
                hint="Existing spelling is preserved unchanged.",
            )
        if canonical.casefold() == "culture":
            self._diagnose(
                _WARN_LEGACY_CULTURE,
                Severity.WARNING,
                "The 'culture' keyword is legacy; canonical TMDL uses 'cultureInfo'.",
                start=start,
                end=end,
                hint="Existing spelling is preserved unchanged.",
            )

    def _apply_default_property(
        self,
        node: _BuildNode,
        index: int,
        depth: int,
        equals_offset: int,
        rhs: str,
    ) -> int:
        canonical = node.keyword or ""
        if canonical in SIMPLE_DEFAULT_KEYWORDS:
            node.value_raw = rhs
            node.value = rhs.strip()
            return index
        language = expression_language_for_declaration(canonical)
        expression, next_index = self._parse_expression(
            index,
            depth + 1,
            equals_offset,
            rhs,
            language,
        )
        node.expression = expression
        node.value_raw = rhs
        node.value = expression.value
        node.end = max(node.end, expression.raw_span.end)
        return next_index

    def _finish_declaration(
        self,
        index: int,
        node: _BuildNode,
        *,
        next_index: int | None = None,
    ) -> int:
        if self._pending_description is not None:
            block = self._pending_description
            indent = self._pending_description_indent
            self._pending_description = None
            self._pending_description_indent = ""
            if indent == self._lines[index].indent:
                node.description = block
                node.start = min(node.start, block.span.start)
            else:
                self._diagnose(
                    _WARN_DETACHED_DESCRIPTION,
                    Severity.WARNING,
                    "Description block is not attached to a declaration.",
                    start=block.span.start,
                    end=block.span.end,
                    hint=_DESCRIPTION_HINT,
                )
        self._attach(node)
        return (index if next_index is None else next_index) + 1

    def _handle_equals_property(
        self,
        index: int,
        depth: int,
        rest_start: int,
        match: Match[str],
    ) -> int:
        line = self._lines[index]
        key_raw = match.group(1)
        rhs = match.group(2)
        key_start = rest_start
        rhs_offset = rest_start + match.start(2)
        language = expression_language_for_property(key_raw)
        is_expression = key_raw.casefold() in EXPRESSION_PROPERTY_LANGUAGES
        node = _BuildNode(
            kind=NodeKind.PROPERTY,
            depth=depth,
            start=key_start,
            end=line.content_end,
            property_key=key_raw,
            property_key_raw=key_raw,
            delimiter="=",
            value_raw=rhs,
        )
        next_index = index
        if is_expression:
            expression, next_index = self._parse_expression(
                index, depth, rhs_offset - 1, rhs, language
            )
            node.expression = expression
            node.value = expression.value
            node.end = max(node.end, expression.raw_span.end)
            self._check_property(
                key_raw=key_raw,
                key_start=key_start,
                value=None,
                value_start=rhs_offset,
                value_end=line.content_end,
            )
        else:
            self._diagnose(
                _WARN_LEGACY_DELIMITER,
                Severity.WARNING,
                f"Ordinary property '{key_raw}' uses '='; canonical TMDL uses ':'.",
                start=key_start,
                end=line.content_end,
                hint="Existing delimiter is preserved unchanged.",
            )
            lstrip = len(rhs) - len(rhs.lstrip(" \t"))
            semantic_raw = rhs[lstrip:]
            value_offset = rhs_offset + lstrip
            parsed = parse_text_value(semantic_raw)
            if parsed.unclosed:
                self._diagnose(
                    _HARD_UNCLOSED_QUOTE,
                    Severity.ERROR,
                    "Double-quoted property value is not closed.",
                    start=value_offset,
                    end=line.content_end,
                    hint='Close the double quote; double embedded quotes as "".',
                )
            node.value = parsed.value
            node.value_raw = semantic_raw
            self._check_property(
                key_raw=key_raw,
                key_start=key_start,
                value=parsed.value,
                value_start=value_offset,
                value_end=min(value_offset + parsed.span_end, line.content_end),
            )
        self._attach(node)
        return next_index + 1

    def _handle_flag(self, index: int, depth: int, rest_start: int, rest: str) -> int:
        line = self._lines[index]
        key_raw = rest.strip()
        self._check_property(
            key_raw=key_raw,
            key_start=rest_start,
            value=None,
            value_start=rest_start,
            value_end=rest_start + len(key_raw),
        )
        node = _BuildNode(
            kind=NodeKind.FLAG,
            depth=depth,
            start=rest_start,
            end=line.content_end,
            property_key=key_raw,
            property_key_raw=key_raw,
            raw_text=rest,
        )
        self._attach(node)
        return index + 1

    def _handle_opaque(
        self,
        index: int,
        depth: int,
        rest_start: int,
        rest: str,
        *,
        construct: str,
    ) -> int:
        line = self._lines[index]
        self._diagnose(
            _WARN_UNKNOWN_PROPERTY,
            Severity.WARNING,
            f"Unknown construct '{construct}' was preserved.",
            start=rest_start,
            end=min(rest_start + len(construct), line.content_end),
            hint="Unknown constructs are preserved unchanged.",
        )
        node = _BuildNode(
            kind=NodeKind.OPAQUE,
            depth=depth,
            start=rest_start,
            end=line.content_end,
            keyword_raw=construct,
            raw_text=rest,
        )
        self._attach(node)
        return index + 1

    def _check_property(
        self,
        *,
        key_raw: str,
        key_start: int,
        value: str | None,
        value_start: int,
        value_end: int,
    ) -> None:
        canonical = canonical_property(key_raw)
        if canonical is None:
            self._diagnose(
                _WARN_UNKNOWN_PROPERTY,
                Severity.WARNING,
                f"Unknown property '{key_raw}' was preserved.",
                start=key_start,
                end=key_start + len(key_raw),
                hint="Unknown properties are preserved unchanged.",
            )
            return
        if key_raw != canonical:
            self._diagnose(
                _WARN_NONCANONICAL_CASING,
                Severity.WARNING,
                f"Property '{key_raw}' should be written '{canonical}'.",
                start=key_start,
                end=key_start + len(key_raw),
                hint="Existing spelling is preserved unchanged.",
            )
        if value is None:
            return
        known, canonical_value = enum_canonical(canonical, value)
        if not known:
            self._diagnose(
                _WARN_UNKNOWN_ENUM,
                Severity.WARNING,
                f"Unknown value '{value}' for property '{canonical}' was preserved.",
                start=value_start,
                end=value_end,
                hint="Unknown enum values are advisory and preserved unchanged.",
            )
        elif canonical_value is not None and value != canonical_value:
            self._diagnose(
                _WARN_NONCANONICAL_CASING,
                Severity.WARNING,
                f"Value '{value}' for property '{canonical}' should be '{canonical_value}'.",
                start=value_start,
                end=value_end,
                hint="Existing spelling is preserved unchanged.",
            )

    def _parse_expression(
        self,
        header_index: int,
        continuation_floor: int,
        equals_offset: int,
        rhs: str,
        language: ExpressionLanguage,
    ) -> tuple[Expression, int]:
        line = self._lines[header_index]
        rhs_lstrip = rhs.lstrip(" \t")
        offset_rhs = equals_offset + 1 + (len(rhs) - len(rhs_lstrip))
        stripped = rhs_lstrip.rstrip(" \t")
        if stripped != "":
            if stripped.startswith("```"):
                if stripped == "```":
                    return self._parse_fence(
                        opening_index=header_index,
                        opening_offset=offset_rhs,
                        language=language,
                    )
                self._diagnose(
                    _HARD_UNCLOSED_FENCE,
                    Severity.ERROR,
                    "A code fence must be opened on a line containing only ```.",
                    start=offset_rhs,
                    end=line.content_end,
                    hint="Put the opening ``` on its own line after '='.",
                )
            end = offset_rhs + len(stripped)
            expression = Expression(
                raw_span=self._ref(offset_rhs, end),
                value=stripped,
                form=ExpressionForm.INLINE,
                language=language,
            )
            return expression, header_index
        next_nonblank = self._next_nonblank(header_index + 1)
        if (
            next_nonblank is None
            or self._peek_depth(self._lines[next_nonblank]) <= continuation_floor
        ):
            self._diagnose(
                _HARD_UNCLOSED_EXPRESSION,
                Severity.ERROR,
                "Expression header is not followed by an expression body.",
                start=equals_offset,
                end=line.content_end,
                hint="Add an inline expression or indent expression lines beneath the header.",
            )
            expression = Expression(
                raw_span=self._ref(line.content_end, line.content_end),
                value="",
                form=ExpressionForm.INLINE,
                language=language,
            )
            return expression, header_index
        next_line = self._lines[next_nonblank]
        next_rest = self._rest(next_line)
        if next_rest.strip() == "```":
            return self._parse_fence(
                opening_index=next_nonblank,
                opening_offset=self._token_start(next_line),
                language=language,
            )
        return self._parse_indented_expression(header_index, continuation_floor, language)

    def _parse_indented_expression(
        self,
        header_index: int,
        continuation_floor: int,
        language: ExpressionLanguage,
    ) -> tuple[Expression, int]:
        indices: list[int] = []
        cursor = header_index + 1
        while cursor < len(self._lines):
            line = self._lines[cursor]
            if line.is_blank:
                indices.append(cursor)
                cursor += 1
                continue
            if self._peek_depth(line) > continuation_floor:
                indices.append(cursor)
                cursor += 1
                continue
            break
        while indices and self._lines[indices[-1]].is_blank:
            indices.pop()
        lines = [self._lines[index] for index in indices]
        semantic = self._dedent_expression_lines(lines)
        first = lines[0]
        last = lines[-1]
        expression = Expression(
            raw_span=self._ref(first.start, last.content_end),
            value="\n".join(semantic),
            form=ExpressionForm.INDENTED,
            language=language,
        )
        return expression, indices[-1]

    def _dedent_expression_lines(self, lines: list[TmdlLine]) -> list[str]:
        nonblank = [line for line in lines if not line.is_blank]
        if not nonblank:
            return ["" for _ in lines]
        common = nonblank[0].indent
        for line in nonblank[1:]:
            limit = min(len(common), len(line.indent))
            shared = 0
            while shared < limit and common[shared] == line.indent[shared]:
                shared += 1
            common = common[:shared]
        strip_len = len(common)
        result: list[str] = []
        for line in lines:
            raw = self._text[line.start : line.content_end]
            if raw.strip() == "":
                result.append("")
            else:
                result.append(raw[strip_len:])
        return result

    def _parse_fence(
        self,
        *,
        opening_index: int,
        opening_offset: int,
        language: ExpressionLanguage,
    ) -> tuple[Expression, int]:
        opening_line = self._lines[opening_index]
        close_index: int | None = None
        for cursor in range(opening_index + 1, len(self._lines)):
            line = self._lines[cursor]
            content = self._text[line.start : line.content_end]
            stripped = content.strip()
            if stripped == "```":
                close_index = cursor
                break
            if stripped.startswith("```"):
                self._diagnose(
                    _HARD_UNCLOSED_FENCE,
                    Severity.ERROR,
                    "Closing fence must contain only ``` with no trailing content.",
                    start=self._token_start(line),
                    end=line.content_end,
                    hint="Put the closing ``` on its own line with nothing after it.",
                )
                close_index = cursor
                break
        closing_line = self._lines[close_index] if close_index is not None else None
        if closing_line is None:
            self._diagnose(
                _HARD_UNCLOSED_FENCE,
                Severity.ERROR,
                "Code fence is not closed.",
                start=opening_offset,
                end=opening_line.content_end,
                hint="Close the fence with a line containing only ```.",
            )
        body_end = close_index if close_index is not None else len(self._lines)
        close_indent = closing_line.indent if closing_line is not None else ""
        body_lines: list[str] = []
        for cursor in range(opening_index + 1, body_end):
            line = self._lines[cursor]
            content = self._text[line.start : line.content_end]
            if close_indent and content.startswith(close_indent):
                content = content[len(close_indent) :]
            body_lines.append(content)
        last_line = self._lines[body_end - 1] if body_end - 1 >= opening_index + 1 else opening_line
        end_offset = closing_line.content_end if closing_line is not None else last_line.content_end
        expression = Expression(
            raw_span=self._ref(opening_offset, end_offset),
            value="\n".join(body_lines),
            form=ExpressionForm.FENCED,
            language=language,
        )
        next_index = close_index if close_index is not None else len(self._lines) - 1
        return expression, next_index

    def _freeze(self, node: _BuildNode) -> TmdlNode:
        frames: list[tuple[_BuildNode, int, list[TmdlNode]]] = [(node, 0, [])]
        frozen: TmdlNode | None = None
        while frames:
            current, child_index, children = frames[-1]
            if child_index < len(current.children):
                child = current.children[child_index]
                frames[-1] = (current, child_index + 1, children)
                frames.append((child, 0, []))
                continue
            frozen = self._make_node(current, tuple(children))
            frames.pop()
            if frames:
                frames[-1][2].append(frozen)
        assert frozen is not None  # noqa: S101 - roots always produce one node
        return frozen

    def _make_node(self, node: _BuildNode, children: tuple[TmdlNode, ...]) -> TmdlNode:
        full_end = node.end
        for child in children:
            full_end = max(full_end, child.full_span.end)
        return TmdlNode(
            kind=node.kind,
            span=self._ref(node.start, node.end),
            full_span=self._ref(node.start, full_end),
            keyword=node.keyword,
            keyword_raw=node.keyword_raw,
            name=node.name,
            name_raw=node.name_raw,
            expression=node.expression,
            property_key=node.property_key,
            property_key_raw=node.property_key_raw,
            delimiter=node.delimiter,
            value=node.value,
            value_raw=node.value_raw,
            ref_kind=node.ref_kind,
            ref_name=node.ref_name,
            description=node.description,
            raw_text=node.raw_text,
            children=children,
        )
