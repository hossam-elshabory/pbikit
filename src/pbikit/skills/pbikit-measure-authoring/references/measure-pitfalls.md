# Measure authoring pitfalls

pbikit supports Python 3.12 or newer on Linux and Windows.

Read this reference when a measure expression contains quoting, multiline structure, or
DAX reference diagnostics, and before deleting a measure other measures may depend on.

## What the DAX analyzer checks

The analyzer is static and offline. It checks lexical and structural validity and
unambiguous references to tables, columns, measures, and variables. It does not
evaluate DAX, call the Power BI engine, format expressions, type-check values, or
validate function names and arity; unknown or new function names are accepted.

Hard DAX failures are limited to lexical/structural errors and unambiguously unknown
tables or members. Unqualified references can be ambiguous across tables or measures,
so prefer qualified `'Table'[Column]` or `[Measure]` references when the intent is
clear. Other style or reference heuristics are advisory warnings: review them but do
not treat every warning as a hard failure.

## Quoting traps

- In DAX, quote table names containing spaces or punctuation with single quotes:
  `'Order Details'[Quantity]`. Double a literal apostrophe inside a quoted table name.
- Quote column names containing spaces, punctuation, or special characters with square
  brackets: `Sales[Net Price]`. Double a closing bracket inside a column name.
- String literals use double quotes, with doubled inner quotes. Do not confuse DAX
  quoting with shell quoting.
- Pass plain names to pbikit CLI options; the CLI quotes and escapes TMDL names on
  write. Do not pre-wrap names in TMDL quotes unless the name itself requires it.
- Use `--expression-file` for multiline `VAR`/`RETURN` expressions, comment-heavy
  expressions, or expressions with trailing spaces, so the exact text reaches TMDL
  without shell alteration. Pass `-` to read the expression from stdin.
- The CLI chooses canonical inline, indented, or fenced TMDL expression form. Keep the
  expression text semantically identical and let the renderer preserve it losslessly.

## Updating and deleting measures

- Prefer partial updates. Use the clear option to remove an optional property such as
  a format string or display folder instead of setting an empty value.
- A set of fields already matching the requested state produces a no-op plan with no
  changed files. Treat that as success, not a missing edit.
- Before deleting a measure, list measures and inspect other expressions that reference
  it. A referenced measure delete fails closed and names the dependent measures and
  their tables. Update or remove those dependents first, or preview a forced delete with
  `--force --dry-run --json` and use `--force` only after reviewing the refusal and
  accepting that surviving references will need repair.
- After any measure add, update, or delete, re-inspect or list measures and run model
  validation. Report remaining advisory warnings rather than hiding them.
