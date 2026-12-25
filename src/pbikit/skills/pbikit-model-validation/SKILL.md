---
name: pbikit-model-validation
description: "Validate a pbikit semantic model, interpret TMDL and DAX diagnostics, fix hard errors and advisory warnings, and confirm a clean validation result."
license: MIT
compatibility: Requires the pbikit CLI on PATH; operates offline on local TMDL semantic models.
metadata:
  pbikit.skill-version: "1.0.0"
  pbikit.min-cli-version: "1.0.0"
---

# Model validation

Use this skill to run validation, separate hard errors from advisory warnings, remediate
diagnostics in source order, and confirm a clean result.
pbikit requires Python 3.12 or newer.

## Workflow

1. **Run validation with JSON.** Run `pbikit model validate --json`, passing `--model`
   when discovery from the working directory is not enough. Read the envelope: exit 0
   means valid with advisory warnings only; exit 1 means hard errors are present.
   **Complete when** you have the full hard-error list from `error.diagnostics` and the
   full advisory list from `warnings`.
2. **Triage in location order.** Work diagnostics in file, line, column order. Fix
   syntax and encoding problems first because they suppress downstream semantic and DAX
   checks in the affected scope; then fix structural/reference errors; then address
   advisory warnings. Keep each fix scoped to the reported object. **Complete when** you
   can name the cause and intended fix for each current diagnostic.
3. **Apply fixes through pbikit when possible.** Use the task mutation skills for
   supported table, column, measure, and relationship edits; re-plan with `--dry-run`
   and apply. For constructs without a CLI mutation, make the smallest byte-preserving
   edit that removes the diagnostic and never normalize unrelated content. **Complete
   when** the diagnostic's cause is removed without changing unrelated objects.
4. **Re-run validation after every fix.** Repeat until no hard diagnostics remain.
   **Complete when** `pbikit model validate --json` exits 0, `data.valid` is true, and
   `data.error_count` is 0; report the remaining warning count and any warnings left.
5. **Confirm the final diff.** Re-inspect the touched objects and report changed files
   and unresolved advisory warnings. **Complete when** changed files match the planned
   fixes and the user knows which warnings remain.

## Hard errors versus warnings

- Hard errors fail validation and must be resolved before treating a model as usable.
  Mutations fail closed on load-blocking syntax or encoding errors anywhere in the model
  and on any newly introduced hard error. Unrelated pre-existing hard domain errors do
  not block an edit; the mutation result surfaces them as warnings with `details`
  recording `original_severity` as `error`.
- Advisory warnings preserve legacy or questionable content; they do not fail
  validation, but read them and fix the ones that indicate real intent, such as dangling
  references or empty expressions.
- Syntax or encoding errors in one scope suppress semantic and DAX checks for that
  scope, so new diagnostics may appear as you fix the first error. Re-run rather than
  guessing at hidden findings.
- Follow the single-writer rule: do not validate while another writer is changing the
  same semantic model, because there is no cross-process lock.

Read [`references/remediation.md`](references/remediation.md) when validation returns
hard diagnostics or advisory warnings and you need per-rule cause and remediation
guidance, or when a command failure code needs a next action.

## Example workflow

```bash
pbikit model validate --model Sales.SemanticModel --json
```
