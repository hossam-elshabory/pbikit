"""Hand-written typed DAX lexer with exact code-point spans."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from pbikit.domain.dax import DaxTokenKind

__all__ = ["LexError", "LexedToken", "lex"]

_NEWLINES = frozenset("\r\n\u0085\u2028\u2029")
_DIGITS = frozenset("0123456789")
_KEYWORDS = frozenset(
    {
        "VAR",
        "RETURN",
        "TRUE",
        "FALSE",
        "BLANK",
        "IN",
        "NOT",
        "EVALUATE",
        "DEFINE",
        "ORDER",
        "BY",
        "START",
        "AT",
        "MEASURE",
        "TABLE",
        "COLUMN",
    }
)
_TWO_CHAR_OPERATORS = frozenset({"<=", ">=", "<>", "==", "&&", "||"})
_ONE_CHAR_OPERATORS = frozenset("+-*/^&=<>")
_PUNCTUATION = frozenset("(){},")


@dataclass(frozen=True, slots=True)
class LexedToken:
    """One token with decoded value and local half-open character offsets."""

    kind: DaxTokenKind
    raw: str
    value: str
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class LexError:
    """The first hard lexical error, with local offsets and stable wording."""

    diagnostic_id: str
    message: str
    hint: str
    start: int
    end: int


def lex(text: str) -> tuple[tuple[LexedToken, ...], LexError | None]:
    """Tokenize one DAX expression; return all tokens before any hard error."""
    tokens: list[LexedToken] = []
    index = 0
    while index < len(text):
        item = _scan_token(text, index)
        if isinstance(item, LexError):
            return tuple(tokens), item
        tokens.append(item)
        index = item.end
    return tuple(tokens), None


def _scan_token(text: str, index: int) -> LexedToken | LexError:
    for scanner in (
        _scan_comment_or_space,
        _scan_delimited_literal,
        _scan_number_or_identifier,
        _scan_operator_or_punctuation,
    ):
        token = scanner(text, index)
        if token is not None:
            return token
    return _unexpected_token(text, index)


def _scan_comment_or_space(text: str, index: int) -> LexedToken | LexError | None:
    char = text[index]
    if char in _NEWLINES or char.isspace():
        end = _scan_whitespace(text, index)
        return LexedToken(DaxTokenKind.WHITESPACE, text[index:end], text[index:end], index, end)
    if text.startswith("//", index) or text.startswith("--", index):
        end = _scan_line_comment(text, index + 2)
        return LexedToken(DaxTokenKind.COMMENT, text[index:end], "", index, end)
    if text.startswith("/*", index):
        close = text.find("*/", index + 2)
        if close < 0:
            return LexError(
                diagnostic_id="dax.syntax.unterminated-token",
                message="Block comment is not terminated.",
                hint="Add the missing closing delimiter (*/) for the block comment.",
                start=index,
                end=len(text),
            )
        end = close + 2
        return LexedToken(DaxTokenKind.COMMENT, text[index:end], "", index, end)
    return None


def _scan_delimited_literal(text: str, index: int) -> LexedToken | LexError | None:
    char = text[index]
    if _starts_date_literal(text, index):
        return _scan_date_literal(text, index)
    if char == '"':
        return _scan_string(text, index)
    if char == "'":
        return _scan_quoted_table(text, index)
    if char == "[":
        return _scan_bracket(text, index)
    return None


def _scan_number_or_identifier(text: str, index: int) -> LexedToken | LexError | None:
    char = text[index]
    if char in _DIGITS or (char == "." and index + 1 < len(text) and text[index + 1] in _DIGITS):
        end = _scan_number(text, index)
        raw = text[index:end]
        return LexedToken(DaxTokenKind.NUMBER, raw, raw, index, end)
    if _is_identifier_start(char):
        return _scan_identifier(text, index)
    return None


def _is_identifier_start(char: str) -> bool:
    return char == "_" or char.isalpha()


def _is_identifier_continue(char: str) -> bool:
    return (
        _is_identifier_start(char) or char in _DIGITS or unicodedata.category(char).startswith("M")
    )


def _scan_operator_or_punctuation(text: str, index: int) -> LexedToken | LexError | None:
    two = text[index : index + 2]
    if two == "=>":
        return _unexpected_error(text, index, index + 2)
    if two in _TWO_CHAR_OPERATORS:
        return LexedToken(DaxTokenKind.OPERATOR, two, two, index, index + 2)
    char = text[index]
    if char in _ONE_CHAR_OPERATORS:
        return LexedToken(DaxTokenKind.OPERATOR, char, char, index, index + 1)
    if char in _PUNCTUATION:
        return LexedToken(DaxTokenKind.PUNCTUATION, char, char, index, index + 1)
    return None


def _unexpected_token(text: str, index: int) -> LexError:
    end = index + 2 if text.startswith("!=", index) else index + 1
    return _unexpected_error(text, index, end)


def _unexpected_error(text: str, start: int, end: int) -> LexError:
    raw = text[start:end]
    return LexError(
        diagnostic_id="dax.syntax.unexpected-token",
        message=f"Unexpected token '{raw}'.",
        hint=f"Use ASCII DAX syntax and remove or replace '{raw}'.",
        start=start,
        end=end,
    )


def _empty_name_error(text: str, start: int, end: int) -> LexError:
    raw = text[start:end]
    return LexError(
        diagnostic_id="dax.syntax.unexpected-token",
        message=f"Unexpected token '{raw}'.",
        hint="Use ASCII DAX syntax and provide a non-empty name.",
        start=start,
        end=end,
    )


def _scan_whitespace(text: str, start: int) -> int:
    index = start
    while index < len(text) and (text[index] in _NEWLINES or text[index].isspace()):
        index += 1
    return index


def _scan_line_comment(text: str, start: int) -> int:
    index = start
    while index < len(text) and text[index] not in _NEWLINES:
        index += 1
    return index


def _starts_date_literal(text: str, index: int) -> bool:
    return (
        index + 2 < len(text)
        and text[index] in "dD"
        and text[index + 1] in "tT"
        and text[index + 2] == '"'
    )


def _scan_date_literal(text: str, start: int) -> LexedToken | LexError:
    index = start + 3
    value: list[str] = []
    length = len(text)
    while index < length:
        char = text[index]
        if char == '"':
            if index + 1 < length and text[index + 1] == '"':
                value.append('"')
                index += 2
                continue
            index += 1
            return LexedToken(
                DaxTokenKind.DATE_LITERAL,
                text[start:index],
                "".join(value),
                start,
                index,
            )
        value.append(char)
        index += 1
    return LexError(
        diagnostic_id="dax.syntax.malformed-date-literal",
        message="Date literal is not terminated.",
        hint='Close the date literal with a double quote (") in dt"...".',
        start=start,
        end=length,
    )


def _scan_string(text: str, start: int) -> LexedToken | LexError:
    index = start + 1
    value: list[str] = []
    length = len(text)
    while index < length:
        char = text[index]
        if char == '"':
            if index + 1 < length and text[index + 1] == '"':
                value.append('"')
                index += 2
                continue
            index += 1
            return LexedToken(DaxTokenKind.STRING, text[start:index], "".join(value), start, index)
        value.append(char)
        index += 1
    return LexError(
        diagnostic_id="dax.syntax.unterminated-token",
        message="String literal is not terminated.",
        hint='Add the missing closing double quote (") for the string.',
        start=start,
        end=length,
    )


def _scan_quoted_table(text: str, start: int) -> LexedToken | LexError:
    index = start + 1
    value: list[str] = []
    length = len(text)
    while index < length:
        char = text[index]
        if char in _NEWLINES:
            break
        if char == "'":
            if index + 1 < length and text[index + 1] == "'":
                value.append("'")
                index += 2
                continue
            index += 1
            if not value:
                return _empty_name_error(text, start, index)
            return LexedToken(DaxTokenKind.TABLE, text[start:index], "".join(value), start, index)
        value.append(char)
        index += 1
    return LexError(
        diagnostic_id="dax.syntax.unterminated-token",
        message="Quoted table name is not terminated.",
        hint="Add the missing closing single quote (') for the quoted table name.",
        start=start,
        end=index,
    )


def _scan_bracket(text: str, start: int) -> LexedToken | LexError:
    index = start + 1
    value: list[str] = []
    length = len(text)
    while index < length:
        char = text[index]
        if char in _NEWLINES:
            break
        if char == "]":
            if index + 1 < length and text[index + 1] == "]":
                value.append("]")
                index += 2
                continue
            index += 1
            if not value:
                return _empty_name_error(text, start, index)
            return LexedToken(DaxTokenKind.BRACKET, text[start:index], "".join(value), start, index)
        value.append(char)
        index += 1
    return LexError(
        diagnostic_id="dax.syntax.unterminated-token",
        message="Bracket reference is not terminated.",
        hint="Add the missing closing bracket (]) for the bracket reference.",
        start=start,
        end=index,
    )


def _scan_number(text: str, start: int) -> int:
    index = start
    length = len(text)
    if text[index] == ".":
        index += 1
        while index < length and text[index] in _DIGITS:
            index += 1
    else:
        while index < length and text[index] in _DIGITS:
            index += 1
        if index < length and text[index] == ".":
            index += 1
            while index < length and text[index] in _DIGITS:
                index += 1
    if index < length and text[index] in {"e", "E"}:
        exponent = index + 1
        if exponent < length and text[exponent] in {"+", "-"}:
            exponent += 1
        if exponent < length and text[exponent] in _DIGITS:
            index = exponent
            while index < length and text[index] in _DIGITS:
                index += 1
    return index


def _scan_identifier(text: str, start: int) -> LexedToken | LexError:
    index = start
    length = len(text)
    while index < length and _is_identifier_continue(text[index]):
        index += 1
    while index + 1 < length and text[index] == "." and _is_identifier_start(text[index + 1]):
        index += 2
        while index < length and _is_identifier_continue(text[index]):
            index += 1
    raw = text[start:index]
    if raw.casefold() == "dt" and _dt_looks_like_malformed_literal(text, index):
        return LexError(
            diagnostic_id="dax.syntax.malformed-date-literal",
            message="Date literal 'dt' must be immediately followed by a double-quoted string.",
            hint='Write date literals as dt"YYYY-MM-DD".',
            start=start,
            end=index,
        )
    kind = DaxTokenKind.KEYWORD if raw.upper() in _KEYWORDS else DaxTokenKind.IDENTIFIER
    return LexedToken(kind, raw, raw, start, index)


def _dt_looks_like_malformed_literal(text: str, index: int) -> bool:
    cursor = index
    while cursor < len(text) and (text[cursor] in _NEWLINES or text[cursor].isspace()):
        cursor += 1
    return cursor < len(text) and (text[cursor] == '"' or text[cursor] in _DIGITS)
