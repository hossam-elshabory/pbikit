# pdikit

`pdikit` is a local, offline CLI for authoring Power BI TMDL/PBIP semantic models
without Power BI Desktop. It discovers a semantic model on disk, inspects it,
plans and applies targeted edits to measures, tables, columns, and relationships,
validates TMDL and DAX, and emits stable machine-readable JSON for people and
AI coding agents.

## Install

```bash
uv tool install pdikit
```

## Commands

```
pdikit model inspect        # read model summary/details
pdikit model validate       # TMDL + DAX validation
pdikit measure add|update|delete|list
pdikit table add|update|delete
pdikit column add|update|delete
pdikit relationship add|update|delete
pdikit skills list|install|validate
```

Every command supports `--json` and emits a single `schema_version: 1` JSON envelope
on stdout. Mutations accept `--dry-run` to preview a change plan with zero filesystem
changes.

## Scope and non-goals

v1 covers local semantic-model authoring only. It does not connect to Desktop/COM,
XMLA, REST, or Fabric; does not author reports/PBIR; and does not deploy, execute DAX,
or provide an MCP/HTTP server.

## Agent skills

`pdikit` ships four bundled Agent Skills — a router skill `pdikit` plus
`pdikit-measure-authoring`, `pdikit-model-editing`, and `pdikit-model-validation` —
installable with `pdikit skills install --all`.
