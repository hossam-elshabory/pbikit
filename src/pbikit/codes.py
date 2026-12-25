"""Canonical code registry and exit-code mapping for pbikit."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = [
    "CODE_REGISTRY",
    "CodeCategory",
    "CodeSpec",
    "exit_code_for",
    "get_code_spec",
    "is_registered_code",
]


class CodeCategory(StrEnum):
    """Outcome category that determines a code's exit behavior."""

    CLI_USAGE = "cli-usage"
    DOMAIN_IO = "domain-io"
    INTERNAL = "internal"
    TMDL_MODEL_ERROR = "tmdl-model-error"
    TMDL_MODEL_WARNING = "tmdl-model-warning"
    DAX_ERROR = "dax-error"
    DAX_WARNING = "dax-warning"


@dataclass(frozen=True, slots=True)
class CodeSpec:
    """A canonical code and its stable outcome category."""

    code: str
    category: CodeCategory


_EXIT_CODES: Mapping[CodeCategory, int] = MappingProxyType(
    {
        CodeCategory.CLI_USAGE: 2,
        CodeCategory.DOMAIN_IO: 1,
        CodeCategory.INTERNAL: 3,
        CodeCategory.TMDL_MODEL_ERROR: 1,
        CodeCategory.TMDL_MODEL_WARNING: 0,
        CodeCategory.DAX_ERROR: 1,
        CodeCategory.DAX_WARNING: 0,
    },
)


def _specs(category: CodeCategory, codes: tuple[str, ...]) -> tuple[CodeSpec, ...]:
    return tuple(CodeSpec(code=code, category=category) for code in codes)


_CLI_USAGE = _specs(
    CodeCategory.CLI_USAGE,
    (
        "cli.usage.unknown-command",
        "cli.usage.no-command",
        "cli.usage.bad-option",
        "cli.usage.missing-option",
        "cli.usage.invalid-value",
        "cli.usage.conflicting-options",
        "cli.usage.interrupted",
        "config.invalid-value",
        "skills.unknown-skill",
    ),
)

_DOMAIN_IO = _specs(
    CodeCategory.DOMAIN_IO,
    (
        "model.not-found",
        "model.ambiguous-location",
        "model.invalid-location",
        "model.missing-definition",
        "table.not-found",
        "measure.not-found",
        "column.not-found",
        "relationship.not-found",
        "relationship.ambiguous",
        "table.in-use",
        "measure.in-use",
        "column.in-use",
        "column.invalid-form",
        "skills.validation-failed",
        "skills.install-conflict",
        "validation.failed",
        "io.read-failed",
        "io.write-failed",
        "io.commit-failed",
    ),
)

_INTERNAL = _specs(
    CodeCategory.INTERNAL,
    ("internal.unexpected-error",),
)

_TMDL_MODEL_ERRORS = _specs(
    CodeCategory.TMDL_MODEL_ERROR,
    (
        "tmdl.syntax.unclosed-quote",
        "tmdl.syntax.unclosed-fence",
        "tmdl.syntax.unclosed-expression",
        "tmdl.syntax.bad-indent",
        "tmdl.syntax.mixed-indentation",
        "tmdl.encoding.unsupported",
        "tmdl.duplicate-property",
        "model.duplicate-declaration",
        "model.duplicate-child",
        "model.duplicate-ref",
        "model.missing-ref-target",
        "model.ambiguous-relationship-file",
        "model.unsafe-filename",
        "relationship.missing-endpoint",
        "relationship.duplicate",
        "column.missing-sort-target",
        "measure.missing-table",
    ),
)

_TMDL_MODEL_WARNINGS = _specs(
    CodeCategory.TMDL_MODEL_WARNING,
    (
        "model.dangling-ref",
        "model.orphan-file",
        "tmdl.detached-description",
        "tmdl.document-comment",
        "tmdl.legacy-delimiter",
        "tmdl.legacy-quoting",
        "tmdl.legacy-culture-spelling",
        "tmdl.noncanonical-casing",
        "tmdl.unknown-property",
        "tmdl.unknown-enum-value",
        "table.no-columns",
        "measure.empty-expression",
    ),
)

_DAX_ERRORS = _specs(
    CodeCategory.DAX_ERROR,
    (
        "dax.syntax.unterminated-token",
        "dax.syntax.unbalanced-delimiter",
        "dax.syntax.unexpected-token",
        "dax.syntax.malformed-var-return",
        "dax.syntax.malformed-date-literal",
        "dax.syntax.empty-expression",
        "dax.reference.unknown-table",
        "dax.reference.unknown-member",
    ),
)

_DAX_WARNINGS = _specs(
    CodeCategory.DAX_WARNING,
    (
        "dax.reference.unknown-member-unqualified",
        "dax.reference.unknown-variable",
        "dax.reference.duplicate-variable",
        "dax.reference.use-before-declaration",
        "dax.reference.invalid-variable-column-ref",
        "dax.qualified-measure-ref",
        "dax.reference.measure-vs-column-ambiguity",
        "dax.lint.division-operator",
        "dax.lint.iferror",
        "dax.lint.earlier",
        "dax.lint.multiple-if",
        "dax.lint.volatile-function",
        "dax.lint.hardcoded-year",
        "dax.lint.unqualified-aggregator",
        "dax.lint.calculate-filter-table",
        "dax.lint.iterator-over-filter",
    ),
)

CODE_REGISTRY: tuple[CodeSpec, ...] = (
    *_CLI_USAGE,
    *_DOMAIN_IO,
    *_INTERNAL,
    *_TMDL_MODEL_ERRORS,
    *_TMDL_MODEL_WARNINGS,
    *_DAX_ERRORS,
    *_DAX_WARNINGS,
)

_BY_CODE: Mapping[str, CodeSpec] = MappingProxyType(
    {spec.code: spec for spec in CODE_REGISTRY},
)


def is_registered_code(code: str) -> bool:
    """Return whether ``code`` is part of the canonical registry."""
    return code in _BY_CODE


def get_code_spec(code: str) -> CodeSpec:
    """Return the registry entry for ``code`` or raise ``KeyError``."""
    return _BY_CODE[code]


def exit_code_for(code: str) -> int:
    """Return the process exit code for a canonical code."""
    return _EXIT_CODES[get_code_spec(code).category]
