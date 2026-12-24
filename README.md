<div align="center">

# pbikit

<h3><em>Local, offline CLI for authoring Power BI TMDL semantic models — built for people and AI coding agents</em></h3>

[![Python - 3.14+](https://img.shields.io/badge/Python-3.14%2B-2ea44f?logo=python&logoColor=yellow)](https://www.python.org/)
[![Managed by - uv](https://img.shields.io/badge/Managed_by-uv-purple?logo=uv)](https://github.com/astral-sh/uv)
[![Offline - no network](https://img.shields.io/badge/Offline-no_network-blue)](#)
[![Type checked - ty](https://img.shields.io/badge/Type_checked-ty-orange)](https://github.com/astral-sh/ty)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://github.com/mudassir09/pbikit/blob/main/LICENSE)

</div>

> [!IMPORTANT]
> `pbikit` discovers a Power BI semantic model on disk, inspects it, plans and applies targeted edits to measures, tables, columns, and relationships, validates TMDL and DAX, and emits a stable machine-readable JSON envelope for every outcome — all locally, with no Power BI Desktop and no network.

## What it does

- **Lossless TMDL editing.** Reads and writes `.tmdl` documents as original text plus a span-and-trivia tree, preserving formatting, comments, line endings, unknown constructs, and byte-identical no-op round-trips.
- **Targeted CRUD.** Add, update, delete, and list measures, tables, columns, and relationships through a validated **change plan** — inspect the plan with `--dry-run`, then apply it atomically with rollback on failure.
- **Validation.** Structural and domain checks over the full model, plus offline DAX analysis of measure expressions, reported as typed **diagnostics** with source locations.
- **Machine-readable output.** Every model-using and skills command accepts `--json` and emits one `schema_version: 1` **JSON envelope** on stdout, for both people and AI coding agents.
- **Bundled Agent Skills.** Ships four Agent Skills that teach the locate → inspect → plan → apply → validate workflow, ready to install into a project.

## Install

### Prerequisites

You need git and [uv](https://docs.astral.sh/uv/getting-started/installation/). uv installs Python itself.

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

On Windows, in PowerShell:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Confirm with `uv --version`.

### Install pbikit

```bash
uv tool install pbikit
```

The installed `pbikit` console script has no network dependency.

From a `pbikit` checkout, `uv sync --locked --group dev` creates the `.venv` from `uv.lock`, and `uv run pbikit` runs the CLI from source. See [CONTRIBUTING.md](CONTRIBUTING.md) for local setup and development workflow.

## Quick start

A **model location** is a semantic-model folder (`Sales.SemanticModel`), a `definition` folder, or a direct `model.tmdl` path. Given one, run the signature workflow:

```bash
# 1. Inspect the model
pbikit model inspect --model ./Sales.SemanticModel --json

# 2. Plan a measure edit without touching disk
pbikit measure add --model ./Sales.SemanticModel --table Sales \
  --name "Average Sales Amount" \
  --expression "DIVIDE([Total Sales], COUNTROWS(Sales))" \
  --format-string "0.00" --display-folder "Revenue" \
  --description "Average sales amount per row." \
  --dry-run --json

# 3. Apply the same change for real
pbikit measure add --model ./Sales.SemanticModel --table Sales \
  --name "Average Sales Amount" \
  --expression "DIVIDE([Total Sales], COUNTROWS(Sales))" \
  --format-string "0.00" --display-folder "Revenue" \
  --description "Average sales amount per row." --json

# 4. Validate the resulting model
pbikit model validate --model ./Sales.SemanticModel --json
```

A trimmed `--dry-run` envelope (stdout):

```json
{
  "schema_version": 1,
  "command": "measure add",
  "ok": true,
  "data": {
    "plan": {
      "changes": [
        {
          "operation": "add measure 'Average Sales Amount' to table 'Sales'",
          "target": { "kind": "measure", "name": "Average Sales Amount", "table": "Sales" },
          "files": [
            { "path": "tables/Sales.tmdl", "summary": "Insert measure 'Average Sales Amount'" }
          ],
          "before": "3 measures in tables/Sales.tmdl",
          "after": "4 measures in tables/Sales.tmdl"
        }
      ],
      "diagnostics": []
    },
    "applied": false,
    "changed_files": []
  },
  "warnings": [],
  "error": null
}
```

The same command without `--dry-run` returns `"applied": true` and lists the changed files. `pbikit model validate` reports `"valid"`, `"error_count"`, and `"warning_count"`, with diagnostics carrying file, line, and column locations.

## Commands

```
pbikit model inspect        # model summary, or full details with --details
pbikit model validate       # TMDL structure and DAX measure validation
pbikit measure add|update|delete|list
pbikit table add|update|delete
pbikit column add|update|delete
pbikit relationship add|update|delete
pbikit skills list|install|validate
```

**JSON envelope.** Model-using and skills commands accept `--json`, emitting a single `schema_version: 1` JSON envelope on stdout with `command`, `ok`, `data`, `warnings`, and `error` — for every outcome, including usage and internal errors.

**Previews.** Mutations accept `--dry-run` to return the change plan with zero filesystem changes.

**Exit codes.** `0` success, no-op, or warnings-only; `1` domain, validation, or I/O refusal; `2` usage or configuration error; `3` internal error.

**Diagnostics and logs.** Logs go to stderr, leaving stdout for results. Use `--log-level` and `--log-json` (or `PBIKIT_LOG_LEVEL` / `PBIKIT_LOG_JSON`) to control them.

Run `pbikit --help` or `pbikit <command> --help` for every flag.

## Agent skills

`pbikit` ships four bundled Agent Skills: the router skill `pbikit` plus `pbikit-measure-authoring`, `pbikit-model-editing`, and `pbikit-model-validation`. Together they teach the locate → inspect → plan (`--dry-run`) → apply → validate workflow.

```bash
pbikit skills list
pbikit skills validate
pbikit skills install --all    # default target: <cwd>/.agents/skills
```

## Project documentation

- [CONTRIBUTING.md](CONTRIBUTING.md) — development setup, PR process, test policy, releases.
- [SECURITY.md](SECURITY.md) — supported versions, private reporting, audit posture.
- [GLOSSARY.md](GLOSSARY.md) — domain vocabulary used in code, tests, and diagnostics.
- [docs/adr/](docs/adr/) — architecture decision records.

## License

MIT — see [LICENSE](LICENSE).
