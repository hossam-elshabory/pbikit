# pbikit release notes

## 1.0.0 — first public release

`1.0.0` is the first supported release of `pbikit`. The package is a local,
network-free authoring CLI for Power BI TMDL semantic models. It inspects, validates,
and edits measures, tables, columns, and relationships directly on disk and ships four
bundled Agent Skills.

### Supported Python range

`pbikit` supports **Python 3.12 or newer**. CI tests the supported range on Linux and
Windows with Python 3.12, Python 3.13, and Python 3.14. The package metadata
(`requires-python = ">=3.12"`), classifiers, and CI matrix are the source of truth for
this floor; lowering it requires an explicit product decision recorded in an ADR.

### Scope and compatibility

`pbikit` is **not a drop-in replacement** for the earlier `pbi` CLI. It deliberately
implements only local TMDL semantic-model authoring: `model`, `measure`, `table`,
`column`, `relationship`, and `skills` commands. Live connections, report authoring,
deployment, governance, Fabric, and the other old command groups are removed and have
no replacement in 1.0.0. See [migration.md](migration.md) for the removed command groups
and the mapping to the commands that remain.

### Relationship identifiers: UUID v4 exception

`relationship add` generates a random UUID v4 identifier for the new relationship and
writes it to `relationships.tmdl`. Output and file changes are otherwise deterministic,
but that generated UUID is an intentional exception to output determinism: repeated
runs on separate fresh models can produce different identifiers. Tests and consumers
should compare relationship endpoints and options rather than expecting a fixed UUID.

### Multi-file change guarantee and process-death limit

A change plan commits all affected files as one unit. Every file is staged in a
temporary file, flushed and fsynced, and existing files are backed up before replacement.
If a filesystem operation fails during commit, pbikit rolls back the files already
replaced and reports `io.commit-failed`; when rollback succeeds the model is left
byte-identical to its state before the command.

That guarantee covers handled I/O failures, not process death. If the process is killed
or crashes between per-file renames (for example power loss, `SIGKILL`, or an OOM kill),
there is no crash-recovery journal, so a multi-file plan can be left partially applied
and temporary or backup files can remain on disk. pbikit does not perform automatic
crash recovery; re-inspect the model and restore from version control if a commit is
interrupted this way. Crash-atomic multi-file recovery is future hardening.

### Security support

Security fixes are provided for the published `1.x` line, starting with `1.0.0`. See
[SECURITY.md](../SECURITY.md) for reporting and audit posture.

### Breaking changes

- The distribution, import package, console script, and environment variables use the
  `pbikit` / `PBIKIT_*` names.
- Only the local authoring command groups listed in [migration.md](migration.md) are
  available.
