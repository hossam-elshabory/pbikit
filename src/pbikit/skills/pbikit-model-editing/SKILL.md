---
name: pbikit-model-editing
description: "Add, update, or delete tables, columns, and relationships in a pbikit semantic model, including data types, sort-by columns, cardinality, and model.tmdl ref synchronization."
license: MIT
compatibility: Requires the pbikit CLI on PATH; operates offline on local TMDL semantic models.
metadata:
  pbikit.skill-version: "1.0.0"
  pbikit.min-cli-version: "1.0.0"
---

# Model editing

Use this skill to add, update, or delete tables, columns, and relationships in a local
pbikit semantic model. Follow locate → inspect → plan → apply → validate.
pbikit requires Python 3.12 or newer.

## Workflow

1. **Inspect the current model and endpoints.** Run `pbikit model inspect --details
   --json`. Record existing tables, columns, relationships, and the endpoints involved.
   Relationships are addressed by from/to table and column, not by internal identifier.
   **Complete when** every target table/column exists (or is intentionally new) and
   relationship endpoints match the current model.
2. **Choose the narrowest mutation.** Use table, column, or relationship commands for
   the requested object. Pass names and endpoint segments as plain text; the CLI handles
   TMDL quoting, escaping, safe filenames, and `model.tmdl` ref synchronization. **Complete
   when** the intended target, properties, and endpoints match the inspected model.
3. **Plan with `--dry-run --json`.** Read the plan's operation, target, changed files,
   before/after summary, and warnings. Check that new children land in the object's
   expected file and that no unrelated declaration is moved. **Complete when** the
   dry-run exits 0, the plan matches the requested edit, and zero files changed.
4. **Apply and re-inspect.** Apply without `--dry-run`, then re-run inspect. Check that
   the requested object appears once with the intended properties or endpoints and that
   changed files match the plan. **Complete when** fresh inspect output confirms the
   edit and repeated identical edits are no-ops.
5. **Validate.** Run `pbikit model validate --json`. **Complete when** hard errors are
   resolved, validation exits 0, and remaining warnings are reported.

## Safety rules

- Plan every table, column, and relationship mutation with `--dry-run` first; the plan
  must list only the expected files.
- Before deleting a table or column, inspect for relationships, sort-by references, and
  measure references that would be left invalid; pbikit rejects in-use deletes, and you
  should remove dependent objects deliberately first.
- Preserve partial declarations across documents: existing declarations are merged and
  never split or relocated, and new children are written to the object's primary site.
- Let pbikit synchronize `model.tmdl` ref lines when table documents are added or
  removed; do not hand-edit refs around a CLI edit.
- Object names with spaces, apostrophes, punctuation, or non-ASCII characters are valid
  when passed plainly; let the CLI quote them. Filenames that are unsafe or collide
  case-insensitively fail closed instead of being sanitized.
- Follow the single-writer rule: run one writer at a time against a semantic model and
  wait for each mutation to finish before starting the next.
- Keep legacy spellings, comments, unknown properties, and untouched bytes intact;
  legacy constructs produce advisory warnings and are not rewritten automatically.

Read [`references/tmdl-notes.md`](references/tmdl-notes.md) when the model has partial
declarations, legacy spellings, unusual object names, safe-filename concerns, or when a
table/column/relationship edit touches `model.tmdl` refs or shared declarations.

## Example workflow

```bash
pbikit model inspect --model Sales.SemanticModel --json
pbikit table update --model Sales.SemanticModel --name Sales --description "Fact table." --dry-run --json
pbikit column add --model Sales.SemanticModel --table Sales --name "Report Key" --data-type int64 --json
pbikit relationship add --model Sales.SemanticModel --from-table Sales --from-column "Report Key" --to-table Product --to-column ProductKey --from-cardinality many --to-cardinality one --json
pbikit model validate --model Sales.SemanticModel --json
```
