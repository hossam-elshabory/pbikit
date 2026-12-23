"""Human error and warning formatting contract."""

from __future__ import annotations

from pbikit.cli.render import format_human_diagnostic, format_human_error
from pbikit.contract import Diagnostic, Error, Location, Position

LOCATION = Location(
    file="tables/Sales.tmdl",
    start=Position(line=12, column=3, offset=184),
    end=Position(line=12, column=22, offset=203),
)


def test_human_warning_includes_hint_and_start_location() -> None:
    diagnostic = Diagnostic(
        id="measure.empty-expression",
        severity="warning",
        message="Measure 'Margin' has an empty expression.",
        hint="Add a DAX expression to the measure.",
        location=LOCATION,
    )

    assert format_human_diagnostic(diagnostic) == (
        "warning[measure.empty-expression]: Measure 'Margin' has an empty expression.\n"
        "hint: Add a DAX expression to the measure.\n"
        "at tables/Sales.tmdl:12:3"
    )


def test_human_diagnostic_omits_missing_hint_and_location() -> None:
    diagnostic = Diagnostic(
        id="table.no-columns",
        severity="warning",
        message="Table 'Empty' has no columns.",
    )

    assert format_human_diagnostic(diagnostic) == (
        "warning[table.no-columns]: Table 'Empty' has no columns."
    )


def test_human_error_includes_hint_location_and_nested_diagnostics() -> None:
    error = Error(
        code="validation.failed",
        message="Validation failed with 1 error.",
        hint="Fix the errors and run 'pbikit model validate' again.",
        diagnostics=[
            Diagnostic(
                id="tmdl.syntax.unclosed-quote",
                severity="error",
                message="Quoted name is not closed.",
                hint="Close the quote.",
                location=LOCATION,
            )
        ],
    )

    assert format_human_error(error) == (
        "error[validation.failed]: Validation failed with 1 error.\n"
        "hint: Fix the errors and run 'pbikit model validate' again.\n"
        "error[tmdl.syntax.unclosed-quote]: Quoted name is not closed.\n"
        "hint: Close the quote.\n"
        "at tables/Sales.tmdl:12:3"
    )


def test_human_error_includes_own_location() -> None:
    error = Error(
        code="model.missing-definition",
        message="Model definition is missing.",
        hint="Pass --model PATH.",
        location=LOCATION,
    )

    assert format_human_error(error) == (
        "error[model.missing-definition]: Model definition is missing.\n"
        "hint: Pass --model PATH.\n"
        "at tables/Sales.tmdl:12:3"
    )
