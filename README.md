<div align="center">

<img src="https://raw.githubusercontent.com/hossam-elshabory/pbikit/main/assets/logo.png" alt="pbikit logo" width="520">

<h3><em>A CLI for authoring Power BI semantic models — built for coding agents</em></h3>

[![Python - 3.12+](https://img.shields.io/badge/Python-3.12%2B-2ea44f?logo=python&logoColor=yellow)](https://www.python.org/)
[![Managed by - uv](https://img.shields.io/badge/Managed_by-uv-purple?logo=uv)](https://github.com/astral-sh/uv)
[![Type checked - ty](https://img.shields.io/badge/Type_checked-ty-orange?logo=ty)](https://github.com/astral-sh/ty)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://github.com/hossam-elshabory/pbikit/blob/main/LICENSE)

</div>

pbikit reads and edits the TMDL files of a Power BI semantic model directly on disk. It
inspects the model, validates it, and makes targeted changes to measures, tables, columns,
and relationships.

It is built for agents: every command can be planned before it runs and answers with one
stable JSON shape, so a coding agent can drive it without guesswork.

## Requirements

- **Python 3.12 or newer**
- [uv](https://docs.astral.sh/uv/getting-started/installation/) for the recommended tool
  install; the installed CLI itself needs no network access.

## Install

You need git and [uv](https://docs.astral.sh/uv/getting-started/installation/). uv installs
Python itself, so there is nothing else to set up.

```bash
uv tool install pbikit
```

To work from a checkout:

```bash
git clone https://github.com/hossam-elshabory/pbikit
cd pbikit
uv sync --locked --group dev
uv run pbikit --help
```

### Give this to your agent

Copy this prompt into your coding agent. It installs pbikit, loads the bundled skills, and
hands back to you.

```text
Set up pbikit in this project, then we will work on a Power BI semantic model.

1. Install the CLI: `uv tool install pbikit` (if uv is missing, install it from
   https://docs.astral.sh/uv/getting-started/installation/). Done when `pbikit --help`
   runs.
2. Install pbikit's Agent Skills into this project: `pbikit skills install --all`. Done
   when `.agents/skills/pbikit/SKILL.md` exists.
3. Read `.agents/skills/pbikit/SKILL.md` and follow it for this model work — it routes to
   the task skill you need.

Then tell me setup is ready and ask me which model and change to start with.
```

See [Agent skills](https://github.com/hossam-elshabory/pbikit#agent-skills) for what each
bundled skill covers.

## Quick start

`--model` points at a model location: a semantic-model folder, a `definition` folder, or a
`model.tmdl` file. When you omit it, pbikit finds the model from the current directory.

This example adds a measure to a `Sales` table, first as a dry run, then for real, then
validates the model:

```bash
# 1. Look at the model
pbikit model inspect --model ./Sales.SemanticModel --json

# 2. Plan the measure without writing anything
pbikit measure add --model ./Sales.SemanticModel --table Sales \
  --name "Average Sales Amount" \
  --expression "DIVIDE([Total Sales], COUNTROWS(Sales))" \
  --format-string "0.00" --display-folder "Revenue" \
  --description "Average sales amount per row." \
  --dry-run --json

# 3. Apply the same change (drop --dry-run)
pbikit measure add --model ./Sales.SemanticModel --table Sales \
  --name "Average Sales Amount" \
  --expression "DIVIDE([Total Sales], COUNTROWS(Sales))" \
  --format-string "0.00" --display-folder "Revenue" \
  --description "Average sales amount per row." --json

# 4. Validate the result
pbikit model validate --model ./Sales.SemanticModel --json
```

The dry run prints a change plan:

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
          "target": {
            "kind": "measure",
            "name": "Average Sales Amount",
            "table": "Sales"
          },
          "files": [
            {
              "path": "tables/Sales.tmdl",
              "summary": "Insert measure 'Average Sales Amount'"
            }
          ],
          "before": "1 measure in tables/Sales.tmdl",
          "after": "2 measures in tables/Sales.tmdl"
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

Without `--dry-run`, the same command returns `"applied": true` and lists the files it
changed.

## Agent skills

pbikit ships four Agent Skills that teach coding agents the workflow — locate, inspect,
plan, apply, validate — and the exact commands for each task:

| Skill | Handles |
|---|---|
| `pbikit` | The shared workflow; routes to the right skill below |
| `pbikit-measure-authoring` | Adding, updating, deleting, listing DAX measures |
| `pbikit-model-editing` | Tables, columns, and relationships |
| `pbikit-model-validation` | Validation, and interpreting and fixing diagnostics |

```bash
pbikit skills install --all    # installs into .agents/skills in the current directory
pbikit skills list             # show the bundled skills
pbikit skills validate         # check they are intact
```

`skills install` takes `--target` to install elsewhere and `--force` to replace existing
skills that differ.

### Single-writer rule

Use one writer at a time for a semantic model. pbikit commits each multi-file change as
one atomic unit and rolls back handled I/O failures, but it does not take a cross-process
lock. Do not run two pbikit commands or another editor against the same model directory
at the same time; wait for the first change to finish before starting the next one.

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

Every command accepts `--json`. The result is one envelope on stdout: `schema_version`,
`command`, `ok`, `data`, `warnings`, `error`. Changes accept `--dry-run`. `--help` on any
command lists its flags.

| Exit code | Meaning |
|---|---|
| `0` | Success, no-op, or warnings only |
| `1` | Domain, validation, or I/O refusal |
| `2` | Usage, configuration, or user cancellation |
| `3` | Internal error |

Logs go to stderr, so stdout stays reserved for results. `--log-level` and `--log-json`
(env: `PBIKIT_LOG_LEVEL`, `PBIKIT_LOG_JSON`) control stderr output.

## Documentation

- [CONTRIBUTING.md](https://github.com/hossam-elshabory/pbikit/blob/main/CONTRIBUTING.md):
  development setup, PR process, test policy, releases.
- [SECURITY.md](https://github.com/hossam-elshabory/pbikit/blob/main/SECURITY.md): supported
  versions, private reporting, audit posture.
- [GLOSSARY.md](https://github.com/hossam-elshabory/pbikit/blob/main/GLOSSARY.md): the
  vocabulary used in code, tests, and diagnostics.
- [docs/adr/](https://github.com/hossam-elshabory/pbikit/tree/main/docs/adr): architecture
  decision records.

## Contribution

> [!WARNING]
> This project does not accept pull requests from anyone except the assigned
> maintainers. If you want to make changes, please fork the project.

## License

MIT. See [LICENSE](https://github.com/hossam-elshabory/pbikit/blob/main/LICENSE).
