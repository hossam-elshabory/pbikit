"""Direct DAX lexer behavior for Unicode unquoted identifiers."""

from __future__ import annotations

from pbikit.adapters.dax.lexer import lex
from pbikit.domain.dax import DaxTokenKind


def test_unquoted_identifiers_accept_unicode_letters_in_start_and_continuation() -> None:
    tokens, error = lex("Éclair[Montant] + Résumé_1 + Πωλήσεις")

    assert error is None
    significant = [
        (token.kind, token.raw) for token in tokens if token.kind is not DaxTokenKind.WHITESPACE
    ]
    assert significant == [
        (DaxTokenKind.IDENTIFIER, "Éclair"),
        (DaxTokenKind.BRACKET, "[Montant]"),
        (DaxTokenKind.OPERATOR, "+"),
        (DaxTokenKind.IDENTIFIER, "Résumé_1"),
        (DaxTokenKind.OPERATOR, "+"),
        (DaxTokenKind.IDENTIFIER, "Πωλήσεις"),
    ]


def test_ascii_identifier_boundaries_and_keywords_are_unchanged() -> None:
    tokens, error = lex("VAR Sales = 1 RETURN Sales")

    assert error is None
    significant = [
        (token.kind, token.raw) for token in tokens if token.kind is not DaxTokenKind.WHITESPACE
    ]
    assert significant == [
        (DaxTokenKind.KEYWORD, "VAR"),
        (DaxTokenKind.IDENTIFIER, "Sales"),
        (DaxTokenKind.OPERATOR, "="),
        (DaxTokenKind.NUMBER, "1"),
        (DaxTokenKind.KEYWORD, "RETURN"),
        (DaxTokenKind.IDENTIFIER, "Sales"),
    ]


def test_unquoted_identifiers_accept_combining_marks_for_nfd_names() -> None:
    tokens, error = lex("E\u0301clair[Montant]")

    assert error is None
    significant = [
        (token.kind, token.raw) for token in tokens if token.kind is not DaxTokenKind.WHITESPACE
    ]
    assert significant == [
        (DaxTokenKind.IDENTIFIER, "E\u0301clair"),
        (DaxTokenKind.BRACKET, "[Montant]"),
    ]
