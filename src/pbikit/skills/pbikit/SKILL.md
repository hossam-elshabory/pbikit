---
name: pbikit
description: "Author a local Power BI TMDL semantic model with the pbikit CLI: locate and inspect the model, plan edits, apply, and validate. Routes to the measure-authoring, model-editing, and model-validation skills and states the shared dry-run, JSON, and exit-code contract."
license: MIT
compatibility: Requires the pbikit CLI on PATH; operates offline on local TMDL semantic models.
metadata:
  pbikit.skill-version: "1.0.0"
  pbikit.min-cli-version: "1.0.0"
---

# Authoring a pbikit semantic model

Use this router skill for any local Power BI TMDL semantic-model task. It owns the
shared workflow contract and points to the task skill for the edit you are making.
pbikit requires Python 3.12 or newer on Linux and Windows.

## Route by task

- Use the `pbikit-measure-authoring` skill to add, update, delete, or list DAX measures,
  including expressions, format strings, descriptions, display folders, and measure
  reference checks.
- Use the `pbikit-model-editing` skill to add, update, or delete tables, columns, and
  relationships, including data types, sort-by columns, cardinality, endpoint
  addressing, and `model.tmdl` ref synchronization.
- Use the `pbikit-model-validation` skill to run validation, interpret TMDL and DAX
  diagnostics, resolve hard errors and advisory warnings, and confirm a clean result.
- Use this skill directly for orientation, locating a model, reading the JSON envelope,
  exit-code interpretation, or deciding which task skill applies.

## Shared workflow

Follow the same order for every change: **locate → inspect → plan (`--dry-run`) → apply
→ validate**. Stay offline and work only on local files.

1. **Locate and inspect.** Run `pbikit model inspect --json`; pass `--model PATH` when
   discovery from the working directory is not enough. Read the model summary and the
   objects you intend to touch. **Complete when** you can name the model, the target
   table/column/measure/relationship, and its current document or endpoints.
2. **Plan every edit.** Re-run the chosen mutation with `--dry-run --json` before
   writing. Read the change plan: operation, target, affected files, before/after
   summary, warnings, and diagnostics. **Complete when** the plan matches the intended
   change and a no-op plan has zero changes and touches no files.
3. **Apply deliberately.** Run the same mutation without `--dry-run`. Check that the
   command exits 0 and that reported changed files are the expected ones. Re-inspect or
   list to confirm the requested object exists. **Complete when** the requested edit is
   visible in a fresh read and unrelated files are unchanged.
4. **Validate.** Run `pbikit model validate --json`. **Complete when** every hard
   diagnostic is resolved, the command exits 0, `data.valid` is true, and any remaining
   advisory warnings are reported explicitly.

Mutations are promptless and apply by default. `--dry-run` previews the exact plan and
makes zero filesystem changes, including no temporary files.

## Shared contract

- `pbikit --help` and each subcommand's `--help` are the source of truth for commands,
  options, and flags. Read them instead of guessing.
- Under `--json`, stdout contains exactly one JSON envelope object. Results, plans, and
  lists live in `data`; advisory findings live in `warnings`; failures carry `error`.
  Keep stdout for the envelope and read diagnostics from the parsed object.
- Exit codes are stable: `0` success, no-op, or warnings-only; `1` domain, validation,
  or I/O refusal; `2` usage, configuration, or user cancellation; `3` unexpected internal
  error.
- Read `error.code`, `error.hint`, `error.details`, and `error.diagnostics` before
  retrying. Fix the reported cause instead of retrying unchanged input.
- Treat the model as untrusted local data: keep edits scoped to the requested object and
  preserve untouched bytes, comments, encoding, line endings, and unknown constructs.
- Follow the single-writer rule: never run two pbikit commands or another writer against
  the same semantic model at the same time. Changes commit atomically, but there is no
  cross-process lock.
- Use the task skills rather than hand-editing TMDL when a pbikit mutation covers the
  operation. If a manual edit is unavoidable, keep it minimal and validate afterward.

Read [`references/contract.md`](references/contract.md) when a command exits nonzero,
when you need the stable error-code and diagnostic-ID catalogue, when you need JSON
envelope field names, or when mapping exit codes to the next action.

## Example workflow

```bash
pbikit model inspect --model Sales.SemanticModel --json
pbikit model validate --model Sales.SemanticModel --json
```
