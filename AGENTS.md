# Working in pbikit

`pbikit` is a CLI for authoring Power BI TMDL semantic models, built for coding agents:
every command is plan-first and emits one JSON envelope under `--json`. No Power BI Desktop, no
network. The README is what it is and how to drive it; this file is the loop and the rules a
change has to clear.

## Architecture

Dependencies point inward: `domain/` (pure: no I/O, clocks, env) ← `application/` (use cases,
thin) ← `adapters/` (`tmdl/` store, `dax/` analyzer) and `cli/` (Click commands, rendering,
exit codes). Exactly two ports live in `ports/`: `ModelStore` and `DaxAnalyzer`. Pydantic sits at
two boundaries only: the JSON envelope (`contract.py`) and skill frontmatter
(`skills/frontmatter.py`). Bundled agent skills ship in `src/pbikit/skills/`.

## The loop

`CONTRIBUTING.md` → *Development setup* is the single home of the commands: `uv sync --locked
--group dev`, `uv run pytest` with the 90% coverage gate, `ruff format --check`, `ruff check`,
`ty check`, `uv run pip-audit`, `uv lock --check`. Run `uv run prek run --all-files` for the
hook set. A change that does not pass them is not done.

## Where a fact lives

| Fact | Home |
|---|---|
| Layer boundaries, typing, error, I/O, comment, security rules | `CODING_STANDARDS.md` |
| Domain vocabulary | `GLOSSARY.md` |
| Lossless edits, the two ports, Python floor | `docs/adr/` |
| Commands, flags, exit codes, JSON envelope, error catalogue | `pbikit --help`; `src/pbikit/skills/pbikit/references/contract.md` |
| Test layout, fixtures, coverage policy, releases | `CONTRIBUTING.md` |
| Skill names, frontmatter keys, line budgets, version stamps | `CODING_STANDARDS.md` → *Bundled skills*; `tools/stamp_skill_versions.py` |
| Stable error/diagnostic codes | `src/pbikit/codes.py` (pinned by `tests/contract/test_code_registry.py`) |

## Rules that reject a change

1. **Untouched bytes win.** Emit untouched regions by slicing stored source spans; never
   re-render an existing file or object from a template. No-op loads and edits are
   byte-identical; `--dry-run` touches no file, not even a temp one.
2. **Fail closed on ambiguity** — hard syntax/encoding diagnostics, missing or ambiguous targets,
   duplicate declarations/properties/refs, unsafe filenames — and block before planning.
3. **Validate before commit, commit atomically** across affected files; a failed commit leaves
   the model byte-identical. Never drop unknown constructs; keep them as opaque spans.
4. **Never lower a guard to make something pass** — the 90% coverage floor, envelope
   `schema_version`, a contract pin. Widen reporting instead.
5. **Keep the surface locked.** Two ports, five runtime dependencies, stable rule ids and
   deterministic ordering. Adding either earns an explicit decision, not a convenience.
6. **Generated artefacts are not hand-edited.** `CHANGELOG.md`, `pyproject.toml` `project.version`,
   and the four `SKILL.md` version stamps belong to semantic-release and
   `tools/stamp_skill_versions.py`; `uv.lock` belongs to `uv add`/`uv remove`.
7. PR titles are Conventional Commits and `main` is squash-merge only.

## Traps

- **Fixtures are read-only.** `tests/fixtures/` is shared data; copy into `tmp_path` and mutate
  the copy. Expectations live in Python tables, goldens are hand-authored — no update-on-failure
  tooling.
- **Contract tests pin the public boundary.** Changing an error code, diagnostic id, envelope
  field, bundled skill name, or CI job shape turns `tests/contract/` red on purpose; update the
  registry and docs in the same change.
- **`stdout` is the envelope, `stderr` is logs.** Library code never prints; never emit absolute
  paths, tracebacks, or raw DAX/model text in output or logs.
- **Single-writer rule.** Commits are atomic but there is no cross-process lock; never run two
  writers against the same model directory.
- **Keep the suite under roughly 90 seconds** and keep DAX analysis linear (there is a
  500-measure performance check).
