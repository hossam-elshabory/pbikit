---
name: pbikit-measure-authoring
description: "Add, update, or delete DAX measures in a pbikit semantic model: author expressions, format strings, descriptions, and display folders, then validate measure references."
license: MIT
compatibility: Requires the pbikit CLI on PATH; operates offline on local TMDL semantic models.
metadata:
  pbikit.skill-version: "1.0.0"
  pbikit.min-cli-version: "1.0.0"
---

# Measure authoring

Use this skill to add, update, delete, or list measures in a local pbikit semantic
model. Follow the shared locate → inspect → plan → apply → validate workflow.
pbikit requires Python 3.12 or newer.

## Workflow

1. **Inspect the target table and existing measures.** Run `pbikit model inspect
   --details --json` or `pbikit measure list --json` with `--table` when you know the
   table. Confirm the table exists and whether a measure with the target name already
   exists. **Complete when** the target table, existing measure names, and relevant
   columns are known from model output.
2. **Author the expression and metadata.** Prefer `--expression` for short one-line DAX
   and `--expression-file` for multiline `VAR`/`RETURN`, quotes, or shell-sensitive DAX
   (use `-` to read stdin). Pass table and measure names as plain text; the CLI writes
   canonical TMDL quoting and escaping. Check table, column, and measure references
   before applying. **Complete when** the expression references only names visible in
   the inspected model, or the intended new names you are creating first.
3. **Plan with `--dry-run --json`.** Read the operation, target table/measure, affected
   files, before/after summary, and diagnostics. Confirm the plan touches only the
   intended table document or measure file. **Complete when** the dry-run exits 0, the
   plan matches the requested change, and no files changed.
4. **Apply the measure edit.** Re-run the mutation without `--dry-run`. Confirm the
   command exits 0, the reported changed files are expected, and a repeat run is a
   no-op. Re-inspect or list measures to confirm the new state. **Complete when**
   `measure list` or `model inspect --details --json` shows the requested measure state
   and changed files match the plan.
5. **Validate references and DAX.** Run `pbikit model validate --json`. Resolve hard
   diagnostics first, then review advisory DAX warnings. **Complete when** every hard
   error is resolved, validation exits 0, and remaining warnings are reported.

## Safety rules

- Run `--dry-run` before every `add`, `update`, or `delete`; treat the plan as the
  contract for what will change.
- Prefer `update` for partial edits. Use the clear option to remove an optional property
  instead of setting an empty string.
- Update a measure's expression before renaming or deleting other objects it references,
  and re-run validation after each dependent change.
- Before deleting a measure, inspect existing measures for references to it and check
  that no other measure depends on it. Run delete with `--dry-run` and verify the exact
  target table and measure name. Deletion fails closed when another measure references
  the target and names the dependent measures and tables; update or remove them first.
  Use `--force` only after reviewing that refusal and accepting that surviving DAX
  references will need repair.
- Follow the single-writer rule: run one writer at a time against a semantic model and
  wait for each mutation to finish before starting the next.
- Keep unrelated measures, comments, formatting, encoding, and unknown properties
  intact. Use the CLI update path rather than rewriting whole TMDL files.
- Rely on `pbikit measure --help` for the current option surface; do not infer flags
  from this skill.

Read [`references/measure-pitfalls.md`](references/measure-pitfalls.md) when an
expression contains quotes, brackets, apostrophes, multiline `VAR`/`RETURN`, or when DAX
reference diagnostics appear, and before deleting a measure that other measures may use.

## Example workflow

```bash
pbikit measure list --model Sales.SemanticModel --table Sales --json
pbikit measure add --model Sales.SemanticModel --table Sales --name "Average Price" --expression "DIVIDE(SUM(Sales[NetPrice]), COUNTROWS(Sales))" --dry-run --json
pbikit measure add --model Sales.SemanticModel --table Sales --name "Average Price" --expression "DIVIDE(SUM(Sales[NetPrice]), COUNTROWS(Sales))" --json
pbikit model validate --model Sales.SemanticModel --json
```
