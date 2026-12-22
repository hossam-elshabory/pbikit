"""Shared TMDL lexical tables and small pure parsers for names and values."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from pdikit.domain.values import ExpressionLanguage, ObjectName

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = [
    "DECLARATION_KEYWORDS",
    "ENUM_VALUES",
    "EXPRESSION_DECLARATION_KEYWORDS",
    "EXPRESSION_PROPERTY_LANGUAGES",
    "KNOWN_PROPERTIES",
    "PROPERTY_CANONICAL_CASING",
    "REF_KINDS",
    "SIMPLE_DEFAULT_KEYWORDS",
    "ParsedName",
    "canonical_keyword",
    "canonical_property",
    "canonical_ref_kind",
    "parse_name",
    "parse_text_value",
    "ref_declaration_keywords",
]

IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*")
COLON_PROPERTY = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)[ \t]*:(.*)$")
EQUALS_PROPERTY = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)[ \t]*=(.*)$")
REF_PREFIX = re.compile(r"^ref[ \t]+(.+)$")
REF_KIND = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)(?:[ \t]+(.*))?$")

_CANONICAL_KEYWORDS: Mapping[str, str] = {
    keyword.casefold(): keyword
    for keyword in (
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
    )
}

DECLARATION_KEYWORDS = frozenset(_CANONICAL_KEYWORDS.values())

BARE_DECLARATION_KEYWORDS = frozenset(
    {
        "kpi",
        "calculationGroup",
        "dataAccessOptions",
        "relatedColumnDetails",
        "translations",
        "refreshPolicy",
        "changedProperty",
    }
)

EXPRESSION_DECLARATION_KEYWORDS = frozenset(
    {
        "measure",
        "column",
        "function",
        "calculationItem",
        "tablePermission",
        "expression",
    }
)

SIMPLE_DEFAULT_KEYWORDS = frozenset({"partition", "member", "annotation", "changedProperty"})

KNOWN_PROPERTIES = frozenset(
    {
        "dataType",
        "sourceColumn",
        "formatString",
        "displayFolder",
        "summarizeBy",
        "sortByColumn",
        "isHidden",
        "lineageTag",
        "description",
        "dataCategory",
        "isAvailableInMdx",
        "sourceProviderType",
        "tableDetailPosition",
        "joinOnDateBehavior",
        "defaultPowerBIDataSourceVersion",
        "sourceQueryCulture",
        "queryGroup",
        "contentType",
        "dataAccessOptions",
        "formatStringDefinition",
        "targetFormatString",
        "statusGraphic",
        "targetExpression",
        "statusExpression",
        "trendExpression",
        "sourceExpression",
        "pollingExpression",
        "filterExpression",
        "source",
        "mode",
        "query",
        "precedence",
        "ordinal",
        "isDefault",
        "relationship",
        "defaultHierarchy",
        "showAsVariationsOnly",
        "groupByColumn",
        "modelPermission",
        "identityProvider",
        "caption",
        "parentKey",
        "isKey",
        "isNameInferred",
        "type",
        "exemptFromTimeIntelligence",
        "isSimpleMeasure",
        "kpiTargetFormatString",
        "fromColumn",
        "toColumn",
        "isActive",
        "crossFilteringBehavior",
        "fromCardinality",
        "toCardinality",
        "culture",
        "isHiddenInViewMode",
        "isPrivate",
        "alternateBaseTable",
        "isReferenced",
        "isDate",
        "valueFilterBehavior",
        "isDefaultLabel",
        "discourageImplicitMeasures",
        "legacyRedirects",
        "returnErrorValuesAsNull",
        "changedProperty",
        "property",
        "version",
        "language",
        "isParameterQuery",
        "isParameterQueryRequired",
        "expression",
        "column",
        "table",
        "measure",
        "level",
        "hierarchy",
        "startTime",
        "endTime",
        "plural",
        "symbol",
        "position",
        "unit",
        "detailRowsDefinition",
        "dataCoverageDefinition",
        "linguisticMetadata",
        "refreshPolicy",
        "excludeFromModelRefresh",
        "originalName",
    }
)

PROPERTY_CANONICAL_CASING: Mapping[str, str] = {prop.casefold(): prop for prop in KNOWN_PROPERTIES}

REF_KINDS: Mapping[str, str] = {
    "table": "table",
    "role": "role",
    "perspective": "perspective",
    "culture": "culture",
    "cultureinfo": "cultureInfo",
    "expression": "expression",
    "function": "function",
    "datasource": "dataSource",
    "querygroup": "queryGroup",
}

ENUM_VALUES: Mapping[str, tuple[str, ...]] = {
    "datatype": (
        "string",
        "int64",
        "double",
        "decimal",
        "dateTime",
        "dateTimeOffset",
        "boolean",
        "binary",
        "unknown",
    ),
    "summarizeby": (
        "none",
        "sum",
        "count",
        "average",
        "min",
        "max",
        "distinctCount",
        "default",
    ),
    "mode": ("import", "directQuery", "dual", "default", "composite", "calculationGroup"),
    "crossfilteringbehavior": ("oneDirection", "bothDirections", "automatic"),
    "fromcardinality": ("one", "many", "none", "oneToMany", "manyToOne", "oneToOne"),
    "tocardinality": ("one", "many", "none", "oneToMany", "manyToOne", "oneToOne"),
    "modelpermission": ("read", "readRefresh", "refresh", "administrator", "none"),
    "valuefilterbehavior": ("automatic", "independent", "coupled"),
}

EXPRESSION_PROPERTY_LANGUAGES: Mapping[str, ExpressionLanguage] = {
    "source": ExpressionLanguage.M,
    "query": ExpressionLanguage.NATIVE_QUERY,
    "expression": ExpressionLanguage.DAX,
    "formatstringdefinition": ExpressionLanguage.DAX,
    "targetexpression": ExpressionLanguage.DAX,
    "statusexpression": ExpressionLanguage.DAX,
    "trendexpression": ExpressionLanguage.DAX,
    "filterexpression": ExpressionLanguage.DAX,
    "sourceexpression": ExpressionLanguage.M,
    "pollingexpression": ExpressionLanguage.M,
    "linguisticmetadata": ExpressionLanguage.JSON,
    "extendedproperty": ExpressionLanguage.JSON,
    "detailrowsdefinition": ExpressionLanguage.DAX,
    "datacoveragedefinition": ExpressionLanguage.DAX,
}


def canonical_keyword(raw: str) -> str | None:
    """Return canonical keyword casing or ``None`` when unknown."""
    return _CANONICAL_KEYWORDS.get(raw.casefold())


def canonical_property(raw: str) -> str | None:
    """Return canonical property casing or ``None`` when unknown."""
    return PROPERTY_CANONICAL_CASING.get(raw.casefold())


def canonical_ref_kind(raw: str) -> str | None:
    """Return canonical ref kind or ``None`` when unknown."""
    return REF_KINDS.get(raw.casefold())


def ref_declaration_keywords(raw: str) -> frozenset[str]:
    """Return declaration keywords a ref kind can point at."""
    canonical = canonical_ref_kind(raw)
    if canonical is None:
        return frozenset({raw.casefold()})
    if canonical.casefold() == "cultureinfo":
        return frozenset({"culture", "cultureinfo"})
    return frozenset({canonical.casefold()})


def expression_language_for_property(key: str) -> ExpressionLanguage:
    """Infer a property expression's language without parsing its payload."""
    return EXPRESSION_PROPERTY_LANGUAGES.get(key.casefold(), ExpressionLanguage.TEXT)


def expression_language_for_declaration(keyword: str) -> ExpressionLanguage:
    """Infer a declaration default expression's language."""
    lowered = keyword.casefold()
    if lowered in {"measure", "column", "function", "calculationitem", "tablepermission"}:
        return ExpressionLanguage.DAX
    if lowered in {"expression", "extendedproperty"}:
        return ExpressionLanguage.M if lowered == "expression" else ExpressionLanguage.JSON
    return ExpressionLanguage.TEXT


def enum_canonical(property_key: str, value: str) -> tuple[bool, str | None]:
    """Return whether the enum value is known and its canonical casing."""
    allowed = ENUM_VALUES.get(property_key.casefold())
    if allowed is None:
        return True, None
    lowered = value.casefold()
    for candidate in allowed:
        if candidate.casefold() == lowered:
            return True, candidate
    return False, None


class ParsedName:
    """Internal result of parsing a quoted or bare TMDL name."""

    __slots__ = ("consumed", "name", "problem", "raw", "rest_start")

    def __init__(
        self,
        *,
        name: ObjectName | None,
        raw: str,
        consumed: int,
        rest_start: int,
        problem: str | None = None,
    ) -> None:
        self.name = name
        self.raw = raw
        self.consumed = consumed
        self.rest_start = rest_start
        self.problem = problem


def parse_name(text: str) -> ParsedName:
    """Parse a name at the start of ``text`` and report malformed forms."""
    if text == "":
        return ParsedName(name=None, raw="", consumed=0, rest_start=0, problem="missing")
    first = text[0]
    if first == "'":
        return _parse_quoted_name(text, "'")
    if first == '"':
        return _parse_quoted_name(text, '"')
    return _parse_bare_name(text)


def _parse_quoted_name(text: str, quote: str) -> ParsedName:
    chars: list[str] = []
    index = 1
    while index < len(text):
        char = text[index]
        if char == quote:
            if index + 1 < len(text) and text[index + 1] == quote:
                chars.append(quote)
                index += 2
                continue
            raw = text[: index + 1]
            rest_start = index + 1
            while rest_start < len(text) and text[rest_start] in " \t":
                rest_start += 1
            decoded = "".join(chars)
            if decoded == "":
                return ParsedName(
                    name=None,
                    raw=raw,
                    consumed=index + 1,
                    rest_start=rest_start,
                    problem="empty-name",
                )
            return ParsedName(
                name=ObjectName(value=decoded, raw=raw),
                raw=raw,
                consumed=index + 1,
                rest_start=rest_start,
            )
        chars.append(char)
        index += 1
    return ParsedName(
        name=None,
        raw=text,
        consumed=len(text),
        rest_start=len(text),
        problem="unclosed-quote",
    )


def _parse_bare_name(text: str) -> ParsedName:
    index = 0
    while index < len(text) and text[index] not in " \t=":
        index += 1
    name_text = text[:index]
    rest_start = index
    while rest_start < len(text) and text[rest_start] in " \t":
        rest_start += 1
    remainder = text[rest_start:]
    if name_text == "":
        return ParsedName(name=None, raw="", consumed=0, rest_start=rest_start, problem="missing")
    if remainder and not remainder.startswith("="):
        return ParsedName(
            name=ObjectName(value=name_text, raw=name_text),
            raw=name_text,
            consumed=index,
            rest_start=rest_start,
            problem="unquoted-whitespace",
        )
    return ParsedName(
        name=ObjectName(value=name_text, raw=name_text),
        raw=name_text,
        consumed=index,
        rest_start=rest_start,
    )


class ParsedTextValue:
    """Internal result of decoding one ordinary text property value."""

    __slots__ = ("quoted", "span_end", "unclosed", "value")

    def __init__(self, *, value: str, span_end: int, quoted: bool, unclosed: bool) -> None:
        self.value = value
        self.span_end = span_end
        self.quoted = quoted
        self.unclosed = unclosed


def parse_text_value(text: str) -> ParsedTextValue:
    """Decode a TMDL text value with optional doubled double-quote escaping."""
    if not text.startswith('"'):
        return ParsedTextValue(
            value=text.rstrip(" \t"),
            span_end=len(text.rstrip(" \t")),
            quoted=False,
            unclosed=False,
        )
    chars: list[str] = []
    index = 1
    while index < len(text):
        char = text[index]
        if char == '"':
            if index + 1 < len(text) and text[index + 1] == '"':
                chars.append('"')
                index += 2
                continue
            return ParsedTextValue(
                value="".join(chars),
                span_end=index + 1,
                quoted=True,
                unclosed=False,
            )
        chars.append(char)
        index += 1
    return ParsedTextValue(
        value="".join(chars),
        span_end=len(text),
        quoted=True,
        unclosed=True,
    )
