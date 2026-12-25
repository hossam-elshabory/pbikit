# Shared pbikit CLI contract

pbikit supports Python 3.12 or newer on Linux and Windows.

Read this reference when a pbikit command exits nonzero, when you need the stable error
code catalogue or JSON field names, or when deciding the next action from an exit code.
`pbikit --help` remains the source of truth for commands, options, and defaults.

## JSON envelope

Every `--json` command writes exactly one JSON object to stdout for success, dry-run,
failure, usage error, and internal error. The top-level fields are always present:

- `schema_version`: integer schema version, currently `1`.
- `command`: canonical space-separated command path, or `null` when no command resolved.
- `ok`: boolean success flag.
- `data`: command payload on success; `null` on failure.
- `warnings`: array of warning diagnostic objects, empty when there are none.
- `error`: `null` on success; otherwise the error object.

Keep stdout dedicated to this envelope. Logs go to stderr, and human output uses stdout
for results and stderr for warnings and errors.

## Error and diagnostic objects

The error object always has all six keys:

- `code`: stable registered code string.
- `message`: short human summary.
- `hint`: actionable next step or `null`.
- `details`: structured object or `null`.
- `location`: source location object or `null`.
- `diagnostics`: array of diagnostic objects for multi-error failures or `null`.

Each diagnostic object always has:

- `id`: stable registered rule or code identifier.
- `severity`: `error` or `warning`.
- `message`: short description of the finding.
- `hint`: remediation hint or `null`.
- `details`: structured object or `null`.
- `location`: source location object or `null`.

A location object has `file` (model-relative POSIX document id), `start`, and `end`.
Each position has 1-based `line` and `column` plus a 0-based code-point `offset`;
`end` is exclusive. Locations never contain absolute paths.

`model validate` success payloads carry `data.valid`, `data.error_count`, and
`data.warning_count`; advisory diagnostics stay in the top-level `warnings` array.
Validation failure uses code `validation.failed` with the hard diagnostics attached to
`error.diagnostics`, while warnings stay in top-level `warnings`.

Mutation success payloads carry `data.plan`, `data.applied`, and `data.changed_files`.
The `data.plan` object has `plan.changes`, each with `operation`, `target`, `files`,
`before`, and `after`, plus `plan.diagnostics` for plan diagnostics. Targets carry
`kind`, `name`, and optional `table`; file entries carry model-relative `path` and
`summary`. `data.applied` is `false` for `--dry-run`, which leaves files untouched;
`data.changed_files` lists changed model-relative paths and is empty for a no-op.
Advisory warnings also appear in the top-level `warnings` array.

## Exit codes

| Exit | Meaning | Typical action |
| --- | --- | --- |
| 0 | Success, no-op, or warnings-only validation | Confirm result and report warnings |
| 1 | Domain, validation, or I/O refusal | Read `error.code` and diagnostics, fix cause, retry |
| 2 | Usage, configuration, or user cancellation | Correct command/options or config using `--help`; re-run a cancelled command |
| 3 | Unexpected internal error | Re-run with debug logging; do not retry blindly |

## Command error codes

- `cli.usage.unknown-command`: command path does not exist in the CLI tree.
- `cli.usage.no-command`: no subcommand was provided.
- `cli.usage.bad-option`: option is unknown or malformed.
- `cli.usage.missing-option`: required option or option value is missing.
- `cli.usage.invalid-value`: option value fails validation.
- `cli.usage.conflicting-options`: two options cannot be combined.
- `cli.usage.interrupted`: the user cancelled the command before it completed.
- `config.invalid-value`: logging or environment configuration is invalid.
- `skills.unknown-skill`: a requested bundled skill name does not exist.
- `skills.validation-failed`: one or more skills failed schema, layout, reference, or
  budget validation; read the attached diagnostics for path and field.
- `skills.install-conflict`: an installed skill differs from bundled content.
- `model.not-found`: model discovery found no `model.tmdl`; pass a model location.
- `model.ambiguous-location`: discovery found more than one model; pass `--model`.
- `model.invalid-location`: the supplied model path is not a valid model location.
- `model.missing-definition`: the model location has no usable `model.tmdl`.
- `table.not-found`: target table does not exist.
- `measure.not-found`: target measure does not exist.
- `column.not-found`: target column does not exist.
- `relationship.not-found`: no relationship matches the supplied endpoints.
- `relationship.ambiguous`: more than one relationship matches the endpoints.
- `table.in-use`: table deletion is blocked by existing dependents.
- `column.in-use`: column deletion is blocked by existing dependents.
- `measure.in-use`: measure deletion is blocked by existing measure references; review the named dependents or re-run with `--force`.
- `column.invalid-form`: column options do not form a valid data or calculated column.
- `validation.failed`: model validation or inspect found hard diagnostics.
- `io.read-failed`: a file could not be read.
- `io.write-failed`: a file could not be written.
- `io.commit-failed`: atomic commit failed and changes were rolled back.
- `internal.unexpected-error`: unexpected failure; no traceback leaks into JSON.
