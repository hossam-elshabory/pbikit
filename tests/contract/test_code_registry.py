"""The canonical code registry covers every CLI, domain, IO, internal, and rule code."""

from __future__ import annotations

from pbikit.codes import (
    CODE_REGISTRY,
    CodeCategory,
    exit_code_for,
    get_code_spec,
    is_registered_code,
)

CLI_USAGE_CODES = {
    "cli.usage.unknown-command",
    "cli.usage.no-command",
    "cli.usage.bad-option",
    "cli.usage.missing-option",
    "cli.usage.invalid-value",
    "cli.usage.conflicting-options",
    "cli.usage.interrupted",
    "config.invalid-value",
    "skills.unknown-skill",
}

DOMAIN_IO_CODES = {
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
    "column.in-use",
    "column.invalid-form",
    "skills.validation-failed",
    "skills.install-conflict",
    "validation.failed",
    "io.read-failed",
    "io.write-failed",
    "io.commit-failed",
}

INTERNAL_CODES = {"internal.unexpected-error"}

TMDL_MODEL_ERRORS = {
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
}

TMDL_MODEL_WARNINGS = {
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
}

DAX_ERRORS = {
    "dax.syntax.unterminated-token",
    "dax.syntax.unbalanced-delimiter",
    "dax.syntax.unexpected-token",
    "dax.syntax.malformed-var-return",
    "dax.syntax.malformed-date-literal",
    "dax.syntax.empty-expression",
    "dax.reference.unknown-table",
    "dax.reference.unknown-member",
}

DAX_WARNINGS = {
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
}


def test_registry_contains_exact_canonical_code_sets() -> None:
    by_category: dict[CodeCategory, set[str]] = {category: set() for category in CodeCategory}
    for spec in CODE_REGISTRY:
        by_category[spec.category].add(spec.code)

    assert by_category[CodeCategory.CLI_USAGE] == CLI_USAGE_CODES
    assert by_category[CodeCategory.DOMAIN_IO] == DOMAIN_IO_CODES
    assert by_category[CodeCategory.INTERNAL] == INTERNAL_CODES
    assert by_category[CodeCategory.TMDL_MODEL_ERROR] == TMDL_MODEL_ERRORS
    assert by_category[CodeCategory.TMDL_MODEL_WARNING] == TMDL_MODEL_WARNINGS
    assert by_category[CodeCategory.DAX_ERROR] == DAX_ERRORS
    assert by_category[CodeCategory.DAX_WARNING] == DAX_WARNINGS


def test_registry_has_no_duplicate_codes() -> None:
    codes = [spec.code for spec in CODE_REGISTRY]
    assert len(codes) == len(set(codes))


def test_registry_codes_are_lowercase_kebab_case() -> None:
    for spec in CODE_REGISTRY:
        assert spec.code == spec.code.lower()
        assert " " not in spec.code
        assert "_" not in spec.code


def test_registry_lookup_helpers() -> None:
    assert is_registered_code("validation.failed")
    assert not is_registered_code("validation.not-a-code")
    assert get_code_spec("validation.failed").category is CodeCategory.DOMAIN_IO


def test_exit_code_for_each_category() -> None:
    for code in CLI_USAGE_CODES:
        assert exit_code_for(code) == 2
    assert exit_code_for("cli.usage.interrupted") == 2
    for code in DOMAIN_IO_CODES:
        assert exit_code_for(code) == 1
    for code in INTERNAL_CODES:
        assert exit_code_for(code) == 3
    for code in TMDL_MODEL_ERRORS | DAX_ERRORS:
        assert exit_code_for(code) == 1
    for code in TMDL_MODEL_WARNINGS | DAX_WARNINGS:
        assert exit_code_for(code) == 0
