# Coding standards

Review these standards against the diff. They cover the judgement calls, architecture contracts, and cross-file invariants that tooling cannot enforce. Mechanical checks belong to `ruff`, `ty`, `prek`, and CI; do not spend review findings on anything those tools already catch.

Related documents:
- `GLOSSARY.md` defines domain vocabulary; use these terms in code, tests, and diagnostics.
- `docs/adr/0001-lossless-tmdl-document-edits.md` and `docs/adr/0002-two-narrow-ports-and-tmdl-local-store.md` are architectural decisions.
- `CONTRIBUTING.md` owns the development workflow and test policy; its rules are part of these standards.
- `README.md` states the project scope.

## Architecture and boundaries

- Keep exactly two ports: `ModelStore` and `DaxAnalyzer`. Everything else is plain typed functions/classes, pure renderers, or adapter helpers.
- Keep the dependency direction clean: domain depends only on the standard library and domain types; application depends on domain and ports; adapters implement ports; CLI renders and maps exits.
- Port types carry frozen dataclasses, enums, `Path`, and `SourceRef` only. Keep Pydantic, `dict`, and `Any` out of port signatures.
- Keep Pydantic at two boundaries only: the JSON output envelope (with its error/diagnostic/plan models) and skill frontmatter validation.
- Use frozen dataclasses with tuple collections for domain entities. Keep `SourceRef` small and self-contained; records carry no lazy back-references.
- Use domain name types (`ObjectName`, `QualifiedName`, `DocumentId`) in domain signatures instead of bare `str` names. Compare identities case-insensitively and preserve original case on write.
- Implement rules as plain typed functions in one immutable static tuple of `Rule` values. Invoke rules through snapshot validation; do not add dynamic rule loading or plugins.
- Keep application use cases thin: parse typed CLI values, resolve the model location, call the store/analyzer, build and validate a change plan, then render. Business rules belong in domain functions or rules.
- Add abstractions only for a current requirement. Avoid speculative backend parameters, capability flags, generic repositories, DI containers, event buses, config frameworks, telemetry, and extra command groups for deferred work.
- Keep exact public boundaries typed. Do not use `Any`, `cast()` to silence uncertainty, or blanket type-ignore comments at domain, application, port, or public CLI boundaries.

## Python style and quality

Tooling enforces formatting, import order, most lint rules, and type checking. Review the design and judgement choices below.

### Modules and functions

- Give each module one clear responsibility and a small, deep interface; keep implementation details behind private helpers.
- Prefer short functions with a single purpose and guard clauses over deep nesting.
- Name functions as verbs or verb phrases, classes as nouns, and booleans as predicates (`is_`, `has_`, `can_`). Use the domain vocabulary from `GLOSSARY.md`; abbreviate only standard terms such as `tmdl` and `dax`.
- Keep functions pure when they do not need I/O. Push filesystem, clock, stdout/stderr, and logging side effects to adapters and the CLI boundary.
- Prefer composition and plain functions; use a class when it groups state with behavior or implements a port. Avoid inheritance hierarchies and mixins.
- Mark internal helpers private with a leading underscore. Use `__all__` at public package boundaries when it clarifies the import surface.

### Types and data modeling

- Annotate every module, class, and function boundary with precise types. Prefer domain types, enums, `Literal`, and frozen dataclasses over primitives and raw dictionaries.
- Model structured data with frozen dataclasses or enums; reserve `dict` for JSON payload boundaries and lookup tables. Enforce local invariants in constructors so invalid values cannot exist.
- Prefer a small parameter object or dataclass when arguments clump together. Avoid boolean flag parameters that select modes; use separate functions or explicit mode types.
- Return new values instead of mutating inputs; use tuples for immutable collections in domain entities.
- Use `Protocol` for the two ports and true structural seams. Define concrete classes in adapters or application code instead of abstract base classes.

### Error handling

- Raise specific typed errors for exceptional conditions and include enough context to act on. Chain exceptions with `raise ... from` and preserve the original cause for debugging.
- Use exceptions for boundary or unexpected failures, not normal control flow. Model-content problems such as bad TMDL/DAX, missing targets, or validation failures become `Diagnostic` values or typed domain results.
- Validate inputs at the boundary and fail closed with an actionable hint. Keep user-facing messages stable and free of absolute paths and internals.
- Catch only expected, specific exceptions. Let unexpected exceptions reach the top-level CLI boundary that maps them to `internal.unexpected-error`; never catch and print inside library code.

### I/O, state, and determinism

- Keep the domain free of I/O, environment access, clocks, randomness, and process state. Pass needed context explicitly or resolve it in adapters and application code.
- Use `pathlib.Path`, explicit `encoding="utf-8"`, context managers, and `newline=""` where exact file text matters. Keep filesystem mutation inside the atomic store/commit adapter.
- Avoid module-level mutable state and global caches; pass explicit values through call chains. Keep process-wide state out: no `os.chdir`, home-directory state, network calls, or telemetry.
- Preserve deterministic ordering in every output, diagnostic list, change plan, and file traversal. Sort by explicit keys rather than relying on dictionary or set iteration order or locale.
- Keep library code free of printing. Route results through the renderer and diagnostics/logs through the logger so stdout stays for results and stderr for diagnostics and logs.
- Handle large model files with linear scans and safe slicing. Avoid quadratic string building, repeated re-parsing, and unbounded recursion on user input.

### Security

- Treat model text and paths as untrusted input. Never `eval`, `exec`, `pickle`, or load YAML with an unsafe loader; use `yaml.safe_load` at the frontmatter boundary.
- Reject unsafe filenames and traversal attempts rather than sanitizing them. Never shell out with model or user text. Keep pbikit network-free.
- Never log or emit secrets, environment values, full TMDL contents, raw DAX expressions, or absolute paths.

### Comments, docstrings, and compatibility

- Write docstrings on public modules, classes, and functions where the contract is not obvious from the name and annotations. Describe inputs, outputs, invariants, and side effects rather than implementation steps.
- Use comments to explain why a non-obvious choice exists, such as format preservation, ordering, or fail-closed behavior. Delete comments that restate the code, commented-out code, and stale TODOs.
- Target Python 3.14+ syntax and the five locked runtime dependencies. Use the standard library first and add packages only through an explicit decision. Keep parsers hand-written; do not add generated parser files.

## Lossless TMDL and edit safety

- Treat edit safety as the first priority: never corrupt or silently normalize a user's model.
- Emit untouched regions from original source spans by slicing the stored text. Never re-render an untouched file or object from templates.
- Preserve each file's UTF-8/BOM state, EOL style, final-newline presence, and indentation unit. New files use UTF-8 without BOM, LF, tabs, and one trailing newline.
- Make no-op loads and edits byte-identical. A no-op edit produces an empty plan with zero `FileChange` entries and touches no files.
- Fail closed on ambiguity: hard syntax or encoding diagnostics, missing/ambiguous targets, unresolvable spans, duplicate declarations/properties/refs, and unsafe filenames block mutations before planning.
- Validate the resulting snapshot before writing. Commit atomically across all affected files, staging and renaming with rollback on partial failure; a failed commit leaves the model byte-identical.
- Preserve unknown properties, unknown constructs, comments, detached descriptions, and opaque blocks as opaque spans. Never drop or reject a construct merely because it is unknown.
- Merge partial declarations of the same object across documents and write new children to the object's primary site. Never split or relocate existing declarations.
- Keep collection and diagnostic order deterministic: document order, source offset, rule id, message; deduplicate diagnostics by `(id, location, message)`.
- Keep legacy TMDL spellings readable with advisory diagnostics and no automatic rewriting. New content is canonical TMDL with correct quoting, escaping, property order, and enum casing.
- Keep `TMDLScripts/*.tmdl` excluded from discovery, validation, and mutation. Treat new filenames that could escape or collide cross-platform as hard errors, never sanitize silently.
- Keep `--dry-run` on mutations only and free of filesystem changes, including temp files.

## Diagnostics, errors, JSON, and CLI

- Route parser, domain rules, and the DAX analyzer through the one shared `Diagnostic` shape. Preserve stable rule ids and severities; hard errors fail validation, warnings remain advisory.
- Keep syntax errors fail-closed: suppress semantic and DAX checks for a scope with hard syntax/encoding errors so one mistake does not cascade.
- Keep the JSON envelope as the single stdout object for every `--json` outcome, including usage and internal errors. Always include `schema_version`, `command`, `ok`, `data`, `warnings`, and `error`; additive changes stay on `schema_version: 1`, breaking changes bump it.
- Keep error and diagnostic objects complete: all keys present, optional values `null` when absent. Use `validation.failed` with `error.diagnostics` for multi-error validation failures.
- Use POSIX model-relative `DocumentId` paths in JSON locations. Never emit absolute paths, tracebacks, raw internal exceptions, or secrets in JSON or logs.
- Keep human output on the right stream: results, tables, and plan summaries on stdout; errors as `error[CODE]: message` and warnings as `warning[ID]: message` on stderr, with hints and locations when available.
- Keep `--help` human-readable on root and every command, even when `--json` appears in argv. Print root help to stdout and exit 2 when no subcommand is given.
- Map exits consistently: 0 success/no-op/warnings-only; 1 domain/validation/IO refusal; 2 usage/config/user cancellation; 3 internal.
- Keep mutating commands promptless and apply-by-default; `--dry-run` previews the exact plan. Do not add `--yes`/`--confirm` or interactive prompts.
- Log only to stderr through structlog over stdlib logging. Redact or omit environment values, credentials/tokens, full TMDL text, and raw DAX expressions.
- Render colors and progress only on a TTY. Keep deterministic output stable across platforms and repeated runs.

## DAX analyzer

- Analyse measure expressions only; calculated columns stay lossless and TMDL-validated, never lexed or linted as DAX.
- Keep the analyzer static and offline: no evaluation, formatting, type checking, engine calls, or function catalogue/arity validation. Accept unknown and new function names.
- Emit one precise diagnostic for the first hard lexical/structural error in an expression and stop analysing that expression. Skip reference and lint checks when that happens.
- Keep hard errors limited to lexical/structural failures and unambiguous unknown tables/members. Keep semantic and lint rules advisory warnings.
- Implement lint and reference analysis by walking tokens and call structure, never by regex over raw expression text.
- Map expression diagnostic spans back to absolute TMDL source offsets through fences and indentation, using code-point offsets and 1-based line/column.
- Keep analysis linear in expression length and guard the 500-measure corpus performance check.

## Bundled skills

- Ship exactly four bundled skills with the locked names and descriptions: `pbikit`, `pbikit-measure-authoring`, `pbikit-model-editing`, and `pbikit-model-validation`.
- Keep skill frontmatter to spec keys only, with `metadata.pbikit.skill-version` and `metadata.pbikit.min-cli-version` quoted and equal to the package version.
- Keep bundled skills Markdown-only (`SKILL.md` plus one-level `references/*.md`), under the 500-line and 20,000-character budgets, with every reference linked from `SKILL.md` and every link resolvable inside the skill root.
- Teach workflow order, safety rules, and pitfalls in skill bodies; leave flag lists, command trees, and error catalogues to `pbikit --help` and the contract references.
- Keep skill examples executable against the real Click tree and the code/field names in sync with the canonical registry.

## Tests

Follow `CONTRIBUTING.md` for test layout and commands. In review, check these judgement points:

- Name tests as behaviour statements in domain language (for example, `test_measure_add_rejects_missing_table`) and keep one behaviour per test.
- Test behaviour through public interfaces and agreed seams. Reject tests that mock internal collaborators, assert private helpers, or recompute expected values the same way the code does.
- Use real adapters, real filesystem, and `tmp_path` copies in end-to-end tests. Never write into `tests/fixtures/`.
- Keep fixtures as plain data with expectations in parametrized Python tables. Keep goldens hand-authored and reviewed, with no update-on-failure mechanism.
- Cover both the happy path and the fail-closed path for edits: no-op idempotence, dry-run zero writes, validation-before-commit, atomic rollback, and preservation of untouched bytes.
- Keep DAX coverage tied to the rule catalogue, including first-error-only/no-cascade behaviour and the valid-expression corpus producing zero hard errors.
- Keep the default suite within the ~90-second budget; add focused tests rather than broadening every test.

## Review disposition

- Report documented-standard breaches as hard findings and cite the standard. Report design smells as labelled judgement calls.
- When a mechanical pattern repeats across reviews, prefer adding an automated check (ruff rule/configuration, prek hook, contract test, or CI job) over adding another prose rule here.
- When a finding is about an intentional, recorded decision in an ADR or the locked build contract, check the decision before flagging the implementation; reopen the decision explicitly rather than silently diverging.
