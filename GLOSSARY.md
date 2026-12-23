# pbikit

Language for the pbikit v1 effort: safe, local authoring of Power BI TMDL semantic models.

## Language

**Semantic model**:
The local TMDL definition of a Power BI model — its tables, columns, measures,
relationships, and related objects — discovered on disk as a **model location**.
_Avoid_: database, dataset, project

**Model location**:
A resolved on-disk entry point to a **semantic model**: a semantic-model folder, a
`definition` folder, or a direct `model.tmdl` path.
_Avoid_: model path, root

**TMDL document**:
A single `.tmdl` file, held as original decoded text plus a syntax tree of spans and **trivia**.
_Avoid_: TMDL file node, source file

**Trivia**:
Source text preserved but not semantically interpreted at the TMDL layer — blank lines,
detached descriptions, comments, unknown lines.
_Avoid_: noise, whitespace

**Description block**:
A contiguous run of `///` lines immediately above a declaration at the same indentation,
belonging to that declaration's span.
_Avoid_: doc comment, annotation

**Opaque node**:
A construct outside the typed domain (functions, calculation groups, KPIs, annotations,
unknown syntax) preserved with its raw span and never dropped.
_Avoid_: unknown node, raw node

**Expression**:
A DAX, M, JSON, XML, NativeQuery, or text payload attached to a declaration or property,
carrying its raw span, dedented semantic value, form (inline, indented, fenced), and
inferred language.
_Avoid_: formula, code

**Partial declaration**:
A declaration of an object that already exists in another **TMDL document**, merged into
one object in the **snapshot**.
_Avoid_: fragment, split object

**Primary site**:
The declaration where new children of an object are written — the object's dedicated file
declaration when present, otherwise its first declaration in deterministic order.
_Avoid_: home file, canonical file

**Ref line**:
A `ref <kind> <name>` line in `model.tmdl` that orders and includes a file-backed object in
the **semantic model**.
_Avoid_: include, reference

**Snapshot**:
An immutable, fully merged semantic view of all **TMDL documents** in a model at one point
in time.
_Avoid_: model state, loaded model

**SourceRef**:
The location of a piece of source in a **TMDL document** — document id plus character
offsets and 1-based line/column.
_Avoid_: span, position

**Diagnostic**:
A single finding from the parser, a domain rule, or the DAX analyzer, with an id, severity
(error or warning), message, optional hint, and optional **SourceRef**.
_Avoid_: issue, message

**JSON envelope**:
The single JSON object emitted on stdout under `--json` for every outcome, carrying
`schema_version`, `command`, `ok`, `data`, `warnings`, and `error`.
_Avoid_: response, payload

**Rule**:
A typed, registered check over a **snapshot** that yields **diagnostics**.
_Avoid_: validator, checker

**Relationship endpoint**:
A qualified `(table, column)` reference naming one side of a **relationship**; relationships
are addressed and matched by their from/to endpoints rather than by their internal identifier.
_Avoid_: relationship key, endpoint tuple

**Change plan**:
An ordered set of planned edits and the resulting file changes, produced before anything
touches disk and returned as-is by `--dry-run`.
_Avoid_: diff, patch

**ModelStore**:
The port through which pbikit loads a **semantic model** and commits a **change plan**
atomically.
_Avoid_: backend, repository

**DaxAnalyzer**:
The port that analyses **expression** text against a model's reference index and returns
**diagnostics**.
_Avoid_: DAX parser, linter

**Bundled skill**:
A model-invoked Agent Skill shipped inside the pbikit package under `src/pbikit/skills/`,
installed by `pbikit skills install` and validated by `pbikit skills validate`.
_Avoid_: built-in prompt, plugin

**Router skill**:
The `pbikit` bundled skill that states the shared locate → inspect → plan → apply → validate
contract and routes the agent to the measure-authoring, model-editing, or model-validation
skill.
_Avoid_: dispatcher, index skill
