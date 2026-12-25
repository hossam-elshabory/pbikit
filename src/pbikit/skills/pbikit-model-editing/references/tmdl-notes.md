# TMDL editing notes

pbikit supports Python 3.12 or newer on Linux and Windows.

Read this reference when a model has partial declarations, legacy spellings, unusual
object names, safe-filename concerns, or a table/column/relationship edit that touches
`model.tmdl` refs or shared objects.

## Endpoint addressing and relationships

- Relationships are addressed and matched by their from/to table and column endpoints,
  not by the internal relationship identifier. `update` and `delete` require both
  endpoints; use `model inspect --details --json` to discover them first.
- Endpoint matching is case-insensitive while preserving original case on write. Pass
  plain table and column names without TMDL quotes.
- Cardinality, cross-filtering behavior, and active state are the only editable
  relationship options. Existing relationship descriptions are preserved, and updating
  unrelated relationship options keeps the endpoints, description, and identifier
  stable. Clear those editable options with the clear option when needed.
- Duplicate endpoint pairs and relationships whose columns do not exist fail closed.

## Partial declarations and primary sites

- The same table or object can be declared across multiple TMDL documents. The snapshot
  merges partial declarations into one object.
- New children are written to the object's primary site: its dedicated file declaration
  when present, otherwise its first declaration in deterministic order.
- Existing declarations are never split, moved, or rewritten just because a new child
  was added. Keep partial declarations where they are and inspect the plan to see which
  document will receive the edit.

## `model.tmdl` ref synchronization

- Adding a table creates its table document and a corresponding ref line in
  `model.tmdl`. Removing a table removes its ref line and file as appropriate.
- Refs must resolve to existing documents. Do not hand-edit ref lines around a CLI
  mutation; let pbikit plan and commit them together with the object change.
- A plan that lists `model.tmdl` unexpectedly means the object is file-backed or ref
  synchronization is involved; review the before/after summary before applying.

## Names, filenames, and preservation

- Names with spaces, apostrophes, punctuation, or Unicode are valid; pass them plainly.
  The CLI canonicalizes quoting and escaping on write.
- New table filenames are derived safely for cross-platform use and fail closed when a
  name would escape the model, collide case-insensitively, or use an unsafe filename.
  Never pre-sanitize a name to work around a rejection; choose a valid model name.
- New content uses canonical TMDL spelling. Existing legacy spellings, comments,
  unknown properties, opaque blocks, detached descriptions, BOM state, line endings,
  and untouched spans are preserved with advisory warnings where relevant.
- Deleting a table or column fails closed while references, relationships, or sort-by
  dependencies still use it. Remove dependents first, then re-plan the delete.
