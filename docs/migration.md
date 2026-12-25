# Migration from the earlier CLI

`pbikit` is **not a drop-in replacement** for the earlier `pbi` CLI. It is a local
authoring tool for TMDL semantic models: it reads and edits model files on disk with no
network connection, live backend, report authoring, or tenant administration. Old
commands that are not listed as kept below do not exist in `pbikit` and have no
one-step equivalent.

For the current command surface, run `pbikit --help` or see the [README](../README.md).
For the 1.0.0 release policy and the UUID v4 determinism exception, see the
[release notes](release-notes.md).

## Removed command groups

The following command groups from the earlier `pbi` CLI are removed in `pbikit`:

- `source` — profile and scaffold support
- `sql` — SQL endpoint queries
- `lakehouse` — lakehouse operations
- `notebook` — notebook operations
- `dax` — DAX query, test, validation, and formatting entry points (measure DAX is
  analyzed by `pbikit model validate`)
- `report` — report and PBIR authoring, linting, and rendering
- `project` — project scaffolding
- `visual` — visual authoring
- `layout` — report layout authoring
- `theme` — theme generation and application
- `govern` — governance scanning, rules, BPA, and plugins
- `deploy` — deployment scripts and snapshots
- `docs` — documentation generation
- `database` — database export and import
- `server` — HTTP server and key generation
- `watch` — file watching and hot reload
- `security` — role and security authoring
- `partition` — partition management
- `filter` — report filter authoring
- `trace` — tracing and benchmarking
- `connections` — live connection management
- `env` — environment switching and promotion
- `snapshot` — snapshot create, list, restore, and diff
- `fabric` — Fabric workspaces, items, pipelines, jobs, ontologies, and Git integration
- `calendar` — calendar and culture helpers
- `repl` — interactive shell
- `custom-visual` — custom visual management
- `tenant` — tenant administration and usage reports
- `test` — test platform
- `init`, `diff` — developer workflow helpers
- `mcp`, `ask`, `introspect` — MCP server and agent helpers
- `pquery` — Power Query operations
- `ops` — Fabric operations runner
- `migrate` — project migration helper
- `skill-validate` — replaced by `pbikit skills validate`

## Kept command groups and new local authoring commands

The old `model`, `measure`, and `skills` groups have a `pbikit` equivalent, but their
flags and output envelope may differ from the earlier CLI. `table`, `column`, and
`relationship` are local authoring groups in `pbikit` (the earlier CLI exposed some of
these operations under its `model` group):

- `pbikit model inspect|validate`
- `pbikit measure add|update|delete|list`
- `pbikit table add|update|delete`
- `pbikit column add|update|delete`
- `pbikit relationship add|update|delete`
- `pbikit skills list|install|validate`

Every command accepts `--json` and emits the stable JSON envelope described in the
[README](../README.md). Mutations accept `--dry-run` to preview the change plan with zero
filesystem changes.
