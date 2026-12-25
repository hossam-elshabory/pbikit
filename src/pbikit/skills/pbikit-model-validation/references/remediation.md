# Validation diagnostic remediation

pbikit supports Python 3.12 or newer on Linux and Windows.

Read this reference when `pbikit model validate --json` reports hard diagnostics or
advisory warnings, or when a command failure needs a concrete next action. Work
diagnostics in location order and re-run validation after each fix.

## Hard TMDL syntax and encoding diagnostics

- `tmdl.syntax.unclosed-quote` — close the quoted name or text value with matching
  quotes; double embedded quote characters.
- `tmdl.syntax.unclosed-fence` — close a triple-backtick expression fence with a
  matching fence line.
- `tmdl.syntax.unclosed-expression` — finish an indented or fenced expression block and
  restore the next declaration's indentation.
- `tmdl.syntax.bad-indent` — align indentation with the surrounding declaration level;
  do not mix tabs and spaces in a document.
- `tmdl.syntax.mixed-indentation` — rewrite the affected lines to one indentation unit
  matching the file, using tabs for new canonical content.
- `tmdl.encoding.unsupported` — re-save the TMDL document as UTF-8 (with or without
  BOM) and remove unsupported bytes.
- `tmdl.duplicate-property` — keep one property per declaration or partial declaration
  and remove the repeated property line.

## Hard model and relationship diagnostics

- `model.duplicate-declaration` — keep one table declaration and remove the duplicate
  table block from the other document.
- `model.duplicate-child` — make column/measure names unique within a table; rename or
  remove the duplicate child.
- `model.duplicate-ref` — keep one `ref` line per file-backed object in `model.tmdl`.
- `model.missing-ref-target` — add the missing table document, fix the ref name, or
  remove the stale ref.
- `model.ambiguous-relationship-file` — keep only one of `relationships.tmdl` and the
  legacy `relationship.tmdl`, merging content intentionally first.
- `model.unsafe-filename` — rename the document to a safe model-relative filename that
  does not collide case-insensitively or escape the model.
- `relationship.missing-endpoint` — create the missing column or correct the endpoint
  table/column name in the relationship.
- `relationship.duplicate` — remove or rewrite the duplicate relationship so endpoint
  pairs are unique.
- `column.missing-sort-target` — point the sort-by property at an existing visible
  column in the same table, or clear it.
- `measure.missing-table` — place the measure under an existing table or fix the table
  declaration.

## Advisory TMDL and model warnings

- `model.dangling-ref` — update or remove a ref line whose target document is missing.
- `model.orphan-file` — add a ref for a table document that should be included, or
  remove the stray document.
- `tmdl.detached-description` — attach the `///` description block to a declaration or
  remove the detached text.
- `tmdl.document-comment` — review the comment; comments are preserved and advisory.
- `tmdl.legacy-delimiter` — prefer canonical property syntax in new content; existing
  legacy delimiters are preserved.
- `tmdl.legacy-quoting` — prefer canonical quoting in new content; existing legacy
  quoting is preserved.
- `tmdl.legacy-culture-spelling` — prefer canonical culture spelling in new content;
  existing spelling is preserved.
- `tmdl.noncanonical-casing` — use canonical keyword/enum casing in new content;
  existing casing is preserved.
- `tmdl.unknown-property` — confirm the property is intentional; unknown properties
  are preserved as opaque content.
- `tmdl.unknown-enum-value` — confirm the enum value is intentional or correct it to a
  supported canonical value.
- `table.no-columns` — add at least one column, or remove the unused table.
- `measure.empty-expression` — add a DAX expression or remove the empty measure.

## Hard DAX diagnostics

- `dax.syntax.unterminated-token` — close the string, quoted identifier, or comment
  that reaches the end of the expression.
- `dax.syntax.unbalanced-delimiter` — balance parentheses, brackets, or braces.
- `dax.syntax.unexpected-token` — remove or correct the token that breaks expression
  grammar.
- `dax.syntax.malformed-var-return` — structure `VAR` declarations and a final
  `RETURN` expression correctly.
- `dax.syntax.malformed-date-literal` — use a valid `#date(...)` or date literal form.
- `dax.syntax.empty-expression` — provide a non-empty DAX expression.
- `dax.reference.unknown-table` — reference an existing table name, quoting it when it
  contains spaces or punctuation.
- `dax.reference.unknown-member` — reference an existing column or measure on that
  table, or create the member first.

## Advisory DAX warnings

- `dax.reference.unknown-member-unqualified` — qualify the member with its table or
  verify the unqualified name exists in the model.
- `dax.reference.unknown-variable` — declare the variable before referencing it or fix
  its spelling.
- `dax.reference.duplicate-variable` — give each `VAR` a unique name.
- `dax.reference.use-before-declaration` — move the `VAR` declaration before its first
  use.
- `dax.reference.invalid-variable-column-ref` — do not reference a column through a
  scalar variable; fix the variable/table reference.
- `dax.qualified-measure-ref` — review the qualified measure reference for clarity or
  ambiguity with a column.
- `dax.reference.measure-vs-column-ambiguity` — qualify the reference so the intended
  measure or column is unambiguous.
- `dax.lint.division-operator` — review `/` for zero-division handling; prefer
  `DIVIDE` when appropriate.
- `dax.lint.iferror` — review `IFERROR` usage for masking errors.
- `dax.lint.earlier` — review `EARLIER` usage for clearer variable/filter patterns.
- `dax.lint.multiple-if` — review nested `IF` for `SWITCH` or simpler branching.
- `dax.lint.volatile-function` — review volatile functions for deterministic
  alternatives.
- `dax.lint.hardcoded-year` — avoid hardcoded years; derive periods from the date table.
- `dax.lint.unqualified-aggregator` — qualify aggregator columns with their table.
- `dax.lint.calculate-filter-table` — review `CALCULATE` filter-table usage for
  clearer filter arguments.
- `dax.lint.iterator-over-filter` — review iterators over filtered tables for
  performance and intent.

## Command failures during remediation

- `validation.failed` — fix every attached hard diagnostic, then re-run validation.
- `table.not-found`, `measure.not-found`, `column.not-found`, or
  `relationship.not-found` — re-inspect the model and correct the target name or
  endpoints before retrying.
- `relationship.ambiguous` — inspect relationships and address the intended endpoint
  pair unambiguously.
- `table.in-use`, `column.in-use`, or `measure.in-use` — remove or update dependent
  relationships, columns, or measures before deleting. A referenced measure delete
  names its dependent measures and tables; review them and use `--force` only when
  breaking those references is intentional.
- `column.invalid-form` — choose either calculated expression form or data-column
  options consistently, then re-plan.
- `model.not-found`, `model.ambiguous-location`, `model.invalid-location`, or
  `model.missing-definition` — pass a valid `--model` location discovered from the
  workspace.
- `io.read-failed`, `io.write-failed`, or `io.commit-failed` — check permissions and
  paths, then retry; a failed commit leaves the model unchanged.
