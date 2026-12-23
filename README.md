# pdikit

`pdikit` is a local, offline CLI for authoring Power BI TMDL/PBIP semantic models
without Power BI Desktop. It discovers a semantic model on disk, inspects it,
plans and applies targeted edits to measures, tables, columns, and relationships,
validates TMDL and DAX, and emits stable machine-readable JSON for people and
AI coding agents.

## Requirements

- Python 3.14 or newer (CI covers 3.14 and 3.15).
- `uv` for the recommended tool install; the installed `pdikit` console script has
  no network dependency.

## Install

```bash
uv tool install pdikit
```

For a checkout, see [CONTRIBUTING.md](CONTRIBUTING.md) for local setup and
bootstrapping.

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

Model-using and skills commands accept `--json`, emitting a single
`schema_version: 1` JSON envelope on stdout for every outcome (including usage
and internal errors). Mutations accept `--dry-run` to return the change plan with
zero filesystem changes. Exit codes are `0` for success/no-op/warnings-only, `1`
for domain/validation/IO refusal, `2` for usage/config errors, and `3` for
internal errors. Run `pdikit --help` or `pdikit <command> --help` for flags.

## Scope and non-goals

v1 covers local semantic-model authoring only: lossless TMDL read, resource-scoped
CRUD for measures, tables, columns, and relationships, TMDL structural/domain
validation, offline DAX analysis of measure expressions, and bundled Agent Skills.

Out of scope for v1: live connections (Desktop/COM, XMLA, REST, Fabric), report or
PBIR authoring, deployment/git integration/pipelines/snapshots, tenant
administration, SQL endpoints/lakehouses/notebooks, MCP/HTTP servers, REPLs, plugin
marketplaces, LLM measure generation, DAX execution/benchmarking/formatting,
calculated-column DAX analysis, rule plugins/configuration files, rename or
cascade-delete commands, and automatic repair of dangling refs or legacy
spellings.

## Agent skills

`pdikit` ships four bundled Agent Skills — a router skill `pdikit` plus
`pdikit-measure-authoring`, `pdikit-model-editing`, and `pdikit-model-validation` —
that teach the locate → inspect → plan (`--dry-run`) → apply → validate workflow.
List, validate, and install them with `pdikit skills list`,
`pdikit skills validate`, and `pdikit skills install --all` (default target
`<cwd>/.agents/skills`).

## Project documentation

- [CONTRIBUTING.md](CONTRIBUTING.md) — development setup, PR process, test policy, releases.
- [SECURITY.md](SECURITY.md) — supported versions, private reporting, audit posture.
- [GLOSSARY.md](GLOSSARY.md) — domain vocabulary used in code, tests, and diagnostics.
- [docs/adr/](docs/adr/) — architecture decision records.
- [docs/agent-evaluation.md](docs/agent-evaluation.md) — pre-release scripted evaluation results.
- [docs/release-gate.md](docs/release-gate.md) — 1.0.0 release gate checklist.
